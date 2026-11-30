"""Club committees and club chat groups (Messages)."""

from fastapi import APIRouter, Depends, Query, Response, status
from sqlalchemy.orm import Session

from services.club_service.database import get_db
from services.club_service.deps import get_active_user
from services.club_service.models import User
from services.club_service.schemas.chat import (
    ChannelMember,
    ChannelOut,
    ChannelReadOut,
    ChatUnreadCount,
    CommitteeCreate,
    CommitteeMemberAdd,
    CommitteeMemberOut,
    CommitteeOut,
    CommitteeUpdate,
    MarkChannelRead,
    MessageCreate,
    MessageOut,
    MessagePage,
)
from services.club_service.services import chat as chat_service
from services.club_service.services import committees as committee_service

router = APIRouter()

# ---------------------------------------------------------------- committees


@router.get("/clubs/{club_id}/committees", response_model=list[CommitteeOut], tags=["committees"])
def list_committees(
    club_id: int, viewer: User = Depends(get_active_user), db: Session = Depends(get_db)
) -> list[CommitteeOut]:
    """**Club members and admins:** the club's committees, with their leaders."""
    return committee_service.list_committees(db, club_id, viewer)


@router.post(
    "/clubs/{club_id}/committees",
    response_model=CommitteeOut,
    status_code=status.HTTP_201_CREATED,
    tags=["committees"],
)
def create_committee(
    club_id: int,
    data: CommitteeCreate,
    actor: User = Depends(get_active_user),
    db: Session = Depends(get_db),
) -> CommitteeOut:
    """**President/Admin:** add a committee (and its chat group). The leader must have the
    Committee Leader role (`400 not_committee_leader`); names are unique per club (409)."""
    return committee_service.create_committee(db, club_id, actor, data)


@router.patch(
    "/clubs/{club_id}/committees/{committee_id}", response_model=CommitteeOut, tags=["committees"]
)
def update_committee(
    club_id: int,
    committee_id: int,
    data: CommitteeUpdate,
    actor: User = Depends(get_active_user),
    db: Session = Depends(get_db),
) -> CommitteeOut:
    """**President/Admin:** rename a committee or change its leader (`null` removes it)."""
    return committee_service.update_committee(db, club_id, committee_id, actor, data)


@router.delete(
    "/clubs/{club_id}/committees/{committee_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    tags=["committees"],
)
def delete_committee(
    club_id: int,
    committee_id: int,
    actor: User = Depends(get_active_user),
    db: Session = Depends(get_db),
) -> Response:
    """**President/Admin:** delete a committee together with its chat group and messages."""
    committee_service.delete_committee(db, club_id, committee_id, actor)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get(
    "/clubs/{club_id}/committees/{committee_id}/members",
    response_model=list[CommitteeMemberOut],
    tags=["committees"],
)
def list_committee_members(
    club_id: int,
    committee_id: int,
    viewer: User = Depends(get_active_user),
    db: Session = Depends(get_db),
) -> list[CommitteeMemberOut]:
    """**Club members and admins:** the committee's leader and members."""
    return committee_service.list_committee_members(db, club_id, committee_id, viewer)


@router.get(
    "/clubs/{club_id}/committees/{committee_id}/candidates",
    response_model=list[CommitteeMemberOut],
    tags=["committees"],
)
def committee_candidates(
    club_id: int,
    committee_id: int,
    actor: User = Depends(get_active_user),
    db: Session = Depends(get_db),
) -> list[CommitteeMemberOut]:
    """**President, Admin or the committee's leader:** club members not yet in the
    committee, to choose whom to add."""
    return committee_service.list_candidates(db, club_id, committee_id, actor)


@router.post(
    "/clubs/{club_id}/committees/{committee_id}/members",
    response_model=list[CommitteeMemberOut],
    status_code=status.HTTP_201_CREATED,
    tags=["committees"],
)
def add_committee_member(
    club_id: int,
    committee_id: int,
    data: CommitteeMemberAdd,
    actor: User = Depends(get_active_user),
    db: Session = Depends(get_db),
) -> list[CommitteeMemberOut]:
    """**President, Admin or the committee's leader:** add a club member to the committee
    (`400 not_a_member`, `409 already_in_committee`). Returns the updated list."""
    return committee_service.add_committee_member(db, club_id, committee_id, actor, data)


