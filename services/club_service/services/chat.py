"""Club chat groups (Messages): channels, who may read and post, messages, unread counts.

Access is checked on every request against the caller's *current* membership and role,
so it changes the moment a role, a committee or a membership changes:

==================  ==============  ==================================  ===========
Channel             Members         Committee                           Leadership
==================  ==============  ==================================  ===========
Member              read + post     read + post if in the committee     no
Committee leader    read + post     read + post if in it or leads it    read + post
President / VP      read + post     read + post (every committee)       read + post
Admin               read, delete    read, delete                        read, delete
Pending / outsider  no              no                                  no
==================  ==============  ==================================  ===========

Admins see a club's channels to moderate them but don't take part in the chat. The
president, the vice president and admins can delete any message; authors edit and
delete their own. In an inactive club the channels stay readable but nobody can post.
"""

from dataclasses import dataclass

from sqlalchemy import func, or_, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from services.club_service.models import (
    ChannelKind,
    ChatChannel,
    ChatMessage,
    ChatReadState,
    Club,
    ClubRole,
    Committee,
    CommitteeMember,
    Membership,
    MembershipStatus,
    User,
)
from services.club_service.schemas.chat import (
    ChannelMember,
    ChannelOut,
    ChannelReadOut,
    MessageAuthor,
    MessageCreate,
    MessageOut,
    MessagePage,
    MessagePreview,
)
from services.club_service.services.access import ClubAccess, resolve_club_access
from services.club_service.services.profiles import logo_url
from shared.auth import CLUB_ROLE_ORDER, ORGANISER_ROLES, PRESIDENT_ROLES
from shared.database import utcnow
from shared.errors import ConflictError, ForbiddenError, NotFoundError

CHANNEL_INFO = {
    ChannelKind.MEMBERS: ("Club members", "Everyone in the club"),
    ChannelKind.LEADERSHIP: ("Leadership", "The president, vice president and committee leaders"),
}
LEADERS = ORGANISER_ROLES
KIND_ORDER = {ChannelKind.MEMBERS: 0, ChannelKind.COMMITTEE: 1, ChannelKind.LEADERSHIP: 2}
PREVIEW_LENGTH = 120


@dataclass(frozen=True)
class ChannelRights:
    """What one user may do in one channel."""

    can_read: bool
    can_post: bool
    can_moderate: bool  # delete anyone's message


def rights_for(access: ClubAccess, channel: ChatChannel, in_committee: bool) -> ChannelRights:
    """Apply the access table above. `in_committee`: the user is in the channel's committee."""
    role = access.club_role  # None unless an accepted member
    if channel.kind == ChannelKind.MEMBERS:
        belongs = role is not None
    elif channel.kind == ChannelKind.LEADERSHIP:
        belongs = role in LEADERS
    else:
        committee = channel.committee
        leads = (
            role == ClubRole.COMMITTEE_LEADER
            and committee is not None
            and committee.leader_user_id == access.user_id
        )
        belongs = role in PRESIDENT_ROLES or leads or (role is not None and in_committee)
    return ChannelRights(
        can_read=belongs or access.is_admin,
        can_post=belongs and access.club_is_active,
        can_moderate=access.is_admin or role in PRESIDENT_ROLES,
    )


def _committee_ids_of(db: Session, user_id: int) -> set[int]:
    """Committees the user is listed in (leaders are not listed)."""
    return set(
        db.scalars(select(CommitteeMember.committee_id).where(CommitteeMember.user_id == user_id))
    )


def channel_rights(db: Session, user: User, channel: ChatChannel) -> ChannelRights:
    """The caller's rights in one channel."""
    access = resolve_club_access(db, user, channel.club_id)
    in_committee = channel.committee_id is not None and (
        db.get(CommitteeMember, (channel.committee_id, user.id)) is not None
    )
    return rights_for(access, channel, in_committee)


def _open_channel(db: Session, user: User, channel_id: int) -> tuple[ChatChannel, ChannelRights]:
    """The channel and the caller's rights; 404 if it doesn't exist, 403 if they can't read."""
    channel = db.get(ChatChannel, channel_id)
    if channel is None:
        raise NotFoundError("Channel not found")
    rights = channel_rights(db, user, channel)
    if not rights.can_read:
        raise ForbiddenError("You are not in this chat group")
    return channel, rights


# ---------------------------------------------------------------- channels


