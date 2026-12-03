"""End-to-end test across all six running services (real HTTP, real PostgreSQL).

Run it with every service running (``scripts/run_all.ps1`` or ``run_all.sh``):

    pytest tests_e2e -v

It is skipped automatically when the services aren't reachable, and it is not part
of the default ``pytest`` run. It creates its own uniquely named accounts, club and
events, so it can run repeatedly against the development database. It takes about
two minutes because it waits for a short real event to end before giving feedback.
"""

import time
from datetime import datetime, timedelta, timezone

import httpx
import pytest

from shared.config import get_settings

pytestmark = pytest.mark.e2e

SERVICES = ("club", "event", "registration", "attendance", "feedback", "resource")
PASSWORD = "EndToEnd123"


def base(service: str) -> str:
    """Base API URL of a service (from .env)."""
    return getattr(get_settings(), f"{service}_service_url") + "/api/v1"


def _services_up() -> bool:
    settings = get_settings()
    try:
        return all(
            httpx.get(getattr(settings, f"{s}_service_url") + "/health", timeout=2).status_code
            == 200
            for s in SERVICES
        )
    except httpx.HTTPError:
        return False


if not _services_up():
    pytest.skip("CEMF services are not running (start them with run_all)", allow_module_level=True)


class Api:
    """Tiny helper: one HTTP client, tokens per person, status assertions."""

    def __init__(self) -> None:
        self.http = httpx.Client(timeout=15)
        self.tokens: dict[str, str] = {}
        self.students = 0  # numbers each new account's (unique) IDs

    def call(
        self, who: str | None, method: str, service: str, path: str, expect: int = 200, **kwargs
    ) -> dict | list | None:
        headers = {"Authorization": f"Bearer {self.tokens[who]}"} if who else {}
        response = self.http.request(method, base(service) + path, headers=headers, **kwargs)
        assert response.status_code == expect, (
            f"{method} {service}{path} as {who}: expected {expect}, got {response.status_code} "
            f"{response.text[:300]}"
        )
        return response.json() if response.content else None

    def login(self, who: str, email: str, password: str) -> None:
        data = self.call(
            None, "POST", "club", "/auth/login", json={"email": email, "password": password}
        )
        self.tokens[who] = data["access_token"]

    def new_student(self, who: str, stamp: int) -> int:
        email = f"e2e-{who}-{stamp}@example.edu"
        self.students += 1
        suffix = f"{stamp % 10**7:07d}{self.students:02d}"  # sign-up needs both IDs
        user = self.call(
            None,
            "POST",
            "club",
            "/auth/register",
            expect=201,
            json={
                "email": email,
                "full_name": f"E2E {who.title()}",
                "university_id": f"8{suffix}",
                "national_id": f"9{suffix}",
                "password": PASSWORD,
            },
        )
        self.login(who, email, PASSWORD)
        return user["id"]


@pytest.fixture(scope="module")
def api() -> Api:
    client = Api()
    client.login("admin", "admin@example.edu", get_settings().seed_default_password)
    return client


