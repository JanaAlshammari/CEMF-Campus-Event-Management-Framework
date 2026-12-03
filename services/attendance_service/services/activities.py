"""Internal club and committee activities that count as volunteer hours.

Not every contribution is a public event: committee meetings, internal workshops and
tasks for the club (designing a poster, running logistics ...) count too. The club's
president / vice president (any activity) or a committee leader (activities of the
committees they lead) records an activity with its date and the hours credited to each
participating member. Those hours are added to the members' volunteer hours, in the
volunteer reports and exports, and in end-of-term certificates.
"""

from datetime import timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from services.attendance_service.models import ActivityCredit, ClubActivity
from services.attendance_service.schemas.attendance import (
    ActivityCreate,
    ActivityOut,
    ActivityParticipant,
)
from services.attendance_service.services.certificate_design import local_time
from services.attendance_service.services.gateways import ClubGateway
from shared.auth import CurrentUser
from shared.database import utcnow
from shared.errors import BadRequestError, ForbiddenError, NotFoundError


def _rights(club_gw: ClubGateway, user: CurrentUser, club_id: int) -> tuple[bool, dict[int, str]]:
    """(manages the whole club, {committee id: name} the user may record activities for)."""
    access = club_gw.get_access(club_id, user.token)
    manages = access.can_manage_club or user.is_admin
    committees = {}
    if manages or access.club_role == "committee_leader":
        for committee in club_gw.list_committees(club_id, user.token):
            if manages or committee.get("can_manage_members"):
                committees[committee["id"]] = committee["name"]
    if not manages and not committees:
        raise ForbiddenError(
            "Only the club's president, vice president or committee leaders can record "
            "club activities"
        )
    return manages, committees


def _out(activity: ClubActivity, names: dict, user: CurrentUser, manages: bool) -> ActivityOut:
    def name(uid: int) -> str | None:
        person = names.get(uid)
        return person.full_name if person else None

    hours = activity.credits[0].hours if activity.credits else 0
    return ActivityOut(
        id=activity.id,
        club_id=activity.club_id,
        committee_id=activity.committee_id,
        committee_name=activity.committee_name,
        title=activity.title,
        kind=activity.kind,
        activity_date=activity.activity_date,
        notes=activity.notes,
        hours=hours,
        participants=sorted(
            (
                ActivityParticipant(user_id=c.user_id, full_name=name(c.user_id), hours=c.hours)
                for c in activity.credits
            ),
            key=lambda p: (p.full_name or "").casefold(),
        ),
        total_hours=sum(c.hours for c in activity.credits),
        created_by_user_id=activity.created_by_user_id,
        created_by_name=name(activity.created_by_user_id),
        created_at=activity.created_at,
        can_delete=manages or activity.created_by_user_id == user.id,
    )


def _names(club_gw: ClubGateway, activities: list[ClubActivity]) -> dict:
    ids = {a.created_by_user_id for a in activities}
    ids |= {c.user_id for a in activities for c in a.credits}
    return club_gw.lookup_users(sorted(ids))


def list_activities(
    db: Session, club_gw: ClubGateway, user: CurrentUser, club_id: int
) -> list[ActivityOut]:
    """The club's activities, newest first (officers and committee leaders)."""
    manages, _ = _rights(club_gw, user, club_id)
    rows = list(
        db.scalars(
            select(ClubActivity)
            .where(ClubActivity.club_id == club_id)
            .order_by(ClubActivity.activity_date.desc(), ClubActivity.id.desc())
        ).all()
    )
    names = _names(club_gw, rows)
    return [_out(a, names, user, manages) for a in rows]


def create_activity(
    db: Session, club_gw: ClubGateway, user: CurrentUser, club_id: int, data: ActivityCreate
) -> ActivityOut:
    """Record an activity and credit each participant (accepted club members only)."""
    manages, committees = _rights(club_gw, user, club_id)
    if data.committee_id is not None and data.committee_id not in committees:
        raise ForbiddenError(
            "You can only record activities for committees you lead", reason="not_your_committee"
        )
    if data.committee_id is None and not manages:
        raise BadRequestError("Choose one of your committees", reason="committee_required")
    today = local_time(utcnow()).date()
    if data.activity_date > today:
        raise BadRequestError(
            "Hours can only be credited for activities that have taken place",
            reason="activity_in_future",
        )
    if data.activity_date < today - timedelta(days=366):
        raise BadRequestError("That date is more than a year ago", reason="activity_too_old")

    participant_ids = sorted(set(data.participant_ids))
    people = club_gw.lookup_users(participant_ids)
    for uid in participant_ids:
        person = people.get(uid)
        if person is None or not person.is_active:
            raise BadRequestError(f"User {uid} doesn't exist", reason="not_club_member")
        if club_gw.get_member_access(club_id, uid).membership_status != "accepted":
            raise BadRequestError(
                f"{person.full_name} isn't a member of this club", reason="not_club_member"
            )

    activity = ClubActivity(
        club_id=club_id,
        committee_id=data.committee_id,
        committee_name=committees.get(data.committee_id, "") if data.committee_id else "",
        title=data.title,
        kind=data.kind,
        activity_date=data.activity_date,
        notes=data.notes,
        created_by_user_id=user.id,
        credits=[
            ActivityCredit(club_id=club_id, user_id=uid, hours=data.hours)
            for uid in participant_ids
        ],
    )
    db.add(activity)
    db.commit()
    db.refresh(activity)
    return _out(activity, _names(club_gw, [activity]), user, manages)


def delete_activity(
    db: Session, club_gw: ClubGateway, user: CurrentUser, club_id: int, activity_id: int
) -> None:
    """Remove an activity recorded by mistake (its credited hours go with it)."""
    manages, _ = _rights(club_gw, user, club_id)
    activity = db.get(ClubActivity, activity_id)
    if activity is None or activity.club_id != club_id:
        raise NotFoundError("Activity not found")
    if not manages and activity.created_by_user_id != user.id:
        raise ForbiddenError("Only the president, vice president or its author can delete it")
    db.delete(activity)
    db.commit()
