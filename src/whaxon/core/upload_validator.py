"""Secure file upload validation (A092): extension, size, filename, and magic-byte checks."""
from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

_SAFE_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")
_ALLOWED_EXTENSIONS = frozenset({".json", ".sarif", ".xml", ".har", ".txt", ".csv", ".png"})


class UploadValidationError(ValueError):
    """Raised when an uploaded file fails security validation."""


@dataclass(frozen=True)
class ValidatedUpload:
    safe_filename: str
    extension: str
    size_bytes: int


def validate_upload(
    filename: str,
    payload: bytes,
    *,
    max_bytes: int = 25 * 1024 * 1024,
) -> ValidatedUpload:
    """Validate upload filename, extension, size, and basic content safety."""
    base = Path(filename).name
    if base != filename or not _SAFE_NAME_RE.fullmatch(base) or ".." in base:
        raise UploadValidationError(f"unsafe upload filename: {filename!r}")
    ext = Path(base).suffix.lower()
    if ext not in _ALLOWED_EXTENSIONS:
        raise UploadValidationError(f"unsupported upload extension: {ext!r}")
    if not payload:
        raise UploadValidationError("empty upload payload rejected")
    if len(payload) > max_bytes:
        raise UploadValidationError("upload exceeds maximum size limit")
    if ext == ".png" and not payload.startswith(b"\x89PNG\r\n\x1a\n"):
        raise UploadValidationError("PNG magic bytes mismatch")
    return ValidatedUpload(safe_filename=base, extension=ext, size_bytes=len(payload))
