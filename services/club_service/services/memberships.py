"""Membership applications, decisions, member list and committee leader roles.

Students apply with the application form: the questions in `application_questions`
(answered in Arabic or English) plus their details, prefilled from their profile. The
club's president, its committee leaders and admins review applications; only the
president and admins manage members and roles.
"""

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, joinedload

from services.club_service.application_questions import APPLICATION_QUESTIONS
from services.club_service.models import (
    Club,
    ClubRole,
    College,
    GlobalRole,
    Membership,
    MembershipStatus,
    NotificationKind,
    User,
)
from services.club_service.schemas.memberships import (
    AnswerOut,
    ApplicantDetails,
    ApplicantPrefill,
    ApplicationCreate,
    ApplicationFormOut,
    DecidedBy,
    MembershipOut,
    QuestionOut,
)
from services.club_service.schemas.users import UserBrief
from services.club_service.services.access import (
    ClubPermission,
    get_club_or_404,
    require_club_permission,
)
from services.club_service.services.clubs import applications_status, ensure_college_exists
from services.club_service.services.committees import release_leadership
from services.club_service.services.notifications import add_notifications
from services.club_service.services.profiles import logo_url
from shared.auth import CLUB_ROLE_ORDER
from shared.database import utcnow
from shared.errors import BadRequestError, ConflictError, ForbiddenError, NotFoundError


def to_membership_out(membership: Membership) -> MembershipOut:
    """Convert a Membership (with user and club loaded) into its response schema."""
    decider = membership.decided_by
    return MembershipOut(
        id=membership.id,
        club_id=membership.club_id,
        club_name=membership.club.name,
        user=UserBrief.model_validate(membership.user),
        status=membership.status,
        club_role=membership.club_role,
        motivation=membership.motivation,
        answers=[AnswerOut(**a) for a in membership.answers or []],
        applicant_details=ApplicantDetails(**(membership.applicant_details or {})),
        created_at=membership.created_at,
        decided_at=membership.decided_at,
        decided_by=DecidedBy(id=decider.id, full_name=decider.full_name) if decider else None,
    )


def _with_relations():
    """Query options that eager-load the user and club of each membership."""
    return (joinedload(Membership.user), joinedload(Membership.club))


def _open_membership(db: Session, club_id: int, user_id: int) -> Membership | None:
    """The user's pending application or accepted membership in the club, if any."""
    return db.scalar(
        select(Membership).where(
            Membership.club_id == club_id,
            Membership.user_id == user_id,
            Membership.status.in_([MembershipStatus.PENDING, MembershipStatus.ACCEPTED]),
        )
    )


# ---------------------------------------------------------------- application form


def get_application_form(db: Session, club_id: int, user: User) -> ApplicationFormOut:
    """The application questions plus the user's profile details to prefill the form."""
    club = get_club_or_404(db, club_id)
    if not club.is_active and user.role != GlobalRole.ADMIN:
        raise NotFoundError("Club not found")

    blocked = None
    if user.role != GlobalRole.STUDENT:
        blocked = "not_student"
    elif not club.is_active:
        blocked = "club_inactive"
    else:
        existing = _open_membership(db, club_id, user.id)
        if existing is not None:
            blocked = "pending" if existing.status == MembershipStatus.PENDING else "member"
        elif applications_status(club) != "open":
            blocked = (
                "applications_not_open"
                if applications_status(club) == "not_open_yet"
                else "applications_closed"
            )

    return ApplicationFormOut(
        club_id=club.id,
        club_name=club.name,
        club_logo_url=logo_url(club),
        questions=[
            QuestionOut(key=q.key, en=q.en, ar=q.ar, required=q.required, max_length=q.max_length)
            for q in APPLICATION_QUESTIONS
        ],
        applicant=ApplicantPrefill(
            full_name=user.full_name,
            email=user.email,
            university_id=user.university_id,
            major=user.major,
            college_id=user.college_id,
            department=user.department,
        ),
        can_apply=blocked is None,
        blocked_reason=blocked,
        registration_start=club.registration_start,
        registration_end=club.registration_end,
    )


def _collect_answers(data: ApplicationCreate) -> list[dict]:
    """Check the answers against the questions and pair each with its question text."""
    known = {q.key for q in APPLICATION_QUESTIONS}
    unknown = sorted(set(data.answers) - known)
    if unknown:
        raise BadRequestError(f"Unknown question: {', '.join(unknown)}", reason="unknown_question")
    missing = [q.en for q in APPLICATION_QUESTIONS if q.required and not data.answers.get(q.key)]
    if missing:
        raise BadRequestError(
            "Please answer every required question: " + " · ".join(missing),
            reason="answers_required",
        )
    return [
        {"key": q.key, "question_en": q.en, "question_ar": q.ar, "answer": data.answers[q.key]}
        for q in APPLICATION_QUESTIONS
        if data.answers.get(q.key)
    ]


def _applicant_details(db: Session, student: User, data: ApplicationCreate) -> dict:
    """The applicant's details: their profile, corrected by what the form sent."""
    major = data.major if data.major is not None else student.major
    department = data.department if data.department is not None else student.department
    college_id = data.college_id if "college_id" in data.model_fields_set else student.college_id
    if not major:
        raise BadRequestError("Please enter your major", reason="major_required")
    college = None
    if college_id is not None:
        ensure_college_exists(db, college_id)
        college = db.get(College, college_id)
    return {
        "university_id": student.university_id,
        "major": major,
        "college_id": college_id,
        "college_name": college.name if college else "",
        "college_name_ar": college.name_ar if college else "",
        "department": department,
    }


