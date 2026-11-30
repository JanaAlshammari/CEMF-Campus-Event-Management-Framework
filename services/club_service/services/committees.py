"""Club committees: the president sets them up, committee leaders run their own.

* The club's members and admins can see the committee list.
* The president and admins create, rename and delete committees and choose each one's
  leader, who must hold the Committee Leader role.
* The president, admins and the committee's own leader add and remove its members
  (accepted club members only); a member can also leave a committee.

Each committee has its own chat group (see ``services/chat.py``).
"""

from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from services.club_service.models import (
    ChatChannel,
    ClubRole,
    Committee,
    CommitteeMember,
    Membership,
    MembershipStatus,
    User,
)
from services.club_service.schemas.chat import (
    CommitteeCreate,
    CommitteeMemberAdd,
    CommitteeMemberOut,
    CommitteeOut,
    CommitteeUpdate,
    Person,
)
from services.club_service.services.access import (
    ClubAccess,
    ClubPermission,
    require_club_permission,
    resolve_club_access,
)
from services.club_service.services.chat import create_committee_channel, rights_for
from shared.errors import BadRequestError, ConflictError, ForbiddenError, NotFoundError


def _require_member_or_admin(db: Session, user: User, club_id: int) -> ClubAccess:
    access = resolve_club_access(db, user, club_id)
    if access.club_role is None and not access.is_admin:
        raise ForbiddenError("Only the club's members can see its committees")
    return access


def _committee_or_404(db: Session, club_id: int, committee_id: int) -> Committee:
    committee = db.get(Committee, committee_id)
    if committee is None or committee.club_id != club_id:
        raise NotFoundError("Committee not found")
    return committee


def _accepted(db: Session, club_id: int, user_id: int) -> Membership | None:
    return db.scalar(
        select(Membership).where(
            Membership.club_id == club_id,
            Membership.user_id == user_id,
            Membership.status == MembershipStatus.ACCEPTED,
        )
    )


def _check_leader(db: Session, club_id: int, user_id: int) -> None:
    """A committee's leader must be a member of the club with the Committee Leader role."""
    membership = _accepted(db, club_id, user_id)
    if membership is None:
        raise BadRequestError("The leader must be a member of the club", reason="not_a_member")
    if membership.club_role != ClubRole.COMMITTEE_LEADER:
        raise BadRequestError(
            "Give this member the Committee Leader role first",
            reason="not_committee_leader",
        )


def _check_name_free(db: Session, club_id: int, name: str, exclude_id: int | None = None) -> None:
    q = select(Committee.id).where(
        Committee.club_id == club_id, func.lower(Committee.name) == name.lower()
    )
    if exclude_id is not None:
        q = q.where(Committee.id != exclude_id)
    if db.scalar(q) is not None:
        raise ConflictError("The club already has a committee with this name", "committee_exists")


def _can_manage_members(access: ClubAccess, committee: Committee) -> bool:
    return access.can_manage_club or (
        access.club_role == ClubRole.COMMITTEE_LEADER and committee.leader_user_id == access.user_id
    )


def release_leadership(db: Session, club_id: int, user_id: int) -> None:
    """Clear `user_id` as leader of the club's committees (when they lose the role)."""
    db.execute(
        update(Committee)
        .where(Committee.club_id == club_id, Committee.leader_user_id == user_id)
        .values(leader_user_id=None)
    )


def _to_out(db: Session, committee: Committee, access: ClubAccess) -> CommitteeOut:
    listed = set(
        db.scalars(
            select(CommitteeMember.user_id).where(CommitteeMember.committee_id == committee.id)
        )
    )
    channel = db.scalar(select(ChatChannel).where(ChatChannel.committee_id == committee.id))
    readable = (
        channel is not None and rights_for(access, channel, access.user_id in listed).can_read
    )
    leader = committee.leader
    return CommitteeOut(
        id=committee.id,
        club_id=committee.club_id,
        name=committee.name,
        description=committee.description,
        leader=Person(id=leader.id, full_name=leader.full_name) if leader else None,
        member_count=len(listed),
        is_member=access.user_id in listed or committee.leader_user_id == access.user_id,
        can_manage=access.can_manage_club,
        can_manage_members=_can_manage_members(access, committee),
        channel_id=channel.id if readable else None,
    )


def list_committees(db: Session, club_id: int, viewer: User) -> list[CommitteeOut]:
    """The club's committees by name (members and admins)."""
    access = _require_member_or_admin(db, viewer, club_id)
    committees = db.scalars(
        select(Committee).where(Committee.club_id == club_id).order_by(func.lower(Committee.name))
    )
    return [_to_out(db, c, access) for c in committees]


def create_committee(db: Session, club_id: int, actor: User, data: CommitteeCreate) -> CommitteeOut:
    """President/admin adds a committee, with its chat group."""
    access = require_club_permission(db, actor, club_id, ClubPermission.MANAGE_CLUB)
    if not access.club_is_active:
        raise ConflictError("This club is inactive", reason="club_inactive")
    _check_name_free(db, club_id, data.name)
    if data.leader_user_id is not None:
        _check_leader(db, club_id, data.leader_user_id)
    committee = Committee(
        club_id=club_id,
        name=data.name,
        description=data.description,
        leader_user_id=data.leader_user_id,
    )
    db.add(committee)
    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        raise ConflictError(
            "The club already has a committee with this name", "committee_exists"
        ) from None
    create_committee_channel(db, committee)
    db.commit()
    db.refresh(committee)
    return _to_out(db, committee, access)


