"""Bounded, supervised bug-bounty campaign lifecycle.

This module deliberately manages authorization state and audit evidence only.
It never dispatches a network request, starts a tool, or submits a report.
Every campaign has an explicit program/target/permission envelope, finite
limits, a durable transition log, and an emergency-stop latch.
"""
from __future__ import annotations

import hashlib
import json
import os
import tempfile
import threading
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from whaxon.core.program_policy import load_policy

CAMPAIGN_DIR = "campaigns"
_LOCK = threading.RLock()
_STATUSES = frozenset({"draft", "approved", "active", "paused", "stopped", "expired", "completed"})
_TERMINAL = frozenset({"stopped", "expired", "completed"})


class CampaignError(RuntimeError):
    """A campaign request was invalid or failed closed."""


def _now() -> datetime:
    return datetime.now(UTC)


def _timestamp(value: str | float | int | datetime) -> float:
    if isinstance(value, bool):
        raise CampaignError("expires_at must be a future timestamp or ISO-8601 value")
    if isinstance(value, datetime):
        result = value.astimezone(UTC).timestamp()
    elif isinstance(value, (int, float)):
        result = float(value)
    else:
        text = str(value).strip().replace("Z", "+00:00")
        try:
            result = datetime.fromisoformat(text).astimezone(UTC).timestamp()
        except ValueError as exc:
            raise CampaignError("expires_at must be a future timestamp or ISO-8601 value") from exc
    if result <= _now().timestamp():
        raise CampaignError("campaign expiry must be in the future")
    return result


def _iso(ts: float) -> str:
    return datetime.fromtimestamp(ts, UTC).isoformat().replace("+00:00", "Z")


def _safe_id(value: str, label: str) -> str:
    value = str(value or "").strip()
    if not value or len(value) > 96 or any(ch not in "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_-" for ch in value):
        raise CampaignError(f"{label} must contain only letters, numbers, '_' or '-'")
    return value


def _target_host(target: str) -> str:
    raw = str(target or "").strip()
    if not raw or any(ch in raw for ch in "\r\n"):
        raise CampaignError("target is required")
    parsed = urlsplit(raw if "://" in raw else f"https://{raw}")
    if parsed.username or parsed.password or not parsed.hostname:
        raise CampaignError("target must be a host or URL without embedded credentials")
    return parsed.hostname.lower().rstrip(".")


def _positive_int(value: Any, label: str, *, allow_zero: bool = False) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or (value < 0 if allow_zero else value < 1):
        qualifier = "non-negative" if allow_zero else "positive"
        raise CampaignError(f"{label} must be a {qualifier} integer")
    return value


