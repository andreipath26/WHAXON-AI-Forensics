"""Browser extension integration (A168): manifest and signed capture handoff verification."""
from __future__ import annotations

import hashlib
import hmac
import json
from dataclasses import dataclass

from .browser_workspace import BrowserWorkspaceManager


class BrowserExtensionError(ValueError):
    """Raised when a browser extension manifest or handoff message fails validation."""


@dataclass(frozen=True)
class ExtensionManifest:
    extension_id: str
    version: str
    allowed_permissions: tuple[str, ...]


def validate_extension_manifest(raw_json: str) -> ExtensionManifest:
    data = json.loads(raw_json)
    ext_id = str(data.get("extension_id", "")).strip()
    version = str(data.get("version", "")).strip()
    perms = tuple(str(p) for p in (data.get("permissions") or ()))
    if not ext_id or not version:
        raise BrowserExtensionError("extension_id and version are required")
    if "<all_urls>" in perms:
        raise BrowserExtensionError("wildcard <all_urls> permission is forbidden")
    return ExtensionManifest(extension_id=ext_id, version=version, allowed_permissions=perms)


def handoff_extension_navigation(
    mgr: BrowserWorkspaceManager,
    *,
    session_id: str,
    url: str,
    status_code: int,
    signature_hex: str,
    extension_secret: bytes,
) -> dict[str, object]:
    expected = hmac.new(extension_secret, f"{session_id}:{url}:{status_code}".encode(), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expected, signature_hex.strip().lower()):
        raise BrowserExtensionError("invalid browser extension handoff signature")
    return mgr.record_navigation(session_id, url=url, status_code=status_code)
