"""Registration and login."""

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from services.club_service.models import GlobalRole, User
from services.club_service.schemas.users import RegisterRequest
from shared.errors import ConflictError, UnauthorizedError
from shared.security import create_access_token, hash_password, verify_password

# One message for every login failure: never reveal whether the email or the password was wrong.
INVALID_CREDENTIALS = "Invalid email or password"


def create_user_record(
    db: Session,
    *,
    email: str,
    full_name: str,
    password: str,
    university_id: str | None,
    role: GlobalRole,
    national_id: str | None = None,
) -> User:
    """Insert a new user with a hashed password (409 if email, university ID or National
    ID is taken)."""
    ensure_unique_identity(db, email=email, university_id=university_id)
    ensure_national_id_free(db, national_id)
    user = User(
        email=email,
        full_name=full_name,
        university_id=university_id,
        national_id=national_id,
        password_hash=hash_password(password),
        role=role,
        is_active=True,
    )
    db.add(user)
    try:
        db.commit()
    except IntegrityError as exc:  # concurrent registration with the same email
        db.rollback()
        raise ConflictError(
            "An account with this email, university ID or National ID already exists"
        ) from exc
    db.refresh(user)
    return user


def register_student(db: Session, data: RegisterRequest) -> User:
    """Self-registration: always creates a Student account."""
    return create_user_record(
        db,
        email=data.email,
        full_name=data.full_name,
        password=data.password,
        university_id=data.university_id,
        national_id=data.national_id,
        role=GlobalRole.STUDENT,
    )


def login(db: Session, email: str, password: str) -> tuple[str, int, User]:
    """Verify credentials and return ``(token, expires_in, user)``. Any failure -> generic 401."""
    user = db.scalar(select(User).where(User.email == email.lower()))
    password_ok = verify_password(password, user.password_hash if user else None)
    if user is None or not password_ok or not user.is_active:
        raise UnauthorizedError(INVALID_CREDENTIALS)
    token, expires_in = create_access_token(user.id, user.role.value, user.email)
    return token, expires_in, user


def ensure_unique_identity(
    db: Session, *, email: str, university_id: str | None, exclude_user_id: int | None = None
) -> None:
    """Raise ConflictError if the email or university ID belongs to another user."""
    conditions = [User.email == email]
    if university_id:
        conditions.append(User.university_id == university_id)
    for condition in conditions:
        query = select(User.id).where(condition)
        if exclude_user_id is not None:
            query = query.where(User.id != exclude_user_id)
        if db.scalar(query) is not None:
            raise ConflictError("An account with this email or university ID already exists")


def ensure_national_id_free(
    db: Session, national_id: str | None, exclude_user_id: int | None = None
) -> None:
    """Raise 409 `national_id_taken` if another account already has this National ID."""
    if not national_id:
        return
    query = select(User.id).where(User.national_id == national_id)
    if exclude_user_id is not None:
        query = query.where(User.id != exclude_user_id)
    if db.scalar(query) is not None:
        raise ConflictError(
            "Another account already has this National ID", reason="national_id_taken"
        )
