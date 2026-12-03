"""Tests for the event's check-in team, the self check-in kiosk and the volunteer export."""

import csv
import io

from services.attendance_service.database import db
from services.attendance_service.models import Attendance, CheckInMethod, KioskSession
from services.attendance_service.tests.conftest import (
    ADMIN,
    CLUB_ID,
    FUTURE,
    LEADER,
    LEADER_ID,
    NON_MEMBER_ID,
    RUNNING,
    STUDENT,
    STUDENT2,
    STUDENT2_ID,
    STUDENT_ID,
    VOLUNTEER,
    now,
    open_check_in,
)
from shared.testing import bearer

EVENTS = "/api/v1/events"
KIOSK = "/api/v1/kiosk"
TEAM = f"{EVENTS}/{RUNNING}/check-in/team"


def add_team(client, *user_ids, event_id=RUNNING):
    return client.post(
        f"{EVENTS}/{event_id}/check-in/team", headers=LEADER, json={"user_ids": list(user_ids)}
    )


def start_kiosk(client, headers=LEADER, event_id=RUNNING):
    response = client.post(f"{EVENTS}/{event_id}/kiosks", headers=headers, json={"label": "Door"})
    assert response.status_code == 201, response.text
    return response.json()


def kiosk_headers(kiosk) -> dict[str, str]:
    return {"X-Kiosk-Token": kiosk["token"]}


# ---------------------------------------------------------------- check-in team


def test_team_member_runs_check_in_from_their_own_device(client):
    # STUDENT2 is a club member but not an organiser: no access until added to the team
    assert client.post(f"{EVENTS}/{RUNNING}/check-in/open", headers=STUDENT2).status_code == 403
    access = client.get(f"{EVENTS}/{RUNNING}/check-in/access", headers=STUDENT2).json()
    assert access == {
        "event_id": RUNNING,
        "can_check_in": False,
        "is_organiser": False,
        "is_staff": False,
    }

    team = add_team(client, STUDENT2_ID)
    assert team.status_code == 200
    assert [m["user_id"] for m in team.json()] == [STUDENT2_ID]
    assert client.get(f"{EVENTS}/{RUNNING}/check-in/access", headers=STUDENT2).json()[
        "can_check_in"
    ]

    assert client.post(f"{EVENTS}/{RUNNING}/check-in/open", headers=STUDENT2).status_code == 200
    scanned = client.post(
        f"{EVENTS}/{RUNNING}/check-ins", headers=STUDENT2, json={"ticket_code": "AAAA-AAAA-AAAA"}
    )
    assert scanned.status_code == 201
    summary = client.get(f"{EVENTS}/{RUNNING}/check-ins/summary", headers=STUDENT2).json()
    assert summary["checked_in"] == 1
    with db.session() as session:
        assert session.query(Attendance).one().checked_in_by_user_id == STUDENT2_ID


def test_only_organisers_manage_the_team(client):
    add_team(client, STUDENT2_ID)
    # team members can see the team but not change it
    assert client.get(TEAM, headers=STUDENT2).status_code == 200
    forbidden = client.post(TEAM, headers=STUDENT2, json={"user_ids": [STUDENT_ID]})
    assert forbidden.status_code == 403
    assert client.delete(f"{TEAM}/{STUDENT2_ID}", headers=STUDENT2).status_code == 403
    # and a team member can't issue certificates
    issue = client.post(f"/api/v1/certificates/events/{RUNNING}/issue", headers=STUDENT2)
    assert issue.status_code == 403

    assert client.delete(f"{TEAM}/{STUDENT2_ID}", headers=LEADER).status_code == 204
    assert client.post(f"{EVENTS}/{RUNNING}/check-in/open", headers=STUDENT2).status_code == 403
    assert client.delete(f"{TEAM}/{STUDENT2_ID}", headers=LEADER).status_code == 404


def test_only_club_members_can_join_the_team(client):
    response = add_team(client, NON_MEMBER_ID)
    assert response.status_code == 400
    assert response.json()["reason"] == "not_club_member"
    # adding someone twice is harmless
    add_team(client, STUDENT2_ID)
    assert len(add_team(client, STUDENT2_ID, STUDENT_ID).json()) == 2


def test_my_assignments_lists_upcoming_events(client):
    add_team(client, STUDENT2_ID)
    add_team(client, STUDENT2_ID, event_id=FUTURE)
    events = client.get("/api/v1/check-in/assignments/me", headers=STUDENT2).json()
    assert [e["event_id"] for e in events] == [RUNNING, FUTURE]
    assert client.get("/api/v1/check-in/assignments/me", headers=STUDENT).json() == []