def create_committee_channel(db: Session, committee: Committee) -> ChatChannel:
    """Add the chat group of a new committee (flushed, not committed)."""
    channel = ChatChannel(
        club_id=committee.club_id, kind=ChannelKind.COMMITTEE, committee_id=committee.id
    )
    db.add(channel)
    db.flush()
    return channel


def ensure_club_channels(db: Session, club_id: int) -> None:
    """Create the club's members and leadership channels, and any missing committee
    channel, the first time they are needed (safe if two requests race)."""
    have = set(
        db.scalars(
            select(ChatChannel.kind).where(
                ChatChannel.club_id == club_id, ChatChannel.committee_id.is_(None)
            )
        )
    )
    missing = [ChatChannel(club_id=club_id, kind=k) for k in CHANNEL_INFO if k not in have]
    without_channel = db.scalars(
        select(Committee.id)
        .outerjoin(ChatChannel, ChatChannel.committee_id == Committee.id)
        .where(Committee.club_id == club_id, ChatChannel.id.is_(None))
    ).all()
    missing += [
        ChatChannel(club_id=club_id, kind=ChannelKind.COMMITTEE, committee_id=cid)
        for cid in without_channel
    ]
    if not missing:
        return
    for channel in missing:
        try:
            with db.begin_nested():
                db.add(channel)
        except IntegrityError:
            pass  # another request created it first
    db.commit()


def channel_name(channel: ChatChannel) -> tuple[str, str]:
    """Display name and description of a channel."""
    if channel.kind == ChannelKind.COMMITTEE and channel.committee is not None:
        c = channel.committee
        # "Media" -> "Media committee", but "Media Committee" stays as it is
        name = c.name if c.name.lower().endswith("committee") else f"{c.name} committee"
        return name, c.description or f"The {name}"
    return CHANNEL_INFO[channel.kind]


def _accepted_roles(db: Session, club_id: int) -> dict[int, tuple[User, ClubRole]]:
    """Every accepted member of the club: user id -> (user, club role)."""
    rows = db.execute(
        select(User, Membership.club_role)
        .join(Membership, Membership.user_id == User.id)
        .where(Membership.club_id == club_id, Membership.status == MembershipStatus.ACCEPTED)
    ).all()
    return {u.id: (u, role) for u, role in rows}


def _member_ids(db: Session, channel: ChatChannel, roles: dict) -> list[int]:
    """Students who belong to the channel (admins are not counted)."""
    if channel.kind == ChannelKind.MEMBERS:
        return list(roles)
    if channel.kind == ChannelKind.LEADERSHIP:
        return [uid for uid, (_, role) in roles.items() if role in LEADERS]
    committee = channel.committee
    listed = set(
        db.scalars(
            select(CommitteeMember.user_id).where(
                CommitteeMember.committee_id == channel.committee_id
            )
        )
    )
    leader_id = committee.leader_user_id if committee else None
    return [
        uid
        for uid, (_, role) in roles.items()
        if role in PRESIDENT_ROLES
        or uid in listed
        or (uid == leader_id and role == ClubRole.COMMITTEE_LEADER)
    ]


def _last_read(db: Session, user_id: int, channel_id: int) -> int:
    return (
        db.scalar(
            select(ChatReadState.last_read_message_id).where(
                ChatReadState.user_id == user_id, ChatReadState.channel_id == channel_id
            )
        )
        or 0
    )


def _unread(db: Session, user_id: int, channel_id: int) -> int:
    """Messages from others newer than the user's read position."""
    return db.scalar(
        select(func.count(ChatMessage.id)).where(
            ChatMessage.channel_id == channel_id,
            ChatMessage.id > _last_read(db, user_id, channel_id),
            or_(ChatMessage.author_id.is_(None), ChatMessage.author_id != user_id),
        )
    )


def _readable(
    db: Session, user: User, club_id: int | None
) -> list[tuple[ChatChannel, ChannelRights]]:
    """Channels the user can read: in their clubs, or in one club (`club_id`)."""
    if club_id is not None:
        access = resolve_club_access(db, user, club_id)  # 404 for an unknown club
        if access.club_role is None and not access.is_admin:
            raise ForbiddenError("Only the club's members can open its chat groups")
        club_ids = [club_id]
    else:
        club_ids = list(
            db.scalars(
                select(Membership.club_id).where(
                    Membership.user_id == user.id,
                    Membership.status == MembershipStatus.ACCEPTED,
                )
            )
        )
    mine = _committee_ids_of(db, user.id)
    out = []
    for cid in club_ids:
        ensure_club_channels(db, cid)
        access = resolve_club_access(db, user, cid)
        for channel in db.scalars(select(ChatChannel).where(ChatChannel.club_id == cid)):
            rights = rights_for(access, channel, channel.committee_id in mine)
            if rights.can_read:
                out.append((channel, rights))
    return out