def test_complete_event_lifecycle_across_all_services(api: Api) -> None:
    stamp = int(time.time())
    president_id = api.new_student("president", stamp)
    leader_id = api.new_student("leader", stamp)
    for who in ("alice", "bob", "carol"):
        api.new_student(who, stamp)

    # --- Club & Membership: admin creates a club with a president -------------------
    club = api.call(
        "admin",
        "POST",
        "club",
        "/clubs",
        expect=201,
        json={"name": f"E2E Club {stamp}", "president_user_id": president_id},
    )
    assert club["president"]["id"] == president_id

    # a student fills in the application form, the president accepts and promotes them
    form = api.call("leader", "GET", "club", f"/clubs/{club['id']}/application-form")
    assert form["can_apply"] and len(form["questions"]) == 4
    answers = {q["key"]: "I organise events" for q in form["questions"]}
    application = {"answers": answers, "major": "Computer Science"}
    application = api.call(
        "leader",
        "POST",
        "club",
        f"/clubs/{club['id']}/applications",
        expect=201,
        json=application,
    )
    assert len(application["answers"]) == 4
    api.call(
        "leader",
        "POST",
        "club",
        f"/clubs/{club['id']}/applications",
        expect=409,
        json={"answers": answers, "major": "Computer Science"},
    )
    api.call(
        "president",
        "PATCH",
        "club",
        f"/clubs/{club['id']}/applications/{application['id']}",
        json={"decision": "accepted"},
    )
    api.call(
        "president",
        "PUT",
        "club",
        f"/clubs/{club['id']}/members/{leader_id}/role",
        json={"club_role": "committee_leader"},
    )
    access = api.call("leader", "GET", "club", f"/clubs/{club['id']}/access")
    assert access["can_manage_events"] and not access["can_manage_club"]
    # the applicant was notified of the decision
    notes = api.call("leader", "GET", "club", "/notifications?limit=5")["items"]
    assert any(n["kind"] == "application_accepted" and n["club_id"] == club["id"] for n in notes)

    # club chat groups: the leader is in Club members and Leadership; a non-member is in none
    groups = api.call("leader", "GET", "club", f"/chat/channels?club_id={club['id']}")
    assert [g["kind"] for g in groups] == ["members", "leadership"]
    api.call(
        "leader",
        "POST",
        "club",
        f"/chat/channels/{groups[1]['id']}/messages",
        expect=201,
        json={"body": "Hello leaders"},
    )
    api.call("alice", "GET", "club", f"/chat/channels/{groups[1]['id']}/messages", expect=403)
    unread = api.call("president", "GET", "club", "/chat/unread-count")
    assert unread["unread_count"] >= 1

    # --- Event Management + Resources: short real event with a booked resource ------
    start = datetime.now(timezone.utc) + timedelta(seconds=50)
    end = start + timedelta(seconds=40)
    event = api.call(
        "leader",
        "POST",
        "event",
        "/events",
        expect=201,
        json={
            "club_id": club["id"],
            "title": f"E2E Event {stamp}",
            "description": "End-to-end test",
            "location": "Lab 3",
            "start_time": start.isoformat(),
            "end_time": end.isoformat(),
            "capacity": 2,
        },
    )
    api.call(
        "alice",
        "POST",
        "event",
        "/events",
        expect=403,
        json={
            "club_id": club["id"],
            "title": "Not allowed",
            "description": "x",
            "location": "Lab 3",
            "start_time": start.isoformat(),
            "end_time": end.isoformat(),
            "capacity": 2,
        },
    )
    free = api.call(
        "leader",
        "GET",
        "resource",
        "/resources",
        params={
            "available_from": start.isoformat(),
            "available_to": (end + timedelta(minutes=30)).isoformat(),
            "venues": "true",
            "limit": 100,
        },
    )
    assert free["items"], "no free venue to book"
    # the request (event + 30 minutes of clean-up) waits for an admin, who approves it
    request = api.call(
        "leader",
        "POST",
        "event",
        f"/events/{event['id']}/bookings",
        expect=201,
        json={"resource_id": free["items"][0]["id"]},
    )
    assert request["status"] == "pending"
    approved = api.call("admin", "POST", "resource", f"/bookings/{request['id']}/approve")
    assert approved["status"] == "confirmed"
    for _ in range(20):  # the Club service is told in the background
        notes = api.call("leader", "GET", "club", "/notifications?limit=5")["items"]
        if any(n["kind"] == "booking_approved" for n in notes):
            break
        time.sleep(0.25)
    else:
        raise AssertionError("the requester was not notified of the approval")
    api.call(
        "alice",
        "POST",
        "registration",
        "/registrations",
        expect=404,
        json={"event_id": event["id"]},
    )  # still a draft: invisible to students
    api.call("leader", "POST", "event", f"/events/{event['id']}/publish")

    # publishing notifies the club's members (the president here) through the Club
    # service's internal endpoint, in the background
    link = f"/pages/event.html?id={event['id']}"
    for _ in range(25):
        notes = api.call("president", "GET", "club", "/notifications?limit=10")["items"]
        if any(n["kind"] == "event_published" and n["link"] == link for n in notes):
            break
        time.sleep(0.2)
    else:
        pytest.fail("the president was not notified about the published event")

    # --- Registration & Ticketing: capacity 2, duplicates refused --------------------
    tickets = {}
    for who in ("alice", "bob"):
        registration = api.call(
            who,
            "POST",
            "registration",
            "/registrations",
            expect=201,
            json={"event_id": event["id"]},
        )
        tickets[who] = registration["ticket"]["ticket_code"]
    api.call(
        "alice",
        "POST",
        "registration",
        "/registrations",
        expect=409,
        json={"event_id": event["id"]},
    )
    full = api.call(
        "carol",
        "POST",
        "registration",
        "/registrations",
        expect=400,
        json={"event_id": event["id"]},
    )
    assert full["detail"] == "This event is full"
    api.call("leader", "PATCH", "event", f"/events/{event['id']}", expect=409, json={"capacity": 1})

    # --- Attendance: open check-in, QR + manual, duplicate rejected ------------------
    api.call("leader", "POST", "attendance", f"/events/{event['id']}/check-in/open")
    scanned = api.call(
        "leader",
        "POST",
        "attendance",
        f"/events/{event['id']}/check-ins",
        expect=201,
        json={"ticket_code": tickets["alice"], "method": "qr"},
    )
    assert scanned["student_name"] == "E2E Alice" and scanned["late"] is False
    api.call(
        "leader",
        "POST",
        "attendance",
        f"/events/{event['id']}/check-ins",
        expect=201,
        json={"ticket_code": tickets["bob"].lower().replace("-", " "), "method": "manual"},
    )
    again = api.call(
        "leader",
        "POST",
        "attendance",
        f"/events/{event['id']}/check-ins",
        expect=409,
        json={"ticket_code": tickets["alice"]},
    )
    assert again["reason"] == "already_checked_in"
    summary = api.call("leader", "GET", "attendance", f"/events/{event['id']}/check-ins/summary")
    assert summary["checked_in"] == 2 and summary["registered"] == 2

    # the certificate is created at check-in but stays hidden until it is published
    assert not [
        c
        for c in api.call("alice", "GET", "attendance", "/certificates/me")
        if c["event_id"] == event["id"]
    ]

    # --- Feedback: only after the event, only attendees, only once -------------------
    api.call(
        "leader",
        "POST",
        "feedback",
        "/surveys",
        expect=201,
        json={"event_id": event["id"], "questions": [{"text": "Was it useful?", "type": "rating"}]},
    )
    early = api.call(
        "alice",
        "POST",
        "feedback",
        f"/events/{event['id']}/survey/responses",
        expect=400,
        json={"rating": 5},
    )
    assert early["reason"] == "event_not_ended"
    time.sleep(max(0.0, (end - datetime.now(timezone.utc)).total_seconds() + 1))
    api.call(
        "alice",
        "POST",
        "feedback",
        f"/events/{event['id']}/survey/responses",
        expect=201,
        json={"rating": 5, "comment": "Great", "answers": {"q1": 5}},
    )
    api.call(
        "bob",
        "POST",
        "feedback",
        f"/events/{event['id']}/survey/responses",
        expect=201,
        json={"rating": 3},
    )
    api.call(
        "alice",
        "POST",
        "feedback",
        f"/events/{event['id']}/survey/responses",
        expect=409,
        json={"rating": 1},
    )
    absent = api.call(
        "carol",
        "POST",
        "feedback",
        f"/events/{event['id']}/survey/responses",
        expect=403,
        json={"rating": 5},
    )
    assert absent["reason"] == "not_attended"
    report = api.call("leader", "GET", "feedback", f"/events/{event['id']}/survey/report")
    assert report["overall"]["count"] == 2 and report["overall"]["average"] == 4.0
    assert report["response_rate_percent"] == 100.0
    system = api.call("admin", "GET", "feedback", "/reports/feedback")
    assert any(e["event_id"] == event["id"] for e in system["events"])
    club_report = api.call("leader", "GET", "feedback", f"/clubs/{club['id']}/feedback/report")
    assert club_report["survey_count"] == 1 and club_report["overall"]["average"] == 4.0
    assert any(
        c["club_id"] == club["id"]
        for c in api.call("admin", "GET", "feedback", "/reports/feedback/clubs")
    )

    # --- Post-event certificates: publish (finalise attendance, release, email) ---------
    issued = api.call(
        "leader", "POST", "attendance", f"/certificates/events/{event['id']}/issue", expect=202
    )
    # both checked in on time: both are verified attendees, neither emailed yet
    assert issued["attendees"] == 2 and issued["queued"] == 2 and issued["skipped_late"] == 0
    delivered = None
    for _ in range(50):
        delivered = api.call("leader", "GET", "attendance", f"/certificates/events/{event['id']}")
        if delivered["emailed"] + delivered["failed"] == 2:
            break
        time.sleep(0.2)
    assert delivered["emailed"] == 2 and delivered["failed"] == 0
    assert delivered["finalized_at"] is not None
    assert issued["published"] == 2 and delivered["published"] == 2

    # published: now the owner sees and downloads it, nobody else can
    certificate = next(
        c
        for c in api.call("alice", "GET", "attendance", "/certificates/me")
        if c["event_id"] == event["id"]
    )
    assert certificate["status"] == "issued"
    pdf = api.http.get(
        get_settings().attendance_service_url + certificate["download_url"],
        headers={"Authorization": f"Bearer {api.tokens['alice']}"},
    )
    assert pdf.status_code == 200 and pdf.content.startswith(b"%PDF")
    other = api.http.get(
        get_settings().attendance_service_url + certificate["download_url"],
        headers={"Authorization": f"Bearer {api.tokens['bob']}"},
    )
    assert other.status_code == 404

    # --- Cancellation cascade on a second event --------------------------------------
    later = datetime.now(timezone.utc) + timedelta(days=3)
    second = api.call(
        "leader",
        "POST",
        "event",
        "/events",
        expect=201,
        json={
            "club_id": club["id"],
            "title": f"E2E Cancelled {stamp}",
            "description": "x",
            "location": "Lab 3",
            "start_time": later.isoformat(),
            "end_time": (later + timedelta(hours=1)).isoformat(),
            "capacity": 10,
        },
    )
    free_later = api.call(
        "leader",
        "GET",
        "resource",
        "/resources",
        params={
            "available_from": later.isoformat(),
            "available_to": (later + timedelta(hours=1)).isoformat(),
            "limit": 100,
        },
    )
    booking = api.call(
        "leader",
        "POST",
        "event",
        f"/events/{second['id']}/bookings",
        expect=201,
        json={"resource_id": free_later["items"][0]["id"]},
    )
    api.call("leader", "POST", "event", f"/events/{second['id']}/publish")
    seat = api.call(
        "carol",
        "POST",
        "registration",
        "/registrations",
        expect=201,
        json={"event_id": second["id"]},
    )
    cancelled = api.call(
        "leader", "POST", "event", f"/events/{second['id']}/cancel", json={"reason": "e2e"}
    )
    assert cancelled["status"] == "cancelled"
    seat = api.call("carol", "GET", "registration", f"/registrations/{seat['id']}")
    assert seat["status"] == "cancelled" and seat["cancel_reason"] == "event_cancelled"
    assert seat["ticket"]["is_valid"] is False
    bookings = api.call("admin", "GET", "resource", "/bookings", params={"event_id": second["id"]})
    assert [b["status"] for b in bookings] == ["cancelled"] and bookings[0]["id"] == booking["id"]
