"""File storage: validated uploads saved on disk, paths stored in PostgreSQL.

Uploads are checked three ways: declared MIME type, real file signature
("magic bytes", so a renamed .exe can't pass as a .png) and maximum size.
Saved files get random names, so user-supplied filenames never touch the disk.
"""

import uuid
from pathlib import Path

from fastapi import UploadFile

from shared.config import get_settings
from shared.errors import BadRequestError, NotFoundError

# MIME type -> (file extension, accepted leading byte signatures)
_SIGNATURES: dict[str, tuple[str, tuple[bytes, ...]]] = {
    "image/png": (".png", (b"\x89PNG\r\n\x1a\n",)),
    "image/jpeg": (".jpg", (b"\xff\xd8\xff",)),
    "application/pdf": (".pdf", (b"%PDF-",)),
}

_CHUNK_SIZE = 1024 * 1024


def _storage_root() -> Path:
    """Return the storage root directory, creating it if needed."""
    root = get_settings().storage_path
    root.mkdir(parents=True, exist_ok=True)
    return root


def save_upload(
    upload: UploadFile,
    subdir: str,
    allowed_types: list[str] | None = None,
    max_mb: int | None = None,
) -> str:
    """Validate and store an uploaded file. Returns its path relative to the storage root."""
    settings = get_settings()
    allowed = allowed_types or settings.allowed_upload_type_list
    limit_bytes = (max_mb or settings.max_upload_mb) * 1024 * 1024

    content_type = (upload.content_type or "").lower()
    if content_type not in allowed or content_type not in _SIGNATURES:
        raise BadRequestError(f"File type not allowed. Allowed types: {', '.join(allowed)}")

    data = bytearray()
    while chunk := upload.file.read(_CHUNK_SIZE):
        data.extend(chunk)
        if len(data) > limit_bytes:
            raise BadRequestError(f"File is too large (maximum {limit_bytes // (1024 * 1024)} MB)")
    if not data:
        raise BadRequestError("Uploaded file is empty")

    extension, signatures = _SIGNATURES[content_type]
    if not any(bytes(data).startswith(sig) for sig in signatures):
        raise BadRequestError("File content does not match its declared type")

    return save_bytes(bytes(data), subdir, extension)


def save_bytes(data: bytes, subdir: str, extension: str) -> str:
    """Write raw bytes to a new randomly named file. Returns the relative path."""
    target_dir = _storage_root() / subdir
    target_dir.mkdir(parents=True, exist_ok=True)
    filename = f"{uuid.uuid4().hex}{extension}"
    (target_dir / filename).write_bytes(data)
    return f"{subdir}/{filename}"


def resolve_path(relative_path: str) -> Path:
    """Return the absolute path of a stored file, refusing paths outside the storage root."""
    root = _storage_root().resolve()
    full = (root / relative_path).resolve()
    if not full.is_relative_to(root) or not full.is_file():
        raise NotFoundError("File not found")
    return full


def delete_file(relative_path: str | None) -> None:
    """Delete a stored file if it exists (missing files are ignored)."""
    if not relative_path:
        return
    try:
        resolve_path(relative_path).unlink(missing_ok=True)
    except NotFoundError:
        pass
