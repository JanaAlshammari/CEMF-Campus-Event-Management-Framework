"""Membership application and member-management schemas."""

from datetime import datetime
from typing import Annotated, Literal

from pydantic import BaseModel, Field, StringConstraints

from services.club_service.application_questions import ANSWER_MAX_LENGTH
from services.club_service.models.enums import ClubRole, MembershipStatus
from services.club_service.schemas.common import ORMModel
from services.club_service.schemas.profiles import Department, Major
from services.club_service.schemas.users import UserBrief, UserOut

Answer = Annotated[str, StringConstraints(strip_whitespace=True, max_length=ANSWER_MAX_LENGTH)]


# ---------------------------------------------------------------- application form


class QuestionOut(BaseModel):
    """One application question in English and Arabic."""

    key: str
    en: str
    ar: str
    required: bool
    max_length: int


class ApplicantPrefill(BaseModel):
    """The applicant's details, prefilled from their profile."""

    full_name: str
    email: str
    university_id: str | None
    major: str
    college_id: int | None
    department: str


class ApplicationFormOut(BaseModel):
    """Everything the application page needs for one club."""

    club_id: int
    club_name: str
    club_logo_url: str | None
    questions: list[QuestionOut]
    applicant: ApplicantPrefill
    can_apply: bool
    blocked_reason: (
        Literal[
            "not_student",
            "club_inactive",
            "pending",
            "member",
            "applications_not_open",
            "applications_closed",
        ]
        | None
    ) = Field(description="Why the student can't apply right now (null when they can)")
    registration_start: datetime | None = None
    registration_end: datetime | None = None


class ApplicationCreate(BaseModel):
    """A student applies to join a club with the application form.

    `answers` maps each question `key` to the answer (Arabic or English). `major`,
    `college_id` and `department` come prefilled from the profile and may be corrected;
    leave them out to use the profile as it is. `save_to_profile` also writes them back to
    the student's profile.
    """

    answers: dict[str, Answer]
    major: Major | None = None
    college_id: int | None = None
    department: Department | None = None
    save_to_profile: bool = False


class AnswerOut(BaseModel):
    """A question as it was asked, with the applicant's answer."""

    key: str
    question_en: str
    question_ar: str
    answer: str


class ApplicantDetails(BaseModel):
    """The applicant's details as submitted with the application."""

    university_id: str | None = None
    major: str = ""
    college_id: int | None = None
    college_name: str = ""
    college_name_ar: str = ""
    department: str = ""


class DecidedBy(BaseModel):
    """Who accepted or rejected an application."""

    id: int
    full_name: str


class ApplicationDecision(BaseModel):
    """President/admin decision on a pending application."""

    decision: Literal["accepted", "rejected"]


class MemberRoleUpdate(BaseModel):
    """President (or vice president) assigns the Committee Leader role; only the president
    or an admin assigns or removes the Vice President role."""

    club_role: Literal["member", "committee_leader", "vice_president"]


class MembershipOut(ORMModel):
    """A membership / application record."""

    id: int
    club_id: int
    club_name: str
    user: UserBrief
    status: MembershipStatus
    club_role: ClubRole
    motivation: str | None = Field(description="Older applications only (before the form)")
    answers: list[AnswerOut] = []
    applicant_details: ApplicantDetails = ApplicantDetails()
    created_at: datetime
    decided_at: datetime | None
    decided_by: DecidedBy | None = None


class MeOut(UserOut):
    """The current user plus all of their club applications/memberships."""

    avatar_url: str | None = None
    memberships: list[MembershipOut]
