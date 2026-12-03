"""Student profiles, club rosters and club posts.

Visibility rules:
- Any logged-in user can open an active user's profile (name, major, college, bio,
  links, photo, clubs). Email and the favorites list appear only on your own
  profile; the university ID and National ID on your own and to admins.
- Club posts are public to logged-in users: anyone can read a club's feed and a
  user's posts on their profile (posts in inactive clubs are hidden), but only the
  club's accepted members can create posts in it.
"""

from fastapi import UploadFile
from sqlalchemy import func, select, tuple_
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from services.club_service.models import (
    Club,
    ClubFavorite,
    ClubPost,
    GlobalRole,
    Membership,
    MembershipStatus,
    User,
)
from services.club_service.schemas.profiles import (
    PostAuthor,
    PostCreate,
    PostOut,
    PostUpdate,
    ProfileClub,
    ProfileFavorite,
    ProfileOut,
    ProfileUpdate,
    RosterMember,
)
from services.club_service.services.access import resolve_club_access
from services.club_service.services.auth import ensure_national_id_free
from services.club_service.services.clubs import ensure_college_exists, get_visible_club
from shared.config import API_PREFIX
from shared.auth import CLUB_ROLE_ORDER, ORGANISER_ROLES
from shared.database import utcnow
from shared.errors import ConflictError, ForbiddenError, NotFoundError
from shared.storage import delete_file, save_upload

AVATAR_TYPES: list[str] = ["image/png", "image/jpeg"]
AVATAR_MAX_MB: int = 2
ROLE_ORDER = CLUB_ROLE_ORDER


def avatar_url(user: User) -> str | None:
    """Relative URL of the user's photo (the version stamp makes browsers reload a new one)."""
    if not user.avatar_path:
        return None
    return f"{API_PREFIX}/profiles/{user.id}/avatar?v={int(user.updated_at.timestamp())}"


def logo_url(club: Club) -> str | None:
    """Relative URL of a club logo."""
    return f"{API_PREFIX}/clubs/{club.id}/logo" if club.logo_path else None


def _is_admin(user: User) -> bool:
    return user.role == GlobalRole.ADMIN


# ---------------------------------------------------------------- profiles


def get_visible_user(db: Session, user_id: int, viewer: User) -> User:
    """Return the user; deactivated accounts are visible to admins only (404 otherwise)."""
    user = db.get(User, user_id)
    if user is None or (not user.is_active and not _is_admin(viewer)):
        raise NotFoundError("Profile not found")
    return user


def get_profile(db: Session, user_id: int, viewer: User) -> ProfileOut:
    """Build a profile as `viewer` may see it."""
    user = get_visible_user(db, user_id, viewer)
    is_me = user.id == viewer.id
    show_inactive_clubs = _is_admin(viewer)

    query = (
        select(Membership, Club)
        .join(Club, Club.id == Membership.club_id)
        .where(Membership.user_id == user.id, Membership.status == MembershipStatus.ACCEPTED)
    )
    if not show_inactive_clubs:
        query = query.where(Club.is_active.is_(True))
    rows = db.execute(query).all()
    clubs = sorted(
        (
            ProfileClub(
                club_id=club.id,
                club_name=club.name,
                club_role=m.club_role,
                logo_url=logo_url(club),
                since=m.decided_at,
            )
            for m, club in rows
        ),
        key=lambda c: (ROLE_ORDER[c.club_role], c.club_name.lower()),
    )

    favorites = None
    if is_me:
        fav_clubs = db.scalars(
            select(Club)
            .join(ClubFavorite, ClubFavorite.club_id == Club.id)
            .where(ClubFavorite.user_id == user.id, Club.is_active.is_(True))
            .order_by(Club.name)
        ).all()
        favorites = [
            ProfileFavorite(
                club_id=c.id,
                club_name=c.name,
                logo_url=logo_url(c),
                college_short_name=c.college_ref.short_name if c.college_ref else "",
            )
            for c in fav_clubs
        ]

    college = user.college_ref
    private = is_me or _is_admin(viewer)
    return ProfileOut(
        id=user.id,
        full_name=user.full_name,
        role=user.role,
        major=user.major,
        college_id=user.college_id,
        college=college.name if college else "",
        college_short_name=college.short_name if college else "",
        college_name_ar=college.name_ar if college else "",
        department=user.department,
        bio=user.bio,
        linkedin_url=user.linkedin_url,
        x_url=user.x_url,
        avatar_url=avatar_url(user),
        member_since=user.created_at,
        clubs=clubs,
        is_me=is_me,
        email=user.email if is_me else None,
        favorites=favorites,
        university_id=user.university_id if private else None,
        national_id=user.national_id if private else None,
    )


