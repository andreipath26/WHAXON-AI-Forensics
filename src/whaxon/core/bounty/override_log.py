"""Append-only override log for bug-bounty program policies (§26.1.1).

Every time an operator bypasses a program policy rule (or force-submits a
report with recorded overrides), an attributed NDJSON line is appended using
``O_APPEND`` so overrides are durable, auditable, and visible at report time.
"""
from __future__ import annotations

import getpass
import json
import os
from datetime import datetime
from pathlib import Path
from typing import Any

from whaxon.core.program_policy import PROGRAMS_DIR


class OverrideLogError(ValueError):
    """Raised when an override log entry is invalid or cannot be written."""


def override_log_path(data_dir: str | Path, slug: str) -> Path:
    """Return the canonical append-only override log path for a program slug."""
    cleaned = (slug or "").strip()
    if not cleaned or "/" in cleaned or "\\" in cleaned or ".." in cleaned:
        raise OverrideLogError(f"invalid program slug: {slug!r}")
    return Path(data_dir) / PROGRAMS_DIR / f"{cleaned}.overrides.log"


def _default_operator() -> str:
    try:
        user = getpass.getuser()
        if user:
            return user
    except Exception:
        pass
    return os.environ.get("USER") or os.environ.get("USERNAME") or "operator"


def record_override(
    data_dir: str | Path,
    *,
    slug: str,
    kind: str,
    reason: str,
    operator: str | None = None,
    session_id: str | None = None,
    tool: str | None = None,
    mode: str | None = None,
    flag: str | None = None,
    previous: Any = None,
    new: Any = None,
    extra: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Append one attributed override entry to ``<slug>.overrides.log``."""
    cleaned_kind = (kind or "").strip()
    cleaned_reason = (reason or "").strip()
    if not cleaned_kind:
        raise OverrideLogError("override kind is required")
    if not cleaned_reason:
        raise OverrideLogError("override reason is required; no reason, no override")

    path = override_log_path(data_dir, slug)
    path.parent.mkdir(parents=True, exist_ok=True)
    actor = (operator or "").strip() or _default_operator()
    ts = datetime.now().astimezone().isoformat(timespec="seconds")

    entry: dict[str, Any] = {
        "ts": ts,
        "operator": actor,
        "slug": slug.strip(),
        "kind": cleaned_kind,
        "reason": cleaned_reason,
    }
    if session_id:
        entry["session_id"] = str(session_id)
    if tool:
        entry["tool"] = str(tool)
    if mode:
        entry["mode"] = str(mode)
    if flag:
        entry["flag"] = str(flag)
    if previous is not None:
        entry["previous"] = previous
    if new is not None:
        entry["new"] = new
    if extra:
        for k, v in extra.items():
            if k not in entry:
                entry[k] = v

    line = (json.dumps(entry, sort_keys=True, ensure_ascii=False) + "\n").encode("utf-8")
    fd = os.open(str(path), os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
    try:
        os.write(fd, line)
    finally:
        os.close(fd)
    return entry


def read_overrides(data_dir: str | Path, slug: str) -> list[dict[str, Any]]:
    """Read all recorded override entries for a program slug."""
    path = override_log_path(data_dir, slug)
    if not path.exists():
        return []
    entries: list[dict[str, Any]] = []
    for raw in path.read_text(encoding="utf-8").splitlines():
        text = raw.strip()
        if not text:
            continue
        parsed = json.loads(text)
        if isinstance(parsed, dict):
            entries.append(parsed)
    return entries


def overrides_for_session(
    data_dir: str | Path,
    slug: str,
    *,
    session_id: str | None = None,
    tools_used: set[str] | None = None,
) -> list[dict[str, Any]]:
    """Return overrides matching a session ID, used tools, or global policy flags."""
    all_entries = read_overrides(data_dir, slug)
    if not all_entries:
        return []
    matched: list[dict[str, Any]] = []
    for entry in all_entries:
        entry_session = entry.get("session_id")
        entry_tool = entry.get("tool")
        entry_kind = str(entry.get("kind") or "")
        if (
            (session_id and entry_session == session_id)
            or (tools_used and entry_tool and entry_tool in tools_used)
            or entry_kind in {"ai_flag_enabled", "policy_override", "force_submit"}
            or (not session_id and not tools_used)
        ):
            matched.append(entry)
    return matched
