"""Tests for the notifications center and what triggers notifications."""

from services.club_service.application_questions import APPLICATION_QUESTIONS
from services.club_service.models import ClubFavorite, ClubRole
from services.club_service.tests.conftest import auth

API = "/api/v1"
SERVICE_HEADERS = {"X-Service-Key": "test-internal-service-key"}
ANSWERS = {q.key: "Answer" for q in APPLICATION_QUESTIONS}


def _notifications(client, user, **params):
    return client.get(f"{API}/notifications", headers=auth(user), params=params).json()


def _unread(client, user):
    return client.get(f"{API}/notifications/unread-count", headers=auth(user)).json()[
        "unread_count"
    ]


def _announce(client, user, club_id, **fields):
    body = {"title": "Python workshop", "body": "Join us on Sunday.", "audience": "public"}
    body.update(fields)
    response = client.post(f"{API}/clubs/{club_id}/announcements", headers=auth(user), json=body)
    assert response.status_code == 201, response.text
    return response.json()


def _setup(make_user, make_club, add_member, session):
    """A club with a leader, a member, a fan (favorite, not member) and an outsider."""
    club = make_club(name="Robotics Club")
    leader, member, fan, outsider = (
        make_user(full_name=n) for n in ("Leader", "Member", "Fan", "Outsider")
    )
    add_member(leader, club, ClubRole.COMMITTEE_LEADER)
    add_member(member, club)
    session.add(ClubFavorite(user_id=fan.id, club_id=club.id))
    session.commit()
    return club, leader, member, fan, outsider


# ---------------------------------------------------------------- applications


def test_applicant_is_notified_of_acceptance_and_rejection(
    client, make_user, make_club, add_member
):
    president, student = make_user(), make_user()
    club, other = make_club(name="Robotics Club"), make_club(name="Debate Club")
    add_member(president, club, ClubRole.PRESIDENT)
    add_member(president, other, ClubRole.PRESIDENT)
    for c, decision in ((club, "accepted"), (other, "rejected")):
        app_id = client.post(
            f"{API}/clubs/{c.id}/applications",
            headers=auth(student),
            json={"answers": ANSWERS, "major": "Law"},
        ).json()["id"]
        client.patch(
            f"{API}/clubs/{c.id}/applications/{app_id}",
            headers=auth(president),
            json={"decision": decision},
        )

    page = _notifications(client, student)
    assert page["unread_count"] == 2
    rejected, accepted = page["items"]
    assert accepted["kind"] == "application_accepted"
    assert "Robotics Club" in accepted["title"]
    assert accepted["link"] == f"/pages/club.html?id={club.id}"
    assert rejected["kind"] == "application_rejected"
    assert "Debate Club" in rejected["title"]
    assert _notifications(client, president)["total"] == 0


# ---------------------------------------------------------------- announcements


def test_public_announcement_notifies_members_and_fans(
    client, make_user, make_club, add_member, session
):
    club, leader, member, fan, outsider = _setup(make_user, make_club, add_member, session)
    _announce(client, leader, club.id, title="Robot build night")

    for user in (member, fan):
        [n] = _notifications(client, user)["items"]
        assert n["kind"] == "announcement"
        assert n["title"] == "Robotics Club: Robot build night"
        assert n["body"] == "Join us on Sunday."
        assert n["link"] == f"/pages/club.html?id={club.id}#announcements"
        assert n["read_at"] is None
    assert _unread(client, outsider) == 0
    assert _unread(client, leader) == 0  # the author isn't notified


def test_members_only_announcement_skips_fans(client, make_user, make_club, add_member, session):
    club, leader, member, fan, _ = _setup(make_user, make_club, add_member, session)
    _announce(client, leader, club.id, audience="members")
    assert _unread(client, member) == 1
    assert _unread(client, fan) == 0


def test_volunteer_call_has_its_own_notification(client, make_user, make_club, add_member, session):
    club, leader, member, _, _ = _setup(make_user, make_club, add_member, session)
    _announce(client, leader, club.id, title="Help at open day", kind="volunteer_call")
    [n] = _notifications(client, member)["items"]
    assert n["kind"] == "volunteer_call"
    assert n["title"] == "Volunteer call from Robotics Club: Help at open day"