def update_profile(db: Session, user: User, data: ProfileUpdate) -> User:
    """The user edits their own profile."""
    for field in ("full_name", "major", "department", "bio", "linkedin_url", "x_url"):
        value = getattr(data, field)
        if value is not None:
            setattr(user, field, value)
    if "college_id" in data.model_fields_set:
        if data.college_id is not None:
            ensure_college_exists(db, data.college_id)
        user.college_id = data.college_id
    if "national_id" in data.model_fields_set and data.national_id != user.national_id:
        ensure_national_id_free(db, data.national_id, exclude_user_id=user.id)
        user.national_id = data.national_id
    user.updated_at = utcnow()
    try:
        db.commit()
    except IntegrityError as exc:  # the same National ID saved at the same moment
        db.rollback()
        raise ConflictError(
            "Another account already has this National ID", reason="national_id_taken"
        ) from exc
    db.refresh(user)
    return user


def set_avatar(db: Session, user: User, upload: UploadFile) -> User:
    """Store a new profile photo (PNG/JPEG, max 2 MB), replacing the old file."""
    new_path = save_upload(
        upload, subdir="avatars", allowed_types=AVATAR_TYPES, max_mb=AVATAR_MAX_MB
    )
    old_path, user.avatar_path = user.avatar_path, new_path
    user.updated_at = utcnow()
    db.commit()
    delete_file(old_path)
    db.refresh(user)
    return user


def remove_avatar(db: Session, user: User) -> User:
    """Remove the profile photo."""
    old_path, user.avatar_path = user.avatar_path, None
    user.updated_at = utcnow()
    db.commit()
    delete_file(old_path)
    db.refresh(user)
    return user


# ---------------------------------------------------------------- roster


def club_roster(db: Session, club_id: int, viewer: User) -> list[RosterMember]:
    """Accepted members of a club (president, then committee leaders, then members)."""
    get_visible_club(db, club_id, viewer)
    rows = db.execute(
        select(Membership, User)
        .join(User, User.id == Membership.user_id)
        .where(
            Membership.club_id == club_id,
            Membership.status == MembershipStatus.ACCEPTED,
            User.is_active.is_(True),
        )
    ).all()
    members = [
        RosterMember(
            user_id=user.id,
            full_name=user.full_name,
            avatar_url=avatar_url(user),
            major=user.major,
            club_role=m.club_role,
            since=m.decided_at,
        )
        for m, user in rows
    ]
    return sorted(members, key=lambda r: (ROLE_ORDER[r.club_role], r.full_name.lower()))


# ---------------------------------------------------------------- posts


def to_post_out(db: Session, posts: list[ClubPost], viewer: User) -> list[PostOut]:
    """Post responses with each author's current club role and the viewer's rights."""
    if not posts:
        return []
    pairs = {(p.club_id, p.author_id) for p in posts}
    roles = {
        (club_id, user_id): role
        for club_id, user_id, role in db.execute(
            select(Membership.club_id, Membership.user_id, Membership.club_role).where(
                tuple_(Membership.club_id, Membership.user_id).in_(pairs),
                Membership.status == MembershipStatus.ACCEPTED,
            )
        ).all()
    }
    viewer_roles = {
        club_id: role
        for club_id, role in db.execute(
            select(Membership.club_id, Membership.club_role).where(
                Membership.user_id == viewer.id,
                Membership.club_id.in_({p.club_id for p in posts}),
                Membership.status == MembershipStatus.ACCEPTED,
            )
        ).all()
    }
    out = []
    for p in posts:
        author_role = roles.get((p.club_id, p.author_id))
        is_author = p.author_id == viewer.id
        leads = viewer_roles.get(p.club_id) in ORGANISER_ROLES
        out.append(
            PostOut(
                id=p.id,
                club_id=p.club_id,
                club_name=p.club.name,
                author=PostAuthor(
                    id=p.author.id,
                    full_name=p.author.full_name,
                    avatar_url=avatar_url(p.author),
                    club_role=author_role,
                ),
                body=p.body,
                created_at=p.created_at,
                edited_at=p.edited_at,
                can_edit=is_author and author_role is not None,
                can_delete=is_author or leads or _is_admin(viewer),
            )
        )
    return out


