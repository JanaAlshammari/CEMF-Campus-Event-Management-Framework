"""Membership endpoints: apply, review applications, members and committee leaders."""

from fastapi import APIRouter, Depends, status
from sqlalchemy.orm import Session

from services.club_service.database import get_db
from services.club_service.deps import get_active_user
from services.club_service.models import MembershipStatus, User
from services.club_service.schemas.memberships import (
    ApplicationCreate,
    ApplicationDecision,
    ApplicationFormOut,
    MemberRoleUpdate,
    MembershipOut,
)
from services.club_service.services import memberships as membership_service

router = APIRouter(tags=["memberships"])


@router.get("/clubs/{club_id}/application-form", response_model=ApplicationFormOut)
def application_form(
    club_id: int, user: User = Depends(get_active_user), db: Session = Depends(get_db)
) -> ApplicationFormOut:
    """The club application form: the questions (English and Arabic), your details
    prefilled from your profile, and whether you can apply (`blocked_reason` if not)."""
    return membership_service.get_application_form(db, club_id, user)


@router.post(
    "/clubs/{club_id}/applications",
    response_model=MembershipOut,
    status_code=status.HTTP_201_CREATED,
)
def apply_to_club(
    club_id: int,
    data: ApplicationCreate,
    student: User = Depends(get_active_user),
    db: Session = Depends(get_db),
) -> MembershipOut:
    """**Student:** apply to join a club with the application form.

    Answer every question (`400 answers_required`); a major is required, from the
    profile or the form (`400 major_required`). Only one pending application per club
    (409). The president and committee leaders review it.
    """
    membership = membership_service.apply_to_club(db, club_id, student, data)
    return membership_service.to_membership_out(membership)


@router.get("/memberships/me", response_model=list[MembershipOut])
def my_memberships(
    user: User = Depends(get_active_user), db: Session = Depends(get_db)
) -> list[MembershipOut]:
    """List your own applications and memberships (Pending / Accepted / Rejected)."""
    return [
        membership_service.to_membership_out(m)
        for m in membership_service.list_my_memberships(db, user)
    ]


@router.get("/clubs/{club_id}/applications", response_model=list[MembershipOut])
def list_applications(
    club_id: int,
    status_filter: MembershipStatus | None = MembershipStatus.PENDING,
    actor: User = Depends(get_active_user),
    db: Session = Depends(get_db),
) -> list[MembershipOut]:
    """**President, Committee Leader or Admin:** list applications with their answers
    (pending by default; pass `status_filter`)."""
    return [
        membership_service.to_membership_out(m)
        for m in membership_service.list_applications(db, club_id, actor, status_filter)
    ]


@router.patch("/clubs/{club_id}/applications/{application_id}", response_model=MembershipOut)
def decide_application(
    club_id: int,
    application_id: int,
    data: ApplicationDecision,
    actor: User = Depends(get_active_user),
    db: Session = Depends(get_db),
) -> MembershipOut:
    """**President, Committee Leader or Admin:** accept or reject a pending application.

    Accepted students join the member list. The reviewer is recorded (`decided_by`).
    """
    membership = membership_service.decide_application(
        db, club_id, application_id, data.decision, actor
    )
    return membership_service.to_membership_out(membership)


@router.get("/clubs/{club_id}/members", response_model=list[MembershipOut])
def list_members(
    club_id: int, actor: User = Depends(get_active_user), db: Session = Depends(get_db)
) -> list[MembershipOut]:
    """**President/Admin:** view the club's member list with club roles."""
    return [
        membership_service.to_membership_out(m)
        for m in membership_service.list_members(db, club_id, actor)
    ]


@router.put("/clubs/{club_id}/members/{user_id}/role", response_model=MembershipOut)
def set_member_role(
    club_id: int,
    user_id: int,
    data: MemberRoleUpdate,
    actor: User = Depends(get_active_user),
    db: Session = Depends(get_db),
) -> MembershipOut:
    """**President/Admin:** assign (`committee_leader`) or remove (`member`) the
    Committee Leader role for a club member."""
    membership = membership_service.set_member_role(db, club_id, user_id, data.club_role, actor)
    return membership_service.to_membership_out(membership)
