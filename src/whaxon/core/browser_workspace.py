"""Isolated assessment browser workspace (A160-A162, A164-A169)."""
from __future__ import annotations

import os
import re
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .mcp_client import MCPSecurityError, validate_mcp_endpoint

_CRED_HEADER_RE = re.compile(r"(?i)^(authorization|cookie|set-cookie|x-api-key)$")


class BrowserWorkspaceError(ValueError):
    """Raised when a browser workspace action violates isolation or scope."""


@dataclass
class BrowserSession:
    session_id: str
    assessment_id: str
    profile_dir: Path
    allowed_origins: tuple[str, ...]
    active: bool = True
    navigations: list[dict[str, Any]] = field(default_factory=list)
    screenshots: list[dict[str, Any]] = field(default_factory=list)
    audit_events: list[dict[str, Any]] = field(default_factory=list)


class BrowserWorkspaceManager:
    """Manages isolated per-session browser state, evidence, and shared AI context."""

    def __init__(self, root_dir: str | Path) -> None:
        self.root_dir = Path(root_dir).resolve()
        self.root_dir.mkdir(parents=True, exist_ok=True)
        self._sessions: dict[str, BrowserSession] = {}

    def create_session(
        self,
        *,
        assessment_id: str,
        allowed_origins: tuple[str, ...],
        allow_loopback_http: bool = False,
    ) -> BrowserSession:
        if not assessment_id.strip():
            raise BrowserWorkspaceError("assessment_id is required")
        normalized_origins: list[str] = []
        for origin in allowed_origins:
            try:
                normalized_origins.append(
                    validate_mcp_endpoint(origin, allow_loopback_http=allow_loopback_http)
                )
            except MCPSecurityError as exc:
                raise BrowserWorkspaceError(str(exc)) from exc
        if not normalized_origins:
            raise BrowserWorkspaceError("at least one allowed origin is required")

        sid = uuid.uuid4().hex[:16]
        profile_dir = (self.root_dir / sid).resolve()
        profile_dir.mkdir(parents=True, exist_ok=True)
        os.chmod(profile_dir, 0o700)

        session = BrowserSession(
            session_id=sid,
            assessment_id=assessment_id,
            profile_dir=profile_dir,
            allowed_origins=tuple(normalized_origins),
        )
        session.audit_events.append({
            "event": "session_created",
            "timestamp": time.time(),
            "allowed_origins": list(session.allowed_origins),
        })
        self._sessions[sid] = session
        return session

    def _get_active(self, session_id: str) -> BrowserSession:
        session = self._sessions.get(session_id)
        if session is None:
            raise BrowserWorkspaceError(f"unknown browser session: {session_id}")
        if not session.active:
            raise BrowserWorkspaceError(f"browser session {session_id} is closed")
        return session

    def record_navigation(
        self,
        session_id: str,
        *,
        url: str,
        status_code: int,
        headers: dict[str, str] | None = None,
    ) -> dict[str, Any]:
        session = self._get_active(session_id)
        if not any(url.startswith(origin) for origin in session.allowed_origins):
            raise BrowserWorkspaceError(f"navigation outside allowed origins: {url}")

        redacted_headers = {
            k: ("[REDACTED]" if _CRED_HEADER_RE.match(k) else v)
            for k, v in (headers or {}).items()
        }
        entry = {
            "url": url,
            "status_code": int(status_code),
            "headers": redacted_headers,
            "timestamp": time.time(),
        }
        session.navigations.append(entry)
        session.audit_events.append({"event": "navigation", "url": url, "status_code": status_code})
        return entry

    def record_screenshot(
        self,
        session_id: str,
        *,
        name: str,
        sha256: str,
    ) -> dict[str, Any]:
        session = self._get_active(session_id)
        if not re.fullmatch(r"[A-Za-z0-9_.-]+\.png", name):
            raise BrowserWorkspaceError(f"unsafe screenshot filename: {name!r}")
        ref = {
            "name": name,
            "path": str(session.profile_dir / name),
            "sha256": sha256,
            "timestamp": time.time(),
        }
        session.screenshots.append(ref)
        session.audit_events.append({"event": "screenshot_captured", "name": name, "sha256": sha256})
        return ref

    def shared_ai_context(self, session_id: str) -> dict[str, Any]:
        """Return a credential-free read-only context summary for operator + AI (A161)."""
        session = self._sessions.get(session_id)
        if session is None:
            raise BrowserWorkspaceError(f"unknown browser session: {session_id}")
        return {
            "session_id": session.session_id,
            "assessment_id": session.assessment_id,
            "active": session.active,
            "recent_urls": [n["url"] for n in session.navigations[-10:]],
            "screenshot_count": len(session.screenshots),
            "grants_authority": False,
        }

    def close_session(self, session_id: str) -> None:
        session = self._get_active(session_id)
        session.active = False
        session.audit_events.append({"event": "session_closed", "timestamp": time.time()})
