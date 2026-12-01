"""Build (and optionally verify) the CEMF Postman collection and environment.

Every request is defined once below. From those definitions this script writes:
  postman/CEMF.postman_collection.json        (requests + JavaScript tests)
  postman/CEMF.local.postman_environment.json (base URLs, demo logins, saved ids)

Usage (from the project root):
    python -m scripts.build_postman            # regenerate the two JSON files
    python -m scripts.build_postman --check    # also run the same requests against the
                                               # running services and check every status

The requests run in order on the seeded demo data (`python -m scripts.seed`), save
tokens and ids into environment variables for later requests, and clean up after
themselves (the event they create is cancelled at the end).
"""

import argparse
import json
import re
import sys
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any

import httpx

from shared.config import PROJECT_ROOT, get_settings

POSTMAN_DIR = PROJECT_ROOT / "postman"
COLLECTION_FILE = POSTMAN_DIR / "CEMF.postman_collection.json"
ENVIRONMENT_FILE = POSTMAN_DIR / "CEMF.local.postman_environment.json"

SERVICE_VARS = {
    "club": "club_url",
    "event": "event_url",
    "registration": "registration_url",
    "attendance": "attendance_url",
    "feedback": "feedback_url",
    "resource": "resource_url",
}


@dataclass
class Save:
    """Store a value from the JSON response in an environment variable."""

    var: str
    js: str  # JavaScript expression using `body`
    py: Callable[[Any], Any]  # same logic in Python, for --check


@dataclass
class Req:
    """One request in the collection."""

    name: str
    method: str
    service: str
    path: str
    token: str | None = None  # environment variable holding the bearer token
    body: dict[str, Any] | None = None
    status: int = 200
    reason: str | None = None  # expected `reason` in an error body
    saves: list[Save] = field(default_factory=list)
    description: str = ""


def _start_in_days(days: int, hours: int = 0) -> str:
    """ISO time `days` from now, at the top of the hour, ending in Z like JavaScript's
    toISOString() (a "+00:00" would turn into a space inside a query string)."""
    base = datetime.now(timezone.utc).replace(minute=0, second=0, microsecond=0)
    return (base + timedelta(days=days, hours=hours)).isoformat().replace("+00:00", "Z")


# Pre-request script for the event-creation request (JavaScript + Python twin).
NEW_EVENT_TIMES_JS = [
    "const start = new Date(Date.now() + 7 * 24 * 3600 * 1000); start.setUTCMinutes(0, 0, 0);",
    "pm.environment.set('new_event_start', start.toISOString());",
    "const end = new Date(start.getTime() + 2 * 3600 * 1000);",
    "pm.environment.set('new_event_end', end.toISOString());",
]


def new_event_times_py(env: dict[str, str]) -> None:
    """Python twin of NEW_EVENT_TIMES_JS."""
    env["new_event_start"] = _start_in_days(7)
    env["new_event_end"] = _start_in_days(7, 2)