def _sort_key(item: tuple[ChatChannel, ChannelRights]):
    channel = item[0]
    return (
        channel.club.name.lower(),
        KIND_ORDER[channel.kind],
        channel_name(channel)[0].lower(),
    )


def list_channels(db: Session, user: User, club_id: int | None = None) -> list[ChannelOut]:
    """The caller's chat groups, by club: members, then committees, then leadership."""
    items = sorted(_readable(db, user, club_id), key=_sort_key)
    roles_by_club: dict[int, dict] = {}
    out = []
    for channel, rights in items:
        roles = roles_by_club.setdefault(channel.club_id, _accepted_roles(db, channel.club_id))
        last = db.scalar(
            select(ChatMessage)
            .where(ChatMessage.channel_id == channel.id)
            .order_by(ChatMessage.id.desc())
            .limit(1)
        )
        name, description = channel_name(channel)
        club: Club = channel.club
        out.append(
            ChannelOut(
                id=channel.id,
                club_id=club.id,
                club_name=club.name,
                club_logo_url=logo_url(club),
                club_is_active=club.is_active,
                kind=channel.kind,
                committee_id=channel.committee_id,
                name=name,
                description=description,
                member_count=len(_member_ids(db, channel, roles)),
                unread_count=_unread(db, user.id, channel.id),
                last_message=(
                    MessagePreview(
                        author_name=last.author.full_name if last.author else None,
                        body=last.body[:PREVIEW_LENGTH],
                        created_at=last.created_at,
                    )
                    if last
                    else None
                ),
                can_post=rights.can_post,
            )
        )
    return out


def get_channel(db: Session, user: User, channel_id: int) -> ChannelOut:
    """One channel the caller can read."""
    channel, _ = _open_channel(db, user, channel_id)
    for item in list_channels(db, user, channel.club_id):
        if item.id == channel_id:
            return item
    raise ForbiddenError("You are not in this chat group")  # pragma: no cover


def list_channel_members(db: Session, user: User, channel_id: int) -> list[ChannelMember]:
    """Who is in the channel: president first, then committee leaders, then members."""
    channel, _ = _open_channel(db, user, channel_id)
    roles = _accepted_roles(db, channel.club_id)
    leader_id = channel.committee.leader_user_id if channel.committee else None
    order = CLUB_ROLE_ORDER
    people = [
        ChannelMember(
            id=uid,
            full_name=roles[uid][0].full_name,
            club_role=roles[uid][1],
            is_committee_leader=uid == leader_id,
        )
        for uid in _member_ids(db, channel, roles)
    ]
    return sorted(
        people,
        key=lambda p: (not p.is_committee_leader, order[p.club_role], p.full_name.lower()),
    )


def total_unread(db: Session, user: User) -> int:
    """Unread messages in all of the caller's channels (for the header badge)."""
    return sum(_unread(db, user.id, channel.id) for channel, _ in _readable(db, user, None))


# ---------------------------------------------------------------- messages


def _to_out(message: ChatMessage, viewer: User, rights: ChannelRights, roles: dict) -> MessageOut:
    author = message.author
    mine = message.author_id == viewer.id
    return MessageOut(
        id=message.id,
        channel_id=message.channel_id,
        author=(
            MessageAuthor(
                id=author.id,
                full_name=author.full_name,
                club_role=roles[author.id][1] if author.id in roles else None,
            )
            if author
            else None
        ),
        body=message.body,
        created_at=message.created_at,
        edited_at=message.edited_at,
        is_mine=mine,
        can_edit=mine and rights.can_post,
        can_delete=(mine and rights.can_post) or rights.can_moderate,
    )