def _positive_float(value: Any, label: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or float(value) <= 0:
        raise CampaignError(f"{label} must be a positive number")
    return float(value)


def _atomic_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temp_name = tempfile.mkstemp(prefix=f".{path.name}.", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(payload, handle, indent=2, sort_keys=True)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp_name, path)
    finally:
        try:
            os.unlink(temp_name)
        except FileNotFoundError:
            pass


def _campaign_path(data_dir: str | Path, campaign_id: str) -> Path:
    return Path(data_dir) / CAMPAIGN_DIR / f"{_safe_id(campaign_id, 'campaign_id')}.json"


def _audit_path(data_dir: str | Path, campaign_id: str) -> Path:
    return Path(data_dir) / CAMPAIGN_DIR / f"{_safe_id(campaign_id, 'campaign_id')}.audit.jsonl"


def _read(data_dir: str | Path, campaign_id: str) -> dict[str, Any]:
    path = _campaign_path(data_dir, campaign_id)
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        raise CampaignError(f"unknown campaign '{campaign_id}'") from exc
    except (OSError, ValueError) as exc:
        raise CampaignError(f"campaign state is unreadable: {campaign_id}") from exc
    if not isinstance(data, dict) or data.get("campaign_id") != campaign_id:
        raise CampaignError(f"campaign state is invalid: {campaign_id}")
    return data


def _digest(event: dict[str, Any]) -> str:
    encoded = json.dumps(event, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()
    return hashlib.sha256(encoded).hexdigest()


def _audit(data_dir: str | Path, campaign_id: str) -> list[dict[str, Any]]:
    path = _audit_path(data_dir, campaign_id)
    if not path.exists():
        return []
    events: list[dict[str, Any]] = []
    previous = "0" * 64
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError as exc:
        raise CampaignError(f"campaign audit is unreadable: {campaign_id}") from exc
    for line in lines:
        try:
            event = json.loads(line)
        except ValueError as exc:
            raise CampaignError(f"campaign audit is malformed: {campaign_id}") from exc
        if not isinstance(event, dict) or event.get("previous_digest") != previous:
            raise CampaignError(f"campaign audit chain is invalid: {campaign_id}")
        expected = _digest({key: value for key, value in event.items() if key != "digest"})
        if event.get("digest") != expected:
            raise CampaignError(f"campaign audit digest is invalid: {campaign_id}")
        previous = expected
        events.append(event)
    return events


def _append_audit(data_dir: str | Path, campaign_id: str, event: dict[str, Any]) -> dict[str, Any]:
    prior = _audit(data_dir, campaign_id)
    record = {
        "event_id": uuid.uuid4().hex,
        "campaign_id": campaign_id,
        "at": _now().isoformat().replace("+00:00", "Z"),
        "previous_digest": prior[-1]["digest"] if prior else "0" * 64,
        **event,
    }
    record["digest"] = _digest(record)
    path = _audit_path(data_dir, campaign_id)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(record, sort_keys=True, ensure_ascii=False) + "\n")
        handle.flush()
        os.fsync(handle.fileno())
    return record


def _persist_transition(data_dir: str | Path, state: dict[str, Any], *, status: str, event: str, actor: str, reason: str = "") -> dict[str, Any]:
    previous = state["status"]
    state["status"] = status
    state["updated_at"] = _now().isoformat().replace("+00:00", "Z")
    if status in _TERMINAL:
        state["terminal_at"] = state["updated_at"]
    _atomic_json(_campaign_path(data_dir, state["campaign_id"]), state)
    _append_audit(data_dir, state["campaign_id"], {
        "event": event,
        "from_status": previous,
        "to_status": status,
        "actor": actor,
        "reason": reason,
    })
    return dict(state)


def _check_expiry(data_dir: str | Path, state: dict[str, Any]) -> dict[str, Any]:
    if state["status"] not in _TERMINAL and _now().timestamp() >= float(state["envelope"]["expires_at"]):
        return _persist_transition(data_dir, state, status="expired", event="campaign.expired", actor="system", reason="expiry reached")
    return state


def _load_active(data_dir: str | Path, campaign_id: str) -> dict[str, Any]:
    state = _check_expiry(data_dir, _read(data_dir, campaign_id))
    if state["status"] in {"stopped", "expired", "completed"}:
        raise CampaignError(f"campaign is {state['status']}")
    if state.get("emergency_stop"):
        raise CampaignError("campaign emergency stop is engaged")
    return state


def create_campaign(
    data_dir: str | Path,
    *,
    program_slug: str,
    target: str,
    permissions: list[str] | tuple[str, ...],
    expires_at: str | float | int,
    max_requests: int = 1,
    max_concurrency: int = 1,
    max_requests_per_second: float = 1.0,
    max_cost_microusd: int = 0,
    campaign_id: str | None = None,
    actor: str = "operator",
) -> dict[str, Any]:
    """Create a draft campaign after resolving the active program policy."""
    with _LOCK:
        policy = load_policy(data_dir, _safe_id(program_slug, "program_slug"))
        host = _target_host(target)
        if not policy.matches(host):
            raise CampaignError(f"target '{host}' is outside program policy '{policy.slug}'")
        ai_policy = policy.data.get("ai_policy") or {}
        if ai_policy.get("activation") != "active":
            raise CampaignError("program policy must be explicitly active before campaign creation")
        raw_permissions = [str(item).strip() for item in permissions]
        if not raw_permissions or any(not item or item == "*" for item in raw_permissions):
            raise CampaignError("campaign permissions must be explicit and non-empty")
        if len(set(raw_permissions)) != len(raw_permissions):
            raise CampaignError("campaign permissions must not contain duplicates")
        expires = _timestamp(expires_at)
        state = {
            "campaign_id": _safe_id(campaign_id or f"campaign-{uuid.uuid4().hex}", "campaign_id"),
            "status": "draft",
            "created_at": _now().isoformat().replace("+00:00", "Z"),
            "updated_at": _now().isoformat().replace("+00:00", "Z"),
            "program_slug": policy.slug,
            "target": target.strip(),
            "target_host": host,
            "envelope": {
                "program_slug": policy.slug,
                "target": target.strip(),
                "permissions": raw_permissions,
                "expires_at": expires,
                "max_requests": _positive_int(max_requests, "max_requests"),
                "max_concurrency": _positive_int(max_concurrency, "max_concurrency"),
                "max_requests_per_second": _positive_float(max_requests_per_second, "max_requests_per_second"),
                "max_cost_microusd": _positive_int(max_cost_microusd, "max_cost_microusd", allow_zero=True),
                "autonomous": False,
                "execution_enabled": False,
                "require_human_confirm": True,
            },
            "counters": {"proposals": 0, "reserved_requests": 0, "active_requests": 0, "cost_microusd": 0},
            "emergency_stop": False,
        }
        campaign_key = str(state["campaign_id"])
        path = _campaign_path(data_dir, campaign_key)
        if path.exists():
            raise CampaignError(f"campaign already exists: {state['campaign_id']}")
        _atomic_json(path, state)
        _append_audit(data_dir, campaign_key, {
            "event": "campaign.created",
            "from_status": None,
            "to_status": "draft",
            "actor": actor,
            "reason": "explicit supervised campaign envelope created",
        })
        return dict(state)


def get_campaign(data_dir: str | Path, campaign_id: str) -> dict[str, Any]:
    with _LOCK:
        return _check_expiry(data_dir, _read(data_dir, campaign_id))


def list_campaigns(data_dir: str | Path) -> list[dict[str, Any]]:
    directory = Path(data_dir) / CAMPAIGN_DIR
    if not directory.exists():
        return []
    with _LOCK:
        return [get_campaign(data_dir, path.stem) for path in sorted(directory.glob("campaign-*.json"))]


def _transition(data_dir: str | Path, campaign_id: str, *, expected: set[str], target: str, event: str, actor: str, reason: str = "") -> dict[str, Any]:
    with _LOCK:
        state = _check_expiry(data_dir, _read(data_dir, campaign_id))
        if state["status"] not in expected:
            raise CampaignError(f"cannot {event.rsplit('.', 1)[-1]} campaign from {state['status']}")
        if target == "active" and state.get("emergency_stop"):
            raise CampaignError("campaign emergency stop is engaged")
        return _persist_transition(data_dir, state, status=target, event=event, actor=actor, reason=reason)


def approve_campaign(data_dir: str | Path, campaign_id: str, *, actor: str = "operator", reason: str = "") -> dict[str, Any]:
    return _transition(data_dir, campaign_id, expected={"draft"}, target="approved", event="campaign.approved", actor=actor, reason=reason)


def start_campaign(data_dir: str | Path, campaign_id: str, *, actor: str = "operator") -> dict[str, Any]:
    return _transition(data_dir, campaign_id, expected={"approved", "paused"}, target="active", event="campaign.started", actor=actor)


def pause_campaign(data_dir: str | Path, campaign_id: str, *, actor: str = "operator", reason: str = "") -> dict[str, Any]:
    return _transition(data_dir, campaign_id, expected={"active"}, target="paused", event="campaign.paused", actor=actor, reason=reason)


def stop_campaign(data_dir: str | Path, campaign_id: str, *, actor: str = "operator", reason: str = "emergency stop") -> dict[str, Any]:
    with _LOCK:
        state = _check_expiry(data_dir, _read(data_dir, campaign_id))
        if state["status"] in _TERMINAL:
            return state
        state["emergency_stop"] = True
        return _persist_transition(data_dir, state, status="stopped", event="campaign.emergency_stopped", actor=actor, reason=reason)


def complete_campaign(data_dir: str | Path, campaign_id: str, *, actor: str = "operator", reason: str = "") -> dict[str, Any]:
    return _transition(data_dir, campaign_id, expected={"active", "paused", "approved"}, target="completed", event="campaign.completed", actor=actor, reason=reason)


def propose_request(
    data_dir: str | Path,
    campaign_id: str,
    *,
    request_id: str,
    permission: str,
    estimated_cost_microusd: int = 0,
    human_confirmed: bool = False,
    actor: str = "operator",
) -> dict[str, Any]:
    """Record one supervised proposal; never execute or submit it."""
    with _LOCK:
        state = _load_active(data_dir, campaign_id)
        request_id = _safe_id(request_id, "request_id")
        permission = str(permission or "").strip()
        envelope = state["envelope"]
        if not human_confirmed:
            raise CampaignError("human_confirmed=true is required for every campaign proposal")
        if permission not in envelope["permissions"]:
            raise CampaignError("requested permission is outside the campaign envelope")
        if state["counters"]["proposals"] >= envelope["max_requests"]:
            raise CampaignError("campaign request limit reached")
        cost = _positive_int(estimated_cost_microusd, "estimated_cost_microusd", allow_zero=True)
        if state["counters"]["cost_microusd"] + cost > envelope["max_cost_microusd"]:
            raise CampaignError("campaign cost limit reached")
        if state["counters"]["active_requests"] >= envelope["max_concurrency"]:
            raise CampaignError("campaign concurrency limit reached")
        state["counters"]["proposals"] += 1
        state["counters"]["reserved_requests"] += 1
        state["counters"]["active_requests"] += 1
        state["counters"]["cost_microusd"] += cost
        state["updated_at"] = _now().isoformat().replace("+00:00", "Z")
        _atomic_json(_campaign_path(data_dir, campaign_id), state)
        _append_audit(data_dir, campaign_id, {
            "event": "request.proposed",
            "from_status": state["status"],
            "to_status": state["status"],
            "actor": actor,
            "request_id": request_id,
            "permission": permission,
            "estimated_cost_microusd": cost,
            "human_confirmed": True,
            "execution_submitted": False,
            "external_action": False,
        })
        return {
            "campaign_id": campaign_id,
            "request_id": request_id,
            "status": "proposed",
            "execution_submitted": False,
            "external_action": False,
            "counters": dict(state["counters"]),
        }


def release_request(data_dir: str | Path, campaign_id: str, *, request_id: str, actor: str = "operator") -> dict[str, Any]:
    """Close a supervised reservation without performing any external action."""
    with _LOCK:
        state = _load_active(data_dir, campaign_id)
        request_id = _safe_id(request_id, "request_id")
        if state["counters"]["active_requests"] < 1:
            raise CampaignError("campaign has no active request reservations")
        state["counters"]["active_requests"] -= 1
        state["updated_at"] = _now().isoformat().replace("+00:00", "Z")
        _atomic_json(_campaign_path(data_dir, campaign_id), state)
        _append_audit(data_dir, campaign_id, {
            "event": "request.released",
            "from_status": state["status"],
            "to_status": state["status"],
            "actor": actor,
            "request_id": request_id,
            "execution_submitted": False,
            "external_action": False,
        })
        return {"campaign_id": campaign_id, "request_id": request_id, "status": "released", "execution_submitted": False}


def audit_campaign(data_dir: str | Path, campaign_id: str) -> dict[str, Any]:
    with _LOCK:
        events = _audit(data_dir, campaign_id)
        return {"campaign_id": campaign_id, "events": events, "event_count": len(events), "integrity": "valid"}


__all__ = [
    "CampaignError",
    "approve_campaign",
    "audit_campaign",
    "complete_campaign",
    "create_campaign",
    "get_campaign",
    "list_campaigns",
    "pause_campaign",
    "propose_request",
    "release_request",
    "start_campaign",
    "stop_campaign",
]
