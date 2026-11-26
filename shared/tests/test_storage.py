"""Tests for upload validation and safe path resolution."""

import io

import pytest
from fastapi import UploadFile
from starlette.datastructures import Headers

from shared.errors import BadRequestError, NotFoundError
from shared.storage import resolve_path, save_upload

PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 16


def _upload(data: bytes, content_type: str, name: str = "f") -> UploadFile:
    return UploadFile(
        file=io.BytesIO(data), filename=name, headers=Headers({"content-type": content_type})
    )


def test_valid_png_is_saved_with_random_name():
    path = save_upload(_upload(PNG, "image/png", "../../evil.png"), "logos")
    assert path.startswith("logos/") and path.endswith(".png")
    assert "evil" not in path
    assert resolve_path(path).read_bytes() == PNG


def test_disallowed_type_is_rejected():
    with pytest.raises(BadRequestError):
        save_upload(_upload(b"text", "text/plain"), "x")


def test_mismatched_signature_is_rejected():
    with pytest.raises(BadRequestError):
        save_upload(_upload(b"%PDF-1.7", "image/png"), "x")


def test_size_limit_is_enforced():
    with pytest.raises(BadRequestError):
        save_upload(_upload(PNG + b"\x00" * (1024 * 1024 + 1), "image/png"), "x", max_mb=1)


def test_path_traversal_is_blocked():
    with pytest.raises(NotFoundError):
        resolve_path("../../etc/passwd")