def test_long_body_is_shortened_in_notification(client, make_user, make_club, add_member, session):
    club, leader, member, _, _ = _setup(make_user, make_club, add_member, session)
    _announce(client, leader, club.id, body="word " * 200)
    [n] = _notifications(client, member)["items"]
    assert len(n["body"]) <= 200 and n["body"].endswith("…")


def test_inactive_users_are_not_notified(client, make_user, make_club, add_member, session):
    club, leader, member, _, _ = _setup(make_user, make_club, add_member, session)
    member.is_active = False
    session.commit()
    _announce(client, leader, club.id)
    from services.club_service.models import Notification

    assert session.query(Notification).filter_by(user_id=member.id).count() == 0


# ---------------------------------------------------------------- events (internal)


def test_published_event_notifies_members_and_fans(
    client, make_user, make_club, add_member, session
):
    club, leader, member, fan, outsider = _setup(make_user, make_club, add_member, session)
    body = {
        "event_id": 55,
        "title": "Intro to Arduino",
        "start_time": "2026-12-05T10:00:00Z",
        "location": "Lab 3",
        "published_by_user_id": leader.id,
    }
    url = f"{API}/internal/clubs/{club.id}/event-published"
    assert client.post(url, json=body).status_code == 403  # service key required
    response = client.post(url, json=body, headers=SERVICE_HEADERS)
    assert response.status_code == 200
    assert response.json() == {"notified": 2}

    [n] = _notifications(client, fan)["items"]
    assert n["kind"] == "event_published"
    assert n["title"] == "New event from Robotics Club: Intro to Arduino"
    assert n["link"] == "/pages/event.html?id=55"
    assert _unread(client, member) == 1
    assert _unread(client, leader) == 0
    assert _unread(client, outsider) == 0


def test_event_of_inactive_club_notifies_nobody(client, make_user, make_club, add_member, session):
    club, leader, member, _, _ = _setup(make_user, make_club, add_member, session)
    club.is_active = False
    session.commit()
    body = {"event_id": 1, "title": "x", "start_time": "2026-12-05T10:00:00Z"}
    url = f"{API}/internal/clubs/{club.id}/event-published"
    assert client.post(url, json=body, headers=SERVICE_HEADERS).json() == {"notified": 0}


# ---------------------------------------------------------------- reading


def test_mark_one_and_mark_all_as_read(client, make_user, make_club, add_member, session):
    club, leader, member, _, _ = _setup(make_user, make_club, add_member, session)
    for i in range(3):
        _announce(client, leader, club.id, title=f"News {i}")
    first, second, third = _notifications(client, member)["items"]
    assert first["title"] == "Robotics Club: News 2"  # newest first

    read = client.post(f"{API}/notifications/{second['id']}/read", headers=auth(member))
    assert read.status_code == 200 and read.json()["read_at"] is not None
    assert _unread(client, member) == 2
    unread = _notifications(client, member, unread_only="true")
    assert [n["id"] for n in unread["items"]] == [first["id"], third["id"]]

    done = client.post(f"{API}/notifications/read-all", headers=auth(member))
    assert done.json() == {"updated": 2}
    assert _unread(client, member) == 0
    assert _notifications(client, member)["total"] == 3
    assert client.post(f"{API}/notifications/read-all", headers=auth(member)).json() == {
        "updated": 0
    }


def test_cannot_read_someone_elses_notification(client, make_user, make_club, add_member, session):
    club, leader, member, fan, _ = _setup(make_user, make_club, add_member, session)
    _announce(client, leader, club.id)
    [n] = _notifications(client, member)["items"]
    assert client.post(f"{API}/notifications/{n['id']}/read", headers=auth(fan)).status_code == 404
    assert _unread(client, member) == 1


def test_notifications_require_login(client):
    assert client.get(f"{API}/notifications").status_code == 401


# ---------------------------------------------------------------- venue / equipment decisions