# ---------------------------------------------------------------- kiosk


def test_kiosk_self_check_in_by_email_and_ids(client):
    open_check_in(client)
    kiosk = start_kiosk(client)
    headers = kiosk_headers(kiosk)

    info = client.get(KIOSK, headers=headers).json()
    assert info["title"] == f"Event {RUNNING}" and info["is_open"]
    assert info["registered"] == 2 and info["checked_in"] == 0 and info["label"] == "Door"

    by_email = client.post(
        f"{KIOSK}/check-in", headers=headers, json={"identifier": f" U{STUDENT_ID}@example.edu "}
    )
    assert by_email.status_code == 200, by_email.text
    body = by_email.json()
    assert body["status"] == "checked_in" and body["first_name"] == "Student"
    assert body["certificate"] is True and body["checked_in_count"] == 1

    again = client.post(
        f"{KIOSK}/check-in", headers=headers, json={"identifier": f"22{STUDENT_ID:05d}"}
    )
    assert again.json()["status"] == "already_checked_in"

    by_national_id = client.post(
        f"{KIOSK}/check-in", headers=headers, json={"identifier": f"10000000{STUDENT2_ID}"}
    )
    assert by_national_id.json()["status"] == "checked_in"

    with db.session() as session:
        rows = session.query(Attendance).all()
        assert {r.method for r in rows} == {CheckInMethod.KIOSK}
        assert {r.checked_in_by_user_id for r in rows} == {LEADER_ID}
        assert session.query(KioskSession).one().check_in_count == 2
    summary = client.get(f"{EVENTS}/{RUNNING}/check-ins/summary", headers=LEADER).json()
    assert summary["kiosk_count"] == 2


def test_kiosk_name_search_shows_only_masked_details(client):
    open_check_in(client)
    headers = kiosk_headers(start_kiosk(client))
    matches = client.post(f"{KIOSK}/search", headers=headers, json={"name": "stud 30"}).json()
    assert matches == [
        {
            "registration_id": 101,
            "display_name": "Student 3.",
            "email_hint": "u•••@example.edu",
            "checked_in": False,
        }
    ]
    assert "10000000" not in str(matches) and "22000" not in str(matches)
    assert client.post(f"{KIOSK}/search", headers=headers, json={"name": "st"}).status_code == 400

    picked = client.post(f"{KIOSK}/check-in", headers=headers, json={"registration_id": 101})
    assert picked.json()["status"] == "checked_in"
    assert client.post(f"{KIOSK}/search", headers=headers, json={"name": "student 30"}).json()[0][
        "checked_in"
    ]


def test_kiosk_rejects_unknown_people_and_closed_check_in(client):
    headers = kiosk_headers(start_kiosk(client))
    closed = client.post(
        f"{KIOSK}/check-in", headers=headers, json={"identifier": f"u{STUDENT_ID}@example.edu"}
    )
    assert closed.status_code == 409 and closed.json()["reason"] == "check_in_closed"

    open_check_in(client)
    unknown = client.post(f"{KIOSK}/check-in", headers=headers, json={"identifier": "nobody@x.y"})
    assert unknown.status_code == 404 and unknown.json()["reason"] == "not_registered"
    # a registration of another event can't be picked
    other = client.post(f"{KIOSK}/check-in", headers=headers, json={"registration_id": 104})
    assert other.status_code == 404
    both = client.post(
        f"{KIOSK}/check-in", headers=headers, json={"identifier": "x", "registration_id": 1}
    )
    assert both.status_code == 400


def test_kiosk_token_is_limited_and_can_be_ended(client):
    kiosk = start_kiosk(client)
    headers = kiosk_headers(kiosk)
    assert client.get(KIOSK).status_code == 401
    assert client.get(KIOSK, headers={"X-Kiosk-Token": "guess"}).status_code == 401
    # the kiosk token is not a login: organiser endpoints refuse it
    assert client.get(f"{EVENTS}/{RUNNING}/check-ins", headers=headers).status_code == 401

    listed = client.get(f"{EVENTS}/{RUNNING}/kiosks", headers=LEADER).json()
    assert [k["id"] for k in listed] == [kiosk["id"]] and "token" not in listed[0]

    ended = client.post(f"{EVENTS}/{RUNNING}/kiosks/{kiosk['id']}/end", headers=LEADER)
    assert ended.status_code == 204
    response = client.get(KIOSK, headers=headers)
    assert response.status_code == 401 and response.json()["reason"] == "kiosk_ended"
    assert client.get(f"{EVENTS}/{RUNNING}/kiosks", headers=LEADER).json() == []

    own = kiosk_headers(start_kiosk(client))
    assert client.post(f"{KIOSK}/end", headers=own).status_code == 204
    assert client.get(KIOSK, headers=own).status_code == 401


