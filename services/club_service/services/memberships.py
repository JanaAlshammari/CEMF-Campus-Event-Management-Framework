"""Membership applications, decisions, member list and committee leader roles."""

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, joinedload

from services.club_service.models import ClubRole, GlobalRole, Membership, MembershipStatus, User
from services.club_service.schemas.memberships import MembershipOut
from services.club_service.schemas.users import UserBrief
from services.club_service.services.access import (
    ClubPermission,
    get_club_or_404,
    require_club_permission,
)
from shared.database import utcnow
from shared.errors import BadRequestError, ConflictError, ForbiddenError, NotFoundError


def to_membership_out(membership: Membership) -> MembershipOut:
    """Convert a Membership (with user and club loaded) into its response schema."""
    return MembershipOut(
        id=membership.id,
        club_id=membership.club_id,
        club_name=membership.club.name,
        user=UserBrief.model_validate(membership.user),
        status=membership.status,
        club_role=membership.club_role,
        motivation=membership.motivation,
        created_at=membership.created_at,
        decided_at=membership.decided_at,
    )


def _with_relations():
    """Query options that eager-load the user and club of each membership."""
    return (joinedload(Membership.user), joinedload(Membership.club))


def apply_to_club(db: Session, club_id: int, student: User, motivation: str | None) -> Membership:
    """A student applies to a club. At most one pending application (or membership) per club."""
    if student.role != GlobalRole.STUDENT:
        raise ForbiddenError("Only students can apply to clubs")
    club = get_club_or_404(db, club_id)
    if not club.is_active:
        raise BadRequestError("This club is not accepting applications")

    existing = db.scalar(
        select(Membership).where(
            Membership.club_id == club_id,
            Membership.user_id == student.id,
            Membership.status.in_([MembershipStatus.PENDING, MembershipStatus.ACCEPTED]),
        )
    )
    if existing is not None:
        if existing.status == MembershipStatus.PENDING:
            raise ConflictError("You already have a pending application for this club")
        raise ConflictError("You are already a member of this club")

    membership = Membership(
        user_id=student.id,
        club_id=club_id,
        status=MembershipStatus.PENDING,
        club_role=ClubRole.MEMBER,
        motivation=motivation,
    )
    db.add(membership)
    try:
        db.commit()
    except IntegrityError as exc:  # a simultaneous duplicate request hit the unique index
        db.rollback()
        raise ConflictError("You already have a pending application for this club") from exc
    return _load(db, membership.id)


def list_my_memberships(db: Session, user: User) -> list[Membership]:
    """All applications and memberships of the current user, newest first."""
    return list(
        db.scalars(
            select(Membership)
            .options(*_with_relations())
            .where(Membership.user_id == user.id)
            .order_by(Membership.created_at.desc())
        ).all()
    )


def list_applications(
    db: Session, club_id: int, actor: User, status: MembershipStatus | None
) -> list[Membership]:
    """President/admin lists the club's applications, optionally filtered by status."""
    require_club_permission(db, actor, club_id, ClubPermission.MANAGE_CLUB)
    query = select(Membership).options(*_with_relations()).where(Membership.club_id == club_id)
    if status is not None:
        query = query.where(Membership.status == status)
    return list(db.scalars(query.order_by(Membership.created_at)).all())


def decide_application(
    db: Session, club_id: int, application_id: int, decision: str, actor: User
) -> Membership:
    """President/admin accepts or rejects a pending application."""
    require_club_permission(db, actor, club_id, ClubPermission.MANAGE_CLUB)
    membership = db.scalar(
        select(Membership)
        .where(Membership.id == application_id, Membership.club_id == club_id)
        .with_for_update()  # lock the row so two reviewers can't decide at the same time
    )
    if membership is None:
        raise NotFoundError("Application not found")
    if membership.status != MembershipStatus.PENDING:
        raise ConflictError(f"This application has already been {membership.status.value}")

    membership.status = MembershipStatus(decision)
    membership.decided_at = utcnow()
    membership.decided_by_user_id = actor.id
    db.commit()
    return _load(db, membership.id)


def list_members(db: Session, club_id: int, actor: User) -> list[Membership]:
    """President/admin views accepted members (president first, then leaders, then members)."""
    require_club_permission(db, actor, club_id, ClubPermission.MANAGE_CLUB)
    members = db.scalars(
        select(Membership)
        .options(*_with_relations())
        .where(Membership.club_id == club_id, Membership.status == MembershipStatus.ACCEPTED)
    ).all()
    order = {ClubRole.PRESIDENT: 0, ClubRole.COMMITTEE_LEADER: 1, ClubRole.MEMBER: 2}
    return sorted(members, key=lambda m: (order[m.club_role], m.user.full_name.lower()))


def set_member_role(
    db: Session, club_id: int, user_id: int, club_role: str, actor: User
) -> Membership:
    """President/admin assigns or removes the Committee Leader role for an accepted member."""
    require_club_permission(db, actor, club_id, ClubPermission.MANAGE_CLUB)
    membership = db.scalar(
        select(Membership).where(
            Membership.club_id == club_id,
            Membership.user_id == user_id,
            Membership.status == MembershipStatus.ACCEPTED,
        )
    )
    if membership is None:
        raise NotFoundError("This user is not a member of the club")
    if membership.club_role == ClubRole.PRESIDENT:
        raise BadRequestError(
            "The president's role can't be changed here; an administrator reassigns presidents"
        )
    if membership.club_role != ClubRole(club_role):
        membership.club_role = ClubRole(club_role)
        membership.role_since = utcnow()
    db.commit()
    return _load(db, membership.id)


def _load(db: Session, membership_id: int) -> Membership:
    """Reload a membership with its user and club."""
    membership = db.scalar(
        select(Membership).options(*_with_relations()).where(Membership.id == membership_id)
    )
    assert membership is not None
    return membership