@router.delete(
    "/clubs/{club_id}/committees/{committee_id}/members/{user_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    tags=["committees"],
)
def remove_committee_member(
    club_id: int,
    committee_id: int,
    user_id: int,
    actor: User = Depends(get_active_user),
    db: Session = Depends(get_db),
) -> Response:
    """**President, Admin or the committee's leader:** remove a member. Members can remove
    themselves (leave the committee)."""
    committee_service.remove_committee_member(db, club_id, committee_id, user_id, actor)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# ---------------------------------------------------------------- chat


@router.get("/chat/channels", response_model=list[ChannelOut], tags=["chat"])
def list_channels(
    club_id: int | None = Query(default=None, description="Only this club's chat groups"),
    user: User = Depends(get_active_user),
    db: Session = Depends(get_db),
) -> list[ChannelOut]:
    """Your chat groups, by club: **Club members**, each **committee** you're in, and
    **Leadership** (president and committee leaders). You only get groups you belong to;
    admins pass `club_id` to see (and moderate) a club's groups."""
    return chat_service.list_channels(db, user, club_id)


@router.get("/chat/unread-count", response_model=ChatUnreadCount, tags=["chat"])
def unread_count(
    user: User = Depends(get_active_user), db: Session = Depends(get_db)
) -> ChatUnreadCount:
    """Unread messages in all your chat groups (for the header badge)."""
    return ChatUnreadCount(unread_count=chat_service.total_unread(db, user))


@router.get("/chat/channels/{channel_id}", response_model=ChannelOut, tags=["chat"])
def get_channel(
    channel_id: int, user: User = Depends(get_active_user), db: Session = Depends(get_db)
) -> ChannelOut:
    """One chat group (403 if you're not in it)."""
    return chat_service.get_channel(db, user, channel_id)


@router.get(
    "/chat/channels/{channel_id}/members", response_model=list[ChannelMember], tags=["chat"]
)
def channel_members(
    channel_id: int, user: User = Depends(get_active_user), db: Session = Depends(get_db)
) -> list[ChannelMember]:
    """Who is in the chat group."""
    return chat_service.list_channel_members(db, user, channel_id)


@router.get("/chat/channels/{channel_id}/messages", response_model=MessagePage, tags=["chat"])
def list_messages(
    channel_id: int,
    before_id: int | None = Query(default=None, ge=1, description="Older messages than this"),
    after_id: int | None = Query(default=None, ge=0, description="Newer messages (polling)"),
    limit: int = Query(default=50, ge=1, le=100),
    user: User = Depends(get_active_user),
    db: Session = Depends(get_db),
) -> MessagePage:
    """Messages, oldest first: the newest page, older ones with `before_id`, or new ones
    since `after_id`."""
    return chat_service.list_messages(
        db, user, channel_id, before_id=before_id, after_id=after_id, limit=limit
    )


@router.post(
    "/chat/channels/{channel_id}/messages",
    response_model=MessageOut,
    status_code=status.HTTP_201_CREATED,
    tags=["chat"],
)
def post_message(
    channel_id: int,
    data: MessageCreate,
    user: User = Depends(get_active_user),
    db: Session = Depends(get_db),
) -> MessageOut:
    """Post a message to a group you belong to (`409 club_inactive` if the club is inactive;
    admins can't post)."""
    return chat_service.post_message(db, user, channel_id, data)


@router.post("/chat/channels/{channel_id}/read", response_model=ChannelReadOut, tags=["chat"])
def mark_read(
    channel_id: int,
    data: MarkChannelRead | None = None,
    user: User = Depends(get_active_user),
    db: Session = Depends(get_db),
) -> ChannelReadOut:
    """Mark the group read up to `message_id` (default: its newest message)."""
    return chat_service.mark_read(db, user, channel_id, data.message_id if data else None)


@router.patch("/chat/messages/{message_id}", response_model=MessageOut, tags=["chat"])
def edit_message(
    message_id: int,
    data: MessageCreate,
    user: User = Depends(get_active_user),
    db: Session = Depends(get_db),
) -> MessageOut:
    """Edit your own message."""
    return chat_service.edit_message(db, user, message_id, data)


@router.delete("/chat/messages/{message_id}", status_code=status.HTTP_204_NO_CONTENT, tags=["chat"])
def delete_message(
    message_id: int, user: User = Depends(get_active_user), db: Session = Depends(get_db)
) -> Response:
    """Delete your own message; the president and admins can delete any message."""
    chat_service.delete_message(db, user, message_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