def _require_member(db: Session, club_id: int, viewer: User) -> Club:
    """The club, if the viewer is an accepted member (403 members_only otherwise)."""
    club = get_visible_club(db, club_id, viewer)
    if resolve_club_access(db, viewer, club_id).club_role is None:
        raise ForbiddenError("Only club members can post in this club", reason="members_only")
    return club


def list_club_posts(
    db: Session, club_id: int, viewer: User, limit: int, offset: int
) -> tuple[list[PostOut], int]:
    """The club's feed, newest first. Public to every logged-in user."""
    get_visible_club(db, club_id, viewer)
    query = select(ClubPost).where(ClubPost.club_id == club_id)
    total = db.scalar(select(func.count()).select_from(query.subquery())) or 0
    posts = db.scalars(
        query.order_by(ClubPost.created_at.desc(), ClubPost.id.desc()).limit(limit).offset(offset)
    ).all()
    return to_post_out(db, list(posts), viewer), total


def create_post(db: Session, club_id: int, author: User, data: PostCreate) -> PostOut:
    """An accepted member shares a post in an active club."""
    club = _require_member(db, club_id, author)
    if not club.is_active:
        raise ConflictError("This club is inactive", reason="club_inactive")
    post = ClubPost(club_id=club_id, author_id=author.id, body=data.body)
    db.add(post)
    db.commit()
    db.refresh(post)
    return to_post_out(db, [post], author)[0]


def _get_post(db: Session, club_id: int, post_id: int) -> ClubPost:
    post = db.get(ClubPost, post_id)
    if post is None or post.club_id != club_id:
        raise NotFoundError("Post not found")
    return post


def update_post(db: Session, club_id: int, post_id: int, viewer: User, data: PostUpdate) -> PostOut:
    """Authors edit their own posts while they are still members."""
    _require_member(db, club_id, viewer)
    post = _get_post(db, club_id, post_id)
    if not to_post_out(db, [post], viewer)[0].can_edit:
        raise ForbiddenError("You can only edit your own posts")
    post.body = data.body
    post.edited_at = utcnow()
    db.commit()
    db.refresh(post)
    return to_post_out(db, [post], viewer)[0]


def delete_post(db: Session, club_id: int, post_id: int, viewer: User) -> None:
    """Authors delete their own posts; the president, committee leaders and admins any post."""
    post = _get_post(db, club_id, post_id)
    get_visible_club(db, club_id, viewer)
    if not to_post_out(db, [post], viewer)[0].can_delete:
        raise ForbiddenError("You can't delete this post")
    db.delete(post)
    db.commit()


def user_posts(
    db: Session, user_id: int, viewer: User, limit: int, offset: int
) -> tuple[list[PostOut], int]:
    """All of a user's posts in active clubs, newest first (public to logged-in users)."""
    get_visible_user(db, user_id, viewer)
    query = (
        select(ClubPost)
        .join(Club, Club.id == ClubPost.club_id)
        .where(ClubPost.author_id == user_id, Club.is_active.is_(True))
    )
    total = db.scalar(select(func.count()).select_from(query.subquery())) or 0
    posts = db.scalars(
        query.order_by(ClubPost.created_at.desc(), ClubPost.id.desc()).limit(limit).offset(offset)
    ).all()
    return to_post_out(db, list(posts), viewer), total