FOLDERS: dict[str, list[Req]] = {
    "0. Authentication": [
        Req(
            "Log in as admin",
            "POST",
            "club",
            "/auth/login",
            body={"email": "{{admin_email}}", "password": "{{demo_password}}"},
            saves=[Save("admin_token", "body.access_token", lambda b: b["access_token"])],
            description="Protected requests send `Authorization: Bearer <token>` (8-hour JWT).",
        ),
        Req(
            "Log in as club president",
            "POST",
            "club",
            "/auth/login",
            body={"email": "{{president_email}}", "password": "{{demo_password}}"},
            saves=[Save("president_token", "body.access_token", lambda b: b["access_token"])],
        ),
        Req(
            "Log in as committee leader",
            "POST",
            "club",
            "/auth/login",
            body={"email": "{{leader_email}}", "password": "{{demo_password}}"},
            saves=[Save("leader_token", "body.access_token", lambda b: b["access_token"])],
        ),
        Req(
            "Log in as student",
            "POST",
            "club",
            "/auth/login",
            body={"email": "{{student_email}}", "password": "{{demo_password}}"},
            saves=[Save("student_token", "body.access_token", lambda b: b["access_token"])],
        ),
        Req(
            "Wrong password gives a generic 401",
            "POST",
            "club",
            "/auth/login",
            body={"email": "{{student_email}}", "password": "wrong-password-1"},
            status=401,
        ),
        Req("Current user + memberships", "GET", "club", "/auth/me", token="student_token"),
    ],
    "1. Club & Membership": [
        Req(
            "Browse clubs",
            "GET",
            "club",
            "/clubs?q=computer",
            token="student_token",
            saves=[Save("club_id", "body.items[0].id", lambda b: b["items"][0]["id"])],
        ),
        Req(
            "Club profile (founded year, college, achievements, leadership)",
            "GET",
            "club",
            "/clubs/{{club_id}}",
            token="student_token",
            saves=[Save("college_id", "body.college_id", lambda b: b["college_id"])],
        ),
        Req(
            "Colleges (Clubs page tabs, with club counts)",
            "GET",
            "club",
            "/colleges",
            token="student_token",
        ),
        Req(
            "Clubs of one college",
            "GET",
            "club",
            "/clubs?college_id={{college_id}}",
            token="student_token",
        ),
        Req(
            "Favorite a club (no membership needed)",
            "PUT",
            "club",
            "/clubs/{{club_id}}/favorite",
            token="student_token",
        ),
        Req(
            "My favorite clubs",
            "GET",
            "club",
            "/clubs?favorites=true",
            token="student_token",
        ),
        Req(
            "Remove the favorite",
            "DELETE",
            "club",
            "/clubs/{{club_id}}/favorite",
            token="student_token",
        ),
        Req(
            "My profile (with email and favorites)",
            "GET",
            "club",
            "/profiles/me",
            token="leader_token",
            saves=[Save("leader_id", "body.id", lambda b: b["id"])],
        ),
        Req(
            "Edit my profile (LinkedIn link, X @handle)",
            "PATCH",
            "club",
            "/profiles/me",
            token="leader_token",
            body={
                "major": "Software Engineering",
                "linkedin_url": "linkedin.com/in/omar-alharbi-demo",
                "x_url": "@omar_demo",
            },
        ),
        Req(
            "A member's profile (no contact details)",
            "GET",
            "club",
            "/profiles/{{leader_id}}",
            token="student_token",
        ),
        Req(
            "Club application form (student)",
            "GET",
            "club",
            "/clubs/{{club_id}}/application-form",
            token="student_token",
            description="The 4 application questions in English and Arabic (the last is "
            "optional), the student's details prefilled from their profile, and "
            "`can_apply` / `blocked_reason`. Apply with `POST /clubs/{id}/applications` and "
            '`{"answers": {"why_this_club": "...", "contribution": "...", '
            '"event_idea": "...", "about_you": "..."}, "save_to_profile": false}`.',
        ),
        Req(
            "Club members (roster)",
            "GET",
            "club",
            "/clubs/{{club_id}}/roster",
            token="student_token",
        ),
        Req(
            "Share a club post (member)",
            "POST",
            "club",
            "/clubs/{{club_id}}/posts",
            token="leader_token",
            body={"body": "Postman says hello to the club!"},
            status=201,
            saves=[Save("post_id", "body.id", lambda b: b["id"])],
        ),
        Req(
            "Club posts feed",
            "GET",
            "club",
            "/clubs/{{club_id}}/posts",
            token="leader_token",
        ),
        Req(
            "Club posts read by a non-member (public)",
            "GET",
            "club",
            "/clubs/{{club_id}}/posts",
            token="student_token",
        ),
        Req(
            "Non-member tries to post (403)",
            "POST",
            "club",
            "/clubs/{{club_id}}/posts",
            token="student_token",
            body={"body": "Can I post here?"},
            status=403,
            reason="members_only",
        ),
        Req(
            "Delete the post (author)",
            "DELETE",
            "club",
            "/clubs/{{club_id}}/posts/{{post_id}}",
            token="leader_token",
            status=204,
        ),
        Req(
            "Post a public announcement as the club (leader)",
            "POST",
            "club",
            "/clubs/{{club_id}}/announcements",
            token="leader_token",
            body={
                "title": "Postman workshop",
                "body": "A public workshop announced from Postman.",
                "audience": "public",
                "kind": "workshop",
            },
            status=201,
            saves=[Save("announcement_id", "body.id", lambda b: b["id"])],
            description="Public announcements appear on the club page and the campus feed, "
            "and notify the club's members and the students who favorited it. "
            '`"audience": "members"` keeps it to (and notifies only) members.',
        ),
        Req(
            "Post a members-only announcement (leader)",
            "POST",
            "club",
            "/clubs/{{club_id}}/announcements",
            token="leader_token",
            body={
                "title": "Postman members meeting",
                "body": "Only club members can see this.",
                "audience": "members",
            },
            status=201,
            saves=[Save("members_announcement_id", "body.id", lambda b: b["id"])],
        ),
        Req(
            "Club announcements seen by a non-member (public only)",
            "GET",
            "club",
            "/clubs/{{club_id}}/announcements",
            token="student_token",
            description="`includes_members_only` is false: members-only announcements are "
            "hidden from students who aren't members.",
        ),
        Req(
            "Students can't post announcements as the club (403)",
            "POST",
            "club",
            "/clubs/{{club_id}}/announcements",
            token="student_token",
            body={
                "title": "Not allowed",
                "body": "Students can't post as the club.",
                "audience": "public",
            },
            status=403,
        ),
        Req(
            "Campus announcements feed (public, by college)",
            "GET",
            "club",
            "/announcements?limit=10",
            token="student_token",
            description="Add `college_id` for a college tab, `club_id` for one club, `kind` "
            "(workshop, volunteer_call, general), or `mine=true` for the student's own clubs "
            "(then `audience=public|members` too).",
        ),
        Req(
            "Clubs for the feed's club filter",
            "GET",
            "club",
            "/announcements/clubs?mine=true",
            token="leader_token",
            description="All active clubs, or with `mine=true` the clubs you joined "
            "(`is_member`) or favorited; `college_id` narrows to one college.",
        ),
        Req(
            "My notifications (student)",
            "GET",
            "club",
            "/notifications?limit=10",
            token="student_token",
        ),
        Req(
            "Unread notification count (header bell)",
            "GET",
            "club",
            "/notifications/unread-count",
            token="student_token",
        ),
        Req(
            "Mark all notifications as read",
            "POST",
            "club",
            "/notifications/read-all",
            token="student_token",
        ),
        Req(
            "Delete the public announcement (leader)",
            "DELETE",
            "club",
            "/clubs/{{club_id}}/announcements/{{announcement_id}}",
            token="leader_token",
            status=204,
        ),
        Req(
            "Delete the members-only announcement (leader)",
            "DELETE",
            "club",
            "/clubs/{{club_id}}/announcements/{{members_announcement_id}}",
            token="leader_token",
            status=204,
        ),
        Req(
            "Committees of the club (leader)",
            "GET",
            "club",
            "/clubs/{{club_id}}/committees",
            token="leader_token",
            description="Club members and admins see the committees; `channel_id` is set for "
            "the ones whose chat group you can open.",
        ),
        Req(
            "Create a committee with its chat group (president)",
            "POST",
            "club",
            "/clubs/{{club_id}}/committees",
            token="president_token",
            body={"name": "Outreach (Postman)", "description": "Created by the Postman run"},
            status=201,
            saves=[Save("committee_id", "body.id", lambda b: b["id"])],
        ),
        Req(
            "Students can't create committees (403)",
            "POST",
            "club",
            "/clubs/{{club_id}}/committees",
            token="student_token",
            body={"name": "Not allowed"},
            status=403,
        ),
        Req(
            "My chat groups (leader)",
            "GET",
            "club",
            "/chat/channels",
            token="leader_token",
            saves=[
                Save(
                    "leadership_channel_id",
                    'body.find((c) => c.kind === "leadership").id',
                    lambda b: next(c["id"] for c in b if c["kind"] == "leadership"),
                )
            ],
            description="Club members, the committees you're in (or lead) and, for the "
            "president and committee leaders, Leadership.",
        ),
        Req(
            "Post in the leadership group (leader)",
            "POST",
            "club",
            "/chat/channels/{{leadership_channel_id}}/messages",
            token="leader_token",
            body={"body": "Postman check: hello leaders"},
            status=201,
            saves=[Save("chat_message_id", "body.id", lambda b: b["id"])],
        ),
        Req(
            "Students outside the group can't read it (403)",
            "GET",
            "club",
            "/chat/channels/{{leadership_channel_id}}/messages",
            token="student_token",
            status=403,
            description="Access follows the current membership and role on every request.",
        ),
        Req(
            "Leadership group messages (president)",
            "GET",
            "club",
            "/chat/channels/{{leadership_channel_id}}/messages?limit=20",
            token="president_token",
        ),
        Req(
            "Unread chat messages (president)",
            "GET",
            "club",
            "/chat/unread-count",
            token="president_token",
        ),
        Req(
            "Mark the leadership group read (president)",
            "POST",
            "club",
            "/chat/channels/{{leadership_channel_id}}/read",
            token="president_token",
        ),
        Req(
            "Edit your own message (leader)",
            "PATCH",
            "club",
            "/chat/messages/{{chat_message_id}}",
            token="leader_token",
            body={"body": "Postman check: hello leaders (edited)"},
        ),
        Req(
            "The president deletes a message (moderation)",
            "DELETE",
            "club",
            "/chat/messages/{{chat_message_id}}",
            token="president_token",
            status=204,
        ),
        Req(
            "Delete the committee and its chat group (president)",
            "DELETE",
            "club",
            "/clubs/{{club_id}}/committees/{{committee_id}}",
            token="president_token",
            status=204,
        ),
        Req(
            "Delete a college that still has clubs (409)",
            "DELETE",
            "club",
            "/colleges/{{college_id}}",
            token="admin_token",
            status=409,
            reason="college_has_clubs",
        ),
        Req(
            "My global + club role (leader)",
            "GET",
            "club",
            "/clubs/{{club_id}}/access",
            token="leader_token",
        ),
        Req(
            "Pending applications (president)",
            "GET",
            "club",
            "/clubs/{{club_id}}/applications?status_filter=pending",
            token="president_token",
        ),
        Req(
            "Pending applications (committee leader)",
            "GET",
            "club",
            "/clubs/{{club_id}}/applications?status_filter=pending",
            token="leader_token",
            description="Committee leaders review applications too (members and roles stay "
            "with the president).",
        ),
        Req(
            "Member list (president)",
            "GET",
            "club",
            "/clubs/{{club_id}}/members",
            token="president_token",
        ),
        Req(
            "Students can't see the member list",
            "GET",
            "club",
            "/clubs/{{club_id}}/members",
            token="student_token",
            status=403,
        ),
        Req(
            "Register a new student account",
            "POST",
            "club",
            "/auth/register",
            body={
                "email": "postman{{$timestamp}}@example.edu",
                "full_name": "Postman Student",
                "password": "Postman123",
            },
            status=201,
        ),
        Req(
            "Search users (admin)",
            "GET",
            "club",
            "/users?role=student&limit=5",
            token="admin_token",
        ),
    ],
    "2. Resources": [
        Req(
            "Search resources",
            "GET",
            "resource",
            "/resources?resource_type=hall",
            token="leader_token",
            saves=[Save("hall_id", "body.items[0].id", lambda b: b["items"][0]["id"])],
        ),
        Req(
            "Equipment in stock",
            "GET",
            "resource",
            "/resources?venues=false&q=projector",
            token="leader_token",
            saves=[Save("projector_id", "body.items[0].id", lambda b: b["items"][0]["id"])],
            description="`venues=false` lists equipment; `quantity` is the number in stock. "
            "`venues=true` lists rooms, halls and labs.",
        ),
        Req(
            "All bookings (admin)",
            "GET",
            "resource",
            "/bookings?status_filter=confirmed",
            token="admin_token",
        ),
    ],
    "3. Events": [
        Req(
            "Browse published events",
            "GET",
            "event",
            "/events?q=python",
            token="student_token",
            saves=[Save("event_id", "body.items[0].id", lambda b: b["items"][0]["id"])],
        ),
        Req("Event details", "GET", "event", "/events/{{event_id}}", token="student_token"),
        Req(
            "Create a draft event (leader)",
            "POST",
            "event",
            "/events",
            token="leader_token",
            body={
                "club_id": "{{club_id}}",
                "title": "Postman Demo Event",
                "description": "Created by the Postman collection",
                "location": "Main Auditorium",
                "start_time": "{{new_event_start}}",
                "end_time": "{{new_event_end}}",
                "capacity": 2,
            },
            status=201,
            saves=[Save("new_event_id", "body.id", lambda b: b["id"])],
        ),
        Req(
            "Event in the past is rejected",
            "POST",
            "event",
            "/events",
            token="leader_token",
            body={
                "club_id": "{{club_id}}",
                "title": "Too late",
                "description": "x",
                "location": "Room 1",
                "start_time": "2020-01-01T10:00:00Z",
                "end_time": "2020-01-01T12:00:00Z",
                "capacity": 10,
            },
            status=400,
        ),
        Req(
            "Publish the draft",
            "POST",
            "event",
            "/events/{{new_event_id}}/publish",
            token="leader_token",
        ),
        Req(
            "Hall availability during the event",
            "GET",
            "resource",
            "/resources/{{hall_id}}/availability?start_time={{new_event_start}}"
            "&end_time={{new_event_end}}",
            token="leader_token",
            description="`busy` lists approved slots, `pending` the requests still waiting.",
        ),
        Req(
            "Request the hall for the event (leader)",
            "POST",
            "event",
            "/events/{{new_event_id}}/bookings",
            token="leader_token",
            body={"resource_id": "{{hall_id}}", "notes": "Stage and podium, please"},
            status=201,
            saves=[Save("hall_booking_id", "body.id", lambda b: b["id"])],
            description="Without times, the slot starts 30 minutes before the event (setup) and "
            "ends 30 minutes after it (clean-up). The request is `pending` until an admin "
            "approves it.",
        ),
        Req(
            "Requesting the same hall again is a 409",
            "POST",
            "event",
            "/events/{{new_event_id}}/bookings",
            token="leader_token",
            body={"resource_id": "{{hall_id}}"},
            status=409,
            reason="already_requested",
        ),
        Req(
            "Request 2 projectors (leader)",
            "POST",
            "event",
            "/events/{{new_event_id}}/bookings",
            token="leader_token",
            body={"resource_id": "{{projector_id}}", "quantity": 2},
            status=201,
            saves=[Save("projector_booking_id", "body.id", lambda b: b["id"])],
        ),
        Req(
            "A slot that doesn't cover the event is a 400",
            "POST",
            "event",
            "/events/{{new_event_id}}/bookings",
            token="leader_token",
            body={
                "resource_id": "{{projector_id}}",
                "start_time": "{{new_event_end}}",
                "end_time": "{{new_event_end}}",
            },
            status=400,
            reason="slot_must_cover_event",
        ),
        Req(
            "Venue schedule for the event's time",
            "GET",
            "resource",
            "/resources/schedule?start_time={{new_event_start}}&end_time={{new_event_end}}"
            "&venues=true",
            token="leader_token",
        ),
        Req(
            "Booking requests waiting for approval (admin)",
            "GET",
            "resource",
            "/bookings?status_filter=pending",
            token="admin_token",
        ),
        Req(
            "Students can't approve bookings (403)",
            "POST",
            "resource",
            "/bookings/{{hall_booking_id}}/approve",
            token="student_token",
            status=403,
        ),
        Req(
            "Approve the hall request (admin)",
            "POST",
            "resource",
            "/bookings/{{hall_booking_id}}/approve",
            token="admin_token",
            body={"note": "Keys at the front desk"},
            description="Checks again that the hall is still free, then notifies the club "
            "(requester, president and vice president).",
        ),
        Req(
            "Approving it again is a 409",
            "POST",
            "resource",
            "/bookings/{{hall_booking_id}}/approve",
            token="admin_token",
            status=409,
            reason="not_pending",
        ),
        Req(
            "Reject the projector request (admin)",
            "POST",
            "resource",
            "/bookings/{{projector_booking_id}}/reject",
            token="admin_token",
            body={"note": "The projectors are reserved for exams that day"},
        ),
        Req(
            "The club's bookings with their status (leader)",
            "GET",
            "event",
            "/clubs/{{club_id}}/bookings",
            token="leader_token",
        ),
    ],
    "4. Registration & Ticketing": [
        Req(
            "Seats left",
            "GET",
            "registration",
            "/events/{{new_event_id}}/seats",
            token="student_token",
        ),
        Req(
            "Register for the event (student)",
            "POST",
            "registration",
            "/registrations",
            token="student_token",
            body={"event_id": "{{new_event_id}}"},
            status=201,
            saves=[Save("registration_id", "body.id", lambda b: b["id"])],
        ),
        Req(
            "Registering twice is a 409",
            "POST",
            "registration",
            "/registrations",
            token="student_token",
            body={"event_id": "{{new_event_id}}"},
            status=409,
        ),
        Req(
            "QR ticket",
            "GET",
            "registration",
            "/registrations/{{registration_id}}/ticket",
            token="student_token",
        ),
        Req(
            "Second registration (the leader's account is a student account too)",
            "POST",
            "registration",
            "/registrations",
            token="leader_token",
            body={"event_id": "{{new_event_id}}"},
            status=201,
        ),
        Req(
            "Event is now full: a third student gets 400",
            "POST",
            "registration",
            "/registrations",
            token="president_token",
            body={"event_id": "{{new_event_id}}"},
            status=400,
        ),
        Req(
            "Lowering capacity below registrations is a 409",
            "PATCH",
            "event",
            "/events/{{new_event_id}}",
            token="leader_token",
            body={"capacity": 1},
            status=409,
        ),
        Req(
            "Attendees (organiser)",
            "GET",
            "registration",
            "/events/{{new_event_id}}/registrations",
            token="leader_token",
        ),
    ],
    "5. Attendance & Certification": [
        Req(
            "Opening check-in a week early is refused",
            "POST",
            "attendance",
            "/events/{{new_event_id}}/check-in/open",
            token="leader_token",
            status=400,
            reason="too_early",
        ),
        Req(
            "Check-in summary (organiser)",
            "GET",
            "attendance",
            "/events/{{new_event_id}}/check-ins/summary",
            token="leader_token",
        ),
        Req(
            "My certificates (student)",
            "GET",
            "attendance",
            "/certificates/me",
            token="student_token",
        ),
    ],
    "6. Feedback & Evaluation": [
        Req(
            "Find the finished demo event",
            "GET",
            "event",
            "/events?upcoming=false&q=bootcamp",
            token="leader_token",
            saves=[Save("past_event_id", "body.items[0].id", lambda b: b["items"][0]["id"])],
        ),
        Req(
            "Survey of the finished event",
            "GET",
            "feedback",
            "/events/{{past_event_id}}/survey",
            token="student_token",
        ),
        Req(
            "Can I give feedback?",
            "GET",
            "feedback",
            "/events/{{past_event_id}}/survey/eligibility",
            token="student_token",
        ),
        Req(
            "Create a survey for the demo event (leader)",
            "POST",
            "feedback",
            "/surveys",
            token="leader_token",
            body={
                "event_id": "{{new_event_id}}",
                "title": "How was the Postman demo?",
                "questions": [{"text": "Was the room comfortable?", "type": "rating"}],
            },
            status=201,
        ),
        Req(
            "Feedback before the event ends is refused",
            "POST",
            "feedback",
            "/events/{{new_event_id}}/survey/responses",
            token="student_token",
            body={"rating": 5},
            status=400,
            reason="event_not_ended",
        ),
        Req(
            "Survey report (organiser)",
            "GET",
            "feedback",
            "/events/{{past_event_id}}/survey/report",
            token="leader_token",
        ),
        Req(
            "System-wide feedback report (admin)",
            "GET",
            "feedback",
            "/reports/feedback",
            token="admin_token",
        ),
        Req(
            "Club feedback over time + trend (organiser)",
            "GET",
            "feedback",
            "/clubs/{{club_id}}/feedback/report",
            token="leader_token",
        ),
        Req(
            "Feedback per club, declining first (admin)",
            "GET",
            "feedback",
            "/reports/feedback/clubs",
            token="admin_token",
        ),
        Req(
            "Certificate & email status of the finished event (organiser)",
            "GET",
            "attendance",
            "/certificates/events/{{past_event_id}}",
            token="leader_token",
        ),
    ],
    "7. Clean-up": [
        Req(
            "Cancel the demo event (releases hall, cancels registrations)",
            "POST",
            "event",
            "/events/{{new_event_id}}/cancel",
            token="leader_token",
            body={"reason": "Postman demo finished"},
        ),
        Req(
            "The ticket is now invalid",
            "GET",
            "registration",
            "/registrations/{{registration_id}}",
            token="student_token",
        ),
    ],
}