def list_messages(
    db: Session,
    user: User,
    channel_id: int,
    *,
    before_id: int | None = None,
    after_id: int | None = None,
    limit: int = 50,
) -> MessagePage:
    """Messages oldest first.

    Without `after_id`: the newest `limit` messages (before `before_id`, if given), and
    `has_more` says older ones exist. With `after_id` (polling for new messages): the
    next `limit` messages after it, and `has_more` says even newer ones exist.
    """
    channel, rights = _open_channel(db, user, channel_id)
    q = select(ChatMessage).where(ChatMessage.channel_id == channel.id)
    if after_id is not None:
        rows = list(
            db.scalars(q.where(ChatMessage.id > after_id).order_by(ChatMessage.id).limit(limit + 1))
        )
        has_more = len(rows) > limit
        rows = rows[:limit]
    else:
        if before_id is not None:
            q = q.where(ChatMessage.id < before_id)
        rows = list(db.scalars(q.order_by(ChatMessage.id.desc()).limit(limit + 1)))
        has_more = len(rows) > limit
        rows = list(reversed(rows[:limit]))
    roles = _accepted_roles(db, channel.club_id)
    return MessagePage(items=[_to_out(m, user, rights, roles) for m in rows], has_more=has_more)


def _require_post(db: Session, user: User, channel: ChatChannel, rights: ChannelRights) -> None:
    if rights.can_post:
        return
    access = resolve_club_access(db, user, channel.club_id)
    if access.is_admin:
        raise ForbiddenError("Administrators can read and moderate club chats but not post")
    raise ConflictError("This club is inactive", reason="club_inactive")


def post_message(db: Session, user: User, channel_id: int, data: MessageCreate) -> MessageOut:
    """Post to a channel the caller belongs to; their own message counts as read."""
    channel, rights = _open_channel(db, user, channel_id)
    _require_post(db, user, channel, rights)
    message = ChatMessage(channel_id=channel.id, author_id=user.id, body=data.body)
    db.add(message)
    db.flush()
    _advance_read(db, user.id, channel.id, message.id)
    db.commit()
    db.refresh(message)
    return _to_out(message, user, rights, _accepted_roles(db, channel.club_id))


def _message_or_404(db: Session, message_id: int) -> ChatMessage:
    message = db.get(ChatMessage, message_id)
    if message is None:
        raise NotFoundError("Message not found")
    return message


def edit_message(db: Session, user: User, message_id: int, data: MessageCreate) -> MessageOut:
    """Authors edit their own messages while they can still post in the channel."""
    message = _message_or_404(db, message_id)
    channel, rights = _open_channel(db, user, message.channel_id)
    if message.author_id != user.id:
        raise ForbiddenError("You can only edit your own messages")
    _require_post(db, user, channel, rights)
    message.body = data.body
    message.edited_at = utcnow()
    db.commit()
    db.refresh(message)
    return _to_out(message, user, rights, _accepted_roles(db, channel.club_id))


def delete_message(db: Session, user: User, message_id: int) -> None:
    """The author (while still in the channel), the president, the vice president or an
    admin deletes it."""
    message = _message_or_404(db, message_id)
    _, rights = _open_channel(db, user, message.channel_id)
    mine = message.author_id == user.id
    if not ((mine and rights.can_post) or rights.can_moderate):
        raise ForbiddenError(
            "Only the author, the president, the vice president or an administrator can delete it"
        )
    db.delete(message)
    db.commit()


# ---------------------------------------------------------------- read state


def _advance_read(db: Session, user_id: int, channel_id: int, message_id: int) -> None:
    """Move the read position forward (never back), safely under concurrent requests."""
    stmt = insert(ChatReadState).values(
        user_id=user_id, channel_id=channel_id, last_read_message_id=message_id, updated_at=utcnow()
    )
    db.execute(
        stmt.on_conflict_do_update(
            index_elements=[ChatReadState.user_id, ChatReadState.channel_id],
            set_={
                "last_read_message_id": func.greatest(
                    ChatReadState.last_read_message_id, stmt.excluded.last_read_message_id
                ),
                "updated_at": stmt.excluded.updated_at,
            },
        )
    )


def mark_read(
    db: Session, user: User, channel_id: int, message_id: int | None = None
) -> ChannelReadOut:
    """Mark the channel read up to `message_id`, or up to its newest message."""
    channel, _ = _open_channel(db, user, channel_id)
    newest = (
        db.scalar(select(func.max(ChatMessage.id)).where(ChatMessage.channel_id == channel.id)) or 0
    )
    target = min(message_id, newest) if message_id is not None else newest
    if target:
        _advance_read(db, user.id, channel.id, target)
        db.commit()
    return ChannelReadOut(
        channel_id=channel.id,
        last_read_message_id=_last_read(db, user.id, channel.id),
        unread_count=_unread(db, user.id, channel.id),
    )