def test_booking_decisions_notify_the_requester_and_the_club_leads(
    client, make_user, make_club, add_member
):
    club = make_club(name="Drama Club")
    president, vp, leader, member = make_user(), make_user(), make_user(), make_user()
    add_member(president, club, ClubRole.PRESIDENT)
    add_member(vp, club, ClubRole.VICE_PRESIDENT)
    add_member(leader, club, ClubRole.COMMITTEE_LEADER)
    add_member(member, club)
    body = {
        "booking_id": 4,
        "approved": False,
        "resource_name": "Main Auditorium",
        "start_time": "2026-12-01T09:30:00+00:00",
        "end_time": "2026-12-01T12:30:00+00:00",
        "booked_by_user_id": leader.id,
        "note": "Closed for maintenance",
    }
    url = f"{API}/internal/clubs/{club.id}/booking-decision"
    assert client.post(url, json=body).status_code == 403  # internal only
    r = client.post(url, headers=SERVICE_HEADERS, json=body)
    assert r.status_code == 200 and r.json() == {"notified": 3}
    [note] = _notifications(client, leader)["items"]
    assert note["kind"] == "booking_rejected"
    assert note["title"] == "Booking rejected: Main Auditorium"
    assert "Closed for maintenance" in note["body"]
    assert note["link"] == f"/pages/resources.html?club={club.id}#requests"
    assert _unread(client, president) == 1 and _unread(client, vp) == 1
    assert _unread(client, member) == 0
    body["approved"] = True
    r = client.post(url, headers=SERVICE_HEADERS, json=body)
    assert _notifications(client, leader)["items"][0]["kind"] == "booking_approved"


# ---------------------------------------------------------------- categories (page tabs)


def test_notifications_are_sorted_into_categories(
    client, make_user, make_club, add_member, session
):
    from services.club_service.models import Notification, NotificationKind

    club, leader, member, fan, _ = _setup(make_user, make_club, add_member, session)
    followed = make_club(name="Chess Club")
    session.add(ClubFavorite(user_id=member.id, club_id=followed.id))
    session.commit()
    _announce(client, leader, club.id, title="Club news")  # clubs (member) / followed (fan)
    chess_leader = make_user()
    add_member(chess_leader, followed, ClubRole.PRESIDENT)
    _announce(client, chess_leader, followed.id, title="Chess night")  # followed (member)
    for kind in (
        NotificationKind.BOOKING_APPROVED,
        NotificationKind.CERTIFICATE_PUBLISHED,
        NotificationKind.SUGGESTION_UPDATE,
    ):
        session.add(Notification(user_id=member.id, kind=kind, title=kind.value, club_id=club.id))
    session.commit()

    items = _notifications(client, member, limit=20)["items"]
    by_kind = {(n["kind"], n["title"]): n["category"] for n in items}
    assert by_kind[("announcement", "Robotics Club: Club news")] == "clubs"
    assert by_kind[("announcement", "Chess Club: Chess night")] == "followed"
    assert by_kind[("booking_approved", "booking_approved")] == "bookings"
    assert by_kind[("certificate_published", "certificate_published")] == "events"
    assert by_kind[("suggestion_update", "suggestion_update")] == "other"
    [fan_note] = _notifications(client, fan)["items"]
    assert fan_note["category"] == "followed"

    followed_only = _notifications(client, member, category="followed")
    assert [n["title"] for n in followed_only["items"]] == ["Chess Club: Chess night"]
    assert followed_only["total"] == 1
    assert _notifications(client, member, category="bookings")["total"] == 1
    assert (
        client.get(
            f"{API}/notifications", headers=auth(member), params={"category": "nope"}
        ).status_code
        == 400
    )

    summary = client.get(f"{API}/notifications/summary", headers=auth(member)).json()
    assert summary["unread_count"] == 5
    assert summary["categories"] == {
        "clubs": {"total": 1, "unread": 1},
        "followed": {"total": 1, "unread": 1},
        "events": {"total": 1, "unread": 1},
        "bookings": {"total": 1, "unread": 1},
        "other": {"total": 1, "unread": 1},
    }

    done = client.post(
        f"{API}/notifications/read-all", headers=auth(member), params={"category": "followed"}
    )
    assert done.json() == {"updated": 1}
    summary = client.get(f"{API}/notifications/summary", headers=auth(member)).json()
    assert summary["unread_count"] == 4
    assert summary["categories"]["followed"] == {"total": 1, "unread": 0}
    assert summary["categories"]["clubs"]["unread"] == 1
    read = client.post(f"{API}/notifications/{items[0]['id']}/read", headers=auth(member))
    assert read.json()["category"] == items[0]["category"]