PRE_REQUEST = {"Create a draft event (leader)": (NEW_EVENT_TIMES_JS, new_event_times_py)}


# ---------------------------------------------------------------- Postman JSON


def _test_script(req: Req) -> list[str]:
    lines = [f"pm.test('status is {req.status}', () => pm.response.to.have.status({req.status}));"]
    if req.reason:
        lines.append(
            f"pm.test('reason is {req.reason}', () => pm.expect(pm.response.json().reason)"
            f".to.eql('{req.reason}'));"
        )
    if req.saves:
        lines.append("const body = pm.response.json();")
        lines += [f"pm.environment.set('{s.var}', {s.js});" for s in req.saves]
    return lines


def _postman_body(body: dict[str, Any]) -> str:
    """JSON body text; "{{var}}" placeholders for numbers are written without quotes."""
    text = json.dumps(body, indent=2)
    return re.sub(r'"(\{\{(?:club_id|hall_id|new_event_id|event_id)\}\})"', r"\1", text)


def _item(req: Req) -> dict[str, Any]:
    headers = [{"key": "Content-Type", "value": "application/json"}] if req.body else []
    if req.token:
        headers.append({"key": "Authorization", "value": f"Bearer {{{{{req.token}}}}}"})
    url = f"{{{{{SERVICE_VARS[req.service]}}}}}/api/v1{req.path}"
    item: dict[str, Any] = {
        "name": req.name,
        "request": {
            "method": req.method,
            "header": headers,
            "url": {"raw": url},
            "description": req.description,
        },
        "event": [
            {"listen": "test", "script": {"type": "text/javascript", "exec": _test_script(req)}}
        ],
    }
    if req.body is not None:
        item["request"]["body"] = {
            "mode": "raw",
            "raw": _postman_body(req.body),
            "options": {"raw": {"language": "json"}},
        }
    if req.name in PRE_REQUEST:
        item["event"].insert(
            0,
            {
                "listen": "prerequest",
                "script": {"type": "text/javascript", "exec": PRE_REQUEST[req.name][0]},
            },
        )
    return item