def update_committee(
    db: Session, club_id: int, committee_id: int, actor: User, data: CommitteeUpdate
) -> CommitteeOut:
    """President/admin renames a committee or changes its leader."""
    access = require_club_permission(db, actor, club_id, ClubPermission.MANAGE_CLUB)
    committee = _committee_or_404(db, club_id, committee_id)
    if data.name is not None and data.name != committee.name:
        _check_name_free(db, club_id, data.name, exclude_id=committee.id)
        committee.name = data.name
    if data.description is not None:
        committee.description = data.description
    if "leader_user_id" in data.model_fields_set:
        if data.leader_user_id is not None:
            _check_leader(db, club_id, data.leader_user_id)
            # the leader is in the committee by leading it, not as a listed member
            row = db.get(CommitteeMember, (committee.id, data.leader_user_id))
            if row is not None:
                db.delete(row)
        committee.leader_user_id = data.leader_user_id
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise ConflictError(
            "The club already has a committee with this name", "committee_exists"
        ) from None
    db.refresh(committee)
    return _to_out(db, committee, access)


def delete_committee(db: Session, club_id: int, committee_id: int, actor: User) -> None:
    """President/admin removes a committee, its member list and its chat group."""
    require_club_permission(db, actor, club_id, ClubPermission.MANAGE_CLUB)
    committee = _committee_or_404(db, club_id, committee_id)
    db.delete(committee)  # the chat channel and its messages go with it (ON DELETE CASCADE)
    db.commit()


# ---------------------------------------------------------------- committee members


def list_committee_members(
    db: Session, club_id: int, committee_id: int, viewer: User
) -> list[CommitteeMemberOut]:
    """The leader first, then members by name (club members and admins)."""
    _require_member_or_admin(db, viewer, club_id)
    committee = _committee_or_404(db, club_id, committee_id)
    ids = [m.user_id for m in committee.members]
    if committee.leader_user_id is not None:
        ids.append(committee.leader_user_id)
    rows = db.execute(
        select(User, Membership.club_role)
        .join(Membership, Membership.user_id == User.id)
        .where(
            Membership.club_id == club_id,
            Membership.status == MembershipStatus.ACCEPTED,
            User.id.in_(ids),
        )
    ).all()
    people = [
        CommitteeMemberOut(
            id=u.id,
            full_name=u.full_name,
            club_role=role,
            is_leader=u.id == committee.leader_user_id,
        )
        for u, role in rows
    ]
    return sorted(people, key=lambda p: (not p.is_leader, p.full_name.lower()))


def _require_member_manager(
    db: Session, club_id: int, committee: Committee, actor: User
) -> ClubAccess:
    access = resolve_club_access(db, actor, club_id)
    if not _can_manage_members(access, committee):
        raise ForbiddenError("Only the president or this committee's leader can do this")
    return access


def list_candidates(
    db: Session, club_id: int, committee_id: int, actor: User
) -> list[CommitteeMemberOut]:
    """Club members who can be added to the committee (for its managers), by name."""
    committee = _committee_or_404(db, club_id, committee_id)
    _require_member_manager(db, club_id, committee, actor)
    taken = {m.user_id for m in committee.members} | {committee.leader_user_id}
    rows = db.execute(
        select(User, Membership.club_role)
        .join(Membership, Membership.user_id == User.id)
        .where(Membership.club_id == club_id, Membership.status == MembershipStatus.ACCEPTED)
        .order_by(func.lower(User.full_name))
    ).all()
    return [
        CommitteeMemberOut(id=u.id, full_name=u.full_name, club_role=role, is_leader=False)
        for u, role in rows
        if u.id not in taken
    ]


def add_committee_member(
    db: Session, club_id: int, committee_id: int, actor: User, data: CommitteeMemberAdd
) -> list[CommitteeMemberOut]:
    """President, admin or the committee's leader adds an accepted club member."""
    committee = _committee_or_404(db, club_id, committee_id)
    _require_member_manager(db, club_id, committee, actor)
    if _accepted(db, club_id, data.user_id) is None:
        raise BadRequestError("Only members of the club can join a committee", "not_a_member")
    if committee.leader_user_id == data.user_id or db.get(
        CommitteeMember, (committee.id, data.user_id)
    ):
        raise ConflictError("Already in this committee", reason="already_in_committee")
    db.add(CommitteeMember(committee_id=committee.id, user_id=data.user_id))
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise ConflictError("Already in this committee", reason="already_in_committee") from None
    db.expire(committee, ["members"])
    return list_committee_members(db, club_id, committee_id, actor)


def remove_committee_member(
    db: Session, club_id: int, committee_id: int, user_id: int, actor: User
) -> None:
    """President, admin or the committee's leader removes a member; members can leave."""
    committee = _committee_or_404(db, club_id, committee_id)
    if user_id != actor.id:
        _require_member_manager(db, club_id, committee, actor)
    row = db.get(CommitteeMember, (committee.id, user_id))
    if row is None:
        raise NotFoundError("This user is not a listed member of the committee")
    db.delete(row)
    db.commit()
