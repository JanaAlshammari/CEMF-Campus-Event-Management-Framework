"""Tests for internal club / committee activities credited as volunteer hours."""

from datetime import timedelta

from services.attendance_service.tests.conftest import (
    ADMIN,
    CLUB_ID,
    LEADER,
    NON_MEMBER_ID,
    PRESIDENT,
    STUDENT,
    STUDENT2_ID,
    STUDENT_ID,
    now,
)

URL = f"/api/v1/clubs/{CLUB_ID}/activities"


def body(**overrides):
    data = {
        "title": "Poster design for the hackathon",
        "kind": "club_task",
        "activity_date": (now() - timedelta(days=2)).date().isoformat(),
        "hours": 2,
        "participant_ids": [STUDENT_ID, STUDENT2_ID],
    }
    data.update(overrides)
    return data


def test_president_records_an_activity_that_counts_as_volunteer_hours(client):
    created = client.post(URL, headers=PRESIDENT, json=body())
    assert created.status_code == 201, created.text
    activity = created.json()
    assert activity["total_hours"] == 4 and len(activity["participants"]) == 2
    assert activity["committee_name"] == "" and activity["can_delete"] is True

    mine = client.get("/api/v1/volunteering/me", headers=STUDENT).json()
    assert mine["total_hours"] == 2
    [entry] = mine["events"]
    assert entry["kind"] == "activity" and entry["activity_kind"] == "club_task"
    assert entry["title"] == "Poster design for the hackathon" and entry["event_id"] is None

    report = client.get(f"/api/v1/volunteering/report?club_id={CLUB_ID}", headers=ADMIN).json()
    assert report["total_hours"] == 4 and report["event_count"] == 1
    assert {r["source"] for r in report["records"]} == {"activity"}
    assert [a["id"] for a in client.get(URL, headers=LEADER).json()] == [activity["id"]]


def test_activity_hours_appear_in_term_certificates(client):
    client.post(URL, headers=PRESIDENT, json=body(participant_ids=[STUDENT_ID], hours=3.5))
    term = {
        "term_label": "Fall 2026",
        "start_time": (now() - timedelta(days=30)).isoformat(),
        "end_time": (now() - timedelta(minutes=1)).isoformat(),
    }
    [cert] = client.post("/api/v1/volunteering/term-certificates", headers=ADMIN, json=term).json()[
        "certificates"
    ]
    assert cert["user_id"] == STUDENT_ID and cert["volunteer_hours"] == 3.5


def test_committee_leaders_record_only_for_their_committees(client):
    no_committee = client.post(URL, headers=LEADER, json=body())
    assert no_committee.status_code == 400 and no_committee.json()["reason"] == "committee_required"
    not_theirs = client.post(URL, headers=LEADER, json=body(committee_id=2))
    assert not_theirs.status_code == 403 and not_theirs.json()["reason"] == "not_your_committee"
    meeting = client.post(
        URL,
        headers=LEADER,
        json=body(committee_id=1, kind="committee_meeting", title="Weekly meeting"),
    )
    assert meeting.status_code == 201 and meeting.json()["committee_name"] == "Media"
    # the president records for any committee
    assert client.post(URL, headers=PRESIDENT, json=body(committee_id=2)).status_code == 201


def test_activity_rules(client):
    future = body(activity_date=(now() + timedelta(days=2)).date().isoformat())
    late = client.post(URL, headers=PRESIDENT, json=future)
    assert late.status_code == 400 and late.json()["reason"] == "activity_in_future"
    outsider = client.post(URL, headers=PRESIDENT, json=body(participant_ids=[NON_MEMBER_ID]))
    assert outsider.status_code == 400 and outsider.json()["reason"] == "not_club_member"
    assert client.post(URL, headers=PRESIDENT, json=body(hours=0.3)).status_code == 400
    assert client.post(URL, headers=STUDENT, json=body()).status_code == 403
    assert client.get(URL, headers=STUDENT).status_code == 403


def test_deleting_activities(client):
    by_leader = client.post(URL, headers=LEADER, json=body(committee_id=1)).json()
    by_president = client.post(URL, headers=PRESIDENT, json=body()).json()
    assert client.delete(f"{URL}/{by_president['id']}", headers=LEADER).status_code == 403
    assert client.delete(f"{URL}/{by_leader['id']}", headers=LEADER).status_code == 204
    assert client.delete(f"{URL}/{by_president['id']}", headers=PRESIDENT).status_code == 204
    assert client.get("/api/v1/volunteering/me", headers=STUDENT).json()["total_hours"] == 0
    assert client.delete(f"{URL}/999", headers=PRESIDENT).status_code == 404