def test_who_can_start_a_kiosk(client):
    assert client.post(f"{EVENTS}/{RUNNING}/kiosks", headers=STUDENT2, json={}).status_code == 403
    add_team(client, STUDENT2_ID)
    start_kiosk(client, headers=STUDENT2)
    # drafts can't have one
    draft = client.post(f"{EVENTS}/4/kiosks", headers=LEADER, json={})
    assert draft.status_code == 409 and draft.json()["reason"] == "not_published"


# ---------------------------------------------------------------- volunteer export


def attend(user_id: int, event_id: int) -> None:
    with db.session() as session:
        session.add(
            Attendance(
                event_id=event_id,
                club_id=CLUB_ID,
                registration_id=user_id * 1000 + event_id,
                user_id=user_id,
                ticket_code=f"T{user_id}-{event_id}",
                method=CheckInMethod.QR,
                checked_in_at=now(),
                checked_in_by_user_id=LEADER_ID,
            )
        )
        session.commit()


def test_admin_exports_volunteers_with_national_ids(client):
    attend(STUDENT_ID, VOLUNTEER)
    attend(STUDENT2_ID, VOLUNTEER)
    attend(STUDENT_ID, RUNNING)  # not a volunteering event: left out of the club export

    response = client.get(f"/api/v1/volunteering/export?event_id={VOLUNTEER}", headers=ADMIN)
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/csv")
    assert 'filename="Volunteer hours - Event 8.csv"' in response.headers["content-disposition"]
    text = response.content.decode("utf-8")
    assert text.startswith("﻿")
    rows = list(csv.reader(io.StringIO(text.lstrip("﻿"))))
    assert rows[0][:3] == ["Student name", "Email", "National ID"]
    assert rows[0][-1] == "Volunteer hours"
    assert sorted(r[2] for r in rows[1:]) == [f"10000000{STUDENT_ID}", f"10000000{STUDENT2_ID}"]
    assert {r[-1] for r in rows[1:]} == {"3"}

    club = client.get(f"/api/v1/volunteering/export?club_id={CLUB_ID}", headers=ADMIN)
    assert len(list(csv.reader(io.StringIO(club.content.decode("utf-8-sig"))))) == 3


def test_export_is_admin_only_and_needs_a_volunteering_event(client):
    url = f"/api/v1/volunteering/export?event_id={VOLUNTEER}"
    assert client.get(url, headers=LEADER).status_code == 403
    assert client.get(url, headers=bearer(STUDENT_ID)).status_code == 403
    regular = client.get(f"/api/v1/volunteering/export?event_id={RUNNING}", headers=ADMIN)
    assert regular.status_code == 400 and regular.json()["reason"] == "not_volunteer_event"
    both = f"/api/v1/volunteering/export?event_id={VOLUNTEER}&club_id={CLUB_ID}"
    assert client.get(both, headers=ADMIN).status_code == 400


def test_all_clubs_export_and_report(client):
    attend(STUDENT_ID, VOLUNTEER)
    attend(STUDENT2_ID, VOLUNTEER)
    every_club = client.get("/api/v1/volunteering/export", headers=ADMIN)
    assert every_club.status_code == 200
    assert 'filename="Volunteer hours - All clubs.csv"' in (
        every_club.headers["content-disposition"]
    )
    assert len(list(csv.reader(io.StringIO(every_club.content.decode("utf-8-sig"))))) == 3

    report = client.get(f"/api/v1/volunteering/report?club_id={CLUB_ID}", headers=ADMIN).json()
    assert report["total_hours"] == 6 and report["record_count"] == 2
    assert report["student_count"] == 2 and report["event_count"] == 1
    assert report["missing_national_id"] == 0
    assert {s["national_id"] for s in report["students"]} == {
        f"10000000{STUDENT_ID}",
        f"10000000{STUDENT2_ID}",
    }
    assert report["records"][0]["club_name"] == "Computer Science Club"

    # a date range that ends before the event leaves it out
    past = client.get(
        "/api/v1/volunteering/report?end_time=2000-01-01T00:00:00Z", headers=ADMIN
    ).json()
    assert past["record_count"] == 0 and past["students"] == []


def test_report_is_admin_only(client):
    assert client.get("/api/v1/volunteering/report", headers=LEADER).status_code == 403
    assert client.get("/api/v1/volunteering/report", headers=STUDENT).status_code == 403
    naive = client.get("/api/v1/volunteering/report?start_time=2026-09-01T00:00", headers=ADMIN)
    assert naive.status_code == 400