def build_collection() -> dict[str, Any]:
    """The Postman v2.1 collection."""
    return {
        "info": {
            "name": "CEMF - Campus Event Management Framework",
            "description": (
                "Runnable tour of all six CEMF services on the seeded demo data. Select the "
                "'CEMF Local' environment and run the folders in order (or use the Collection "
                "Runner). Each request checks its status code and saves tokens/ids for later "
                "requests. Generated by scripts/build_postman.py."
            ),
            "schema": "https://schema.getpostman.com/json/collection/v2.1.0/collection.json",
        },
        "item": [
            {"name": folder, "item": [_item(r) for r in reqs]} for folder, reqs in FOLDERS.items()
        ],
    }


def build_environment() -> dict[str, Any]:
    """The Postman environment with local base URLs and demo logins (no real password)."""
    values = {
        "club_url": "http://127.0.0.1:8001",
        "event_url": "http://127.0.0.1:8002",
        "registration_url": "http://127.0.0.1:8003",
        "attendance_url": "http://127.0.0.1:8004",
        "feedback_url": "http://127.0.0.1:8005",
        "resource_url": "http://127.0.0.1:8006",
        "admin_email": "admin@example.edu",
        "president_email": "president@example.edu",
        "leader_email": "leader@example.edu",
        "student_email": "student@example.edu",
        "demo_password": "SET_TO_YOUR_SEED_DEFAULT_PASSWORD",
    }
    saved = sorted(
        {s.var for reqs in FOLDERS.values() for r in reqs for s in r.saves}
        | {"new_event_start", "new_event_end"}
    )
    return {
        "name": "CEMF Local",
        "values": [
            {"key": k, "value": v, "type": "default", "enabled": True} for k, v in values.items()
        ]
        + [{"key": k, "value": "", "type": "default", "enabled": True} for k in saved],
        "_postman_variable_scope": "environment",
    }


