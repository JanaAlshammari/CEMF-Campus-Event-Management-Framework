"""Certificate endpoints: students list and download only their own PDFs."""

from fastapi import APIRouter, Depends
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session

from services.attendance_service.database import get_db
from services.attendance_service.schemas.attendance import CertificateOut
from services.attendance_service.services import certificates as certificate_service
from shared.auth import CurrentUser, get_current_user

router = APIRouter(prefix="/certificates", tags=["certificates"])


@router.get("/me", response_model=list[CertificateOut])
def my_certificates(
    user: CurrentUser = Depends(get_current_user), db: Session = Depends(get_db)
) -> list[CertificateOut]:
    """Your certificates of attendance."""
    return [
        certificate_service.to_certificate_out(c)
        for c in certificate_service.list_my_certificates(db, user)
    ]


@router.get("/{certificate_uid}/download", response_class=FileResponse)
def download_certificate(
    certificate_uid: str,
    user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> FileResponse:
    """Download your certificate as a PDF. Anyone else gets `404`."""
    path = certificate_service.certificate_file(db, user, certificate_uid)
    return FileResponse(
        path,
        media_type="application/pdf",
        filename=f"certificate-{certificate_uid.upper()}.pdf",
    )