def _ensure_applications_open(club: Club) -> None:
    """409 when the club's application window is not open right now."""
    status = applications_status(club)
    if status == "not_open_yet":
        raise ConflictError(
            f"Applications to {club.name} open on {club.registration_start:%d %b %Y, %H:%M} UTC",
            reason="applications_not_open",
        )
    if status == "closed":
        raise ConflictError(
            f"Applications to {club.name} closed on {club.registration_end:%d %b %Y, %H:%M} UTC",
            reason="applications_closed",
        )


def apply_to_club(db: Session, club_id: int, student: User, data: ApplicationCreate) -> Membership:
    """A student applies to a club with the application form.

    At most one pending application (or membership) per club, and only while the club's
    application window is open (`409 applications_not_open` / `applications_closed`).
    """
    if student.role != GlobalRole.STUDENT:
        raise ForbiddenError("Only students can apply to clubs")
    club = get_club_or_404(db, club_id)
    if not club.is_active:
        raise BadRequestError("This club is not accepting applications")

    existing = _open_membership(db, club_id, student.id)
    if existing is not None:
        if existing.status == MembershipStatus.PENDING:
            raise ConflictError("You already have a pending application for this club")
        raise ConflictError("You are already a member of this club")
    _ensure_applications_open(club)

    answers = _collect_answers(data)
    details = _applicant_details(db, student, data)
    if data.save_to_profile:
        student.major = details["major"]
        student.college_id = details["college_id"]
        student.department = details["department"]
        student.updated_at = utcnow()

    membership = Membership(
        user_id=student.id,
        club_id=club_id,
        status=MembershipStatus.PENDING,
        club_role=ClubRole.MEMBER,
        answers=answers,
        applicant_details=details,
    )
    db.add(membership)
    try:
        db.commit()
    except IntegrityError as exc:  # a simultaneous duplicate request hit the unique index
        db.rollback()
        raise ConflictError("You already have a pending application for this club") from exc
    return _load(db, membership.id)


# ---------------------------------------------------------------- review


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
    """President, committee leaders or admin list the club's applications (by status)."""
    require_club_permission(db, actor, club_id, ClubPermission.REVIEW_APPLICATIONS)
    query = select(Membership).options(*_with_relations()).where(Membership.club_id == club_id)
    if status is not None:
        query = query.where(Membership.status == status)
    return list(db.scalars(query.order_by(Membership.created_at)).all())


def decide_application(
    db: Session, club_id: int, application_id: int, decision: str, actor: User
) -> Membership:
    """President, a committee leader or admin accepts or rejects a pending application."""
    require_club_permission(db, actor, club_id, ClubPermission.REVIEW_APPLICATIONS)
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
    _notify_decision(db, membership)
    db.commit()
    db.expire(membership, ["decided_by"])  # reload the reviewer for the response
    return _load(db, membership.id)


def _notify_decision(db: Session, membership: Membership) -> None:
    """Tell the applicant whether they were accepted (same transaction as the decision)."""
    club = membership.club
    link = f"/pages/club.html?id={club.id}"
    if membership.status == MembershipStatus.ACCEPTED:
        kind = NotificationKind.APPLICATION_ACCEPTED
        title = f"Welcome to {club.name}! Your application was accepted"
        body = "You're now a member: you can post in the club and see its member announcements."
    else:
        kind = NotificationKind.APPLICATION_REJECTED
        title = f"Your application to {club.name} wasn't accepted"
        body = "You can apply again later."
    add_notifications(db, [membership.user_id], kind, title, body, link, club.id)


# ---------------------------------------------------------------- members


def list_members(db: Session, club_id: int, actor: User) -> list[Membership]:
    """President, vice president or admin views accepted members (president first, then the
    vice president, committee leaders and members)."""
    require_club_permission(db, actor, club_id, ClubPermission.MANAGE_CLUB)
    members = db.scalars(
        select(Membership)
        .options(*_with_relations())
        .where(Membership.club_id == club_id, Membership.status == MembershipStatus.ACCEPTED)
    ).all()
    order = CLUB_ROLE_ORDER
    return sorted(members, key=lambda m: (order[m.club_role], m.user.full_name.lower()))


def set_member_role(
    db: Session, club_id: int, user_id: int, club_role: str, actor: User
) -> Membership:
    """President, vice president or admin assigns or removes the Committee Leader role;
    only the president or an admin appoints or removes the vice president (one per club)."""
    access = require_club_permission(db, actor, club_id, ClubPermission.MANAGE_CLUB)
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
    new_role = ClubRole(club_role)
    touches_vp = ClubRole.VICE_PRESIDENT in (membership.club_role, new_role)
    if touches_vp and not (access.is_admin or access.is_president):
        raise ForbiddenError("Only the president or an administrator can change the vice president")
    if new_role == ClubRole.VICE_PRESIDENT and membership.club_role != new_role:
        current_vp = db.scalar(
            select(Membership.id).where(
                Membership.club_id == club_id,
                Membership.status == MembershipStatus.ACCEPTED,
                Membership.club_role == ClubRole.VICE_PRESIDENT,
            )
        )
        if current_vp is not None:
            raise ConflictError(
                "The club already has a vice president. Remove that role first.",
                reason="vice_president_exists",
            )
    if membership.club_role != new_role:
        membership.club_role = ClubRole(club_role)
        membership.role_since = utcnow()
        if membership.club_role != ClubRole.COMMITTEE_LEADER:
            release_leadership(db, club_id, user_id)  # they no longer lead their committees
    db.commit()
    return _load(db, membership.id)


def _load(db: Session, membership_id: int) -> Membership:
    """Reload a membership with its user and club."""
    membership = db.scalar(
        select(Membership).options(*_with_relations()).where(Membership.id == membership_id)
    )
    assert membership is not None
    return membership