# ---------------------------------------------------------------- --check runner


def _substitute(value: Any, env: dict[str, str]) -> Any:
    """Replace {{var}} placeholders (numbers become numbers, like in Postman bodies)."""
    if isinstance(value, dict):
        return {k: _substitute(v, env) for k, v in value.items()}
    if isinstance(value, str):
        whole = re.fullmatch(r"\{\{([\w$]+)\}\}", value)
        if whole and str(env.get(whole.group(1), "")).isdigit():
            return int(env[whole.group(1)])
        return re.sub(r"\{\{([\w$]+)\}\}", lambda m: str(env.get(m.group(1), m.group(0))), value)
    return value


def check(environment: dict[str, Any]) -> int:
    """Run every request in order against the running services. Returns failures."""
    env = {v["key"]: v["value"] for v in environment["values"]}
    env["demo_password"] = get_settings().seed_default_password
    env["$timestamp"] = str(int(time.time()))
    failures = 0
    with httpx.Client(timeout=10) as client:
        for folder, reqs in FOLDERS.items():
            print(f"\n{folder}")
            for req in reqs:
                if req.name in PRE_REQUEST:
                    PRE_REQUEST[req.name][1](env)
                url = _substitute(f"{{{{{SERVICE_VARS[req.service]}}}}}/api/v1{req.path}", env)
                headers = {"Authorization": f"Bearer {env[req.token]}"} if req.token else {}
                started = time.perf_counter()
                response = client.request(
                    req.method,
                    url,
                    headers=headers,
                    json=_substitute(req.body, env) if req.body else None,
                )
                ms = (time.perf_counter() - started) * 1000
                body = response.json() if response.content else None
                ok = response.status_code == req.status and (
                    req.reason is None or (body or {}).get("reason") == req.reason
                )
                if ok:
                    for save in req.saves:
                        env[save.var] = str(save.py(body))
                failures += not ok
                extra = "" if ok else f"  got {response.status_code}: {str(body)[:120]}"
                print(f"  {'PASS' if ok else 'FAIL'} {req.status} {req.name} ({ms:.0f} ms){extra}")
    total = sum(len(r) for r in FOLDERS.values())
    print(f"\n{total - failures}/{total} requests passed")
    return failures


def main() -> int:
    """Entry point."""
    parser = argparse.ArgumentParser(description="Build the CEMF Postman collection.")
    parser.add_argument(
        "--check", action="store_true", help="run the requests against the services"
    )
    args = parser.parse_args()

    POSTMAN_DIR.mkdir(exist_ok=True)
    collection, environment = build_collection(), build_environment()
    COLLECTION_FILE.write_text(json.dumps(collection, indent=2) + "\n", encoding="utf-8")
    ENVIRONMENT_FILE.write_text(json.dumps(environment, indent=2) + "\n", encoding="utf-8")
    total = sum(len(r) for r in FOLDERS.values())
    print(f"Wrote {COLLECTION_FILE.name} ({total} requests) and {ENVIRONMENT_FILE.name}")
    return check(environment) if args.check else 0


if __name__ == "__main__":
    sys.exit(main())
