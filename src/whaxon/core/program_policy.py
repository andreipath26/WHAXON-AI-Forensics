"""Program policy loader, validator, resolver (docs/bounty-addon.md §26.1).

A per-program policy file gates every bounty operation. Without a valid
policy matching the target host, the add-on refuses. This is the outer
gate; core/scope.py remains the inner host-level gate.

Platform-agnostic: `platform_extras` is validated only for the named
platform; `reward_model` is a tagged union. v1 implements `grid` only.
"""
from __future__ import annotations

import hashlib
import json
from copy import deepcopy
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

PROGRAMS_DIR = "programs"
KNOWN_PLATFORMS = ("yeswehack", "hackerone", "bugcrowd", "intigriti", "immunefi", "other")
REWARD_TYPES = ("grid", "severity_table", "vrt_tier", "range", "impact_matrix")
V1_REWARD_TYPES = ("grid",)
POLICY_SCHEMA_VERSION = 2
DEFAULT_REVIEW_MAX_AGE_DAYS = 30
REQUIRED_AUDIT_COVERAGE = frozenset({
    "source_provenance", "scope", "restrictions", "activation", "human_approval",
})

_TOP_KEYS = {
    "slug", "platform", "program_url", "title", "organization",
    "program_type", "visibility", "last_reviewed", "last_update",
    "supported_languages", "identity", "account_access", "rate",
    "reward_model", "scope", "hunting_requirements", "tools",
    "ai_policy", "reporting", "bug_classes", "platform_extras",
    "population", "override_log",
    "policy_version", "source", "review", "audit", "suspension",
}


class PolicyError(RuntimeError):
    def __init__(self, message: str) -> None:
        self.message = message
        super().__init__(message)


@dataclass(frozen=True)
class ScopeEntry:
    scope: str
    type: str = "web"
    asset_value: str = "medium"

    def to_dict(self) -> dict:
        return {"scope": self.scope, "type": self.type, "asset_value": self.asset_value}


@dataclass(frozen=True)
class ProgramPolicy:
    slug: str
    platform: str
    data: dict
    in_scope: tuple[ScopeEntry, ...] = field(default_factory=tuple)

    def matches(self, host: str) -> bool:
        h = (host or "").strip().lower()
        if not h:
            return False
        for e in self.in_scope:
            s = e.scope.lower()
            if s.startswith("*."):
                if h.endswith(s[1:]) or h == s[2:]:
                    return True
            else:
                bare = s.split("://", 1)[-1].split("/", 1)[0]
                if h in (bare, s):
                    return True
        return False


def _program_path(data_dir: str | Path, slug: str) -> Path:
    return Path(data_dir) / PROGRAMS_DIR / f"{slug}.json"


def _fingerprint_payload(data: dict) -> dict:
    """Return policy content whose changes invalidate the last review."""
    payload = deepcopy(data)
    payload.pop("review", None)
    payload.pop("suspension", None)
    payload.pop("policy_version", None)
    # Audit coverage records how the policy was reviewed; it is not policy
    # meaning and must not invalidate the approval it records.
    payload.pop("audit", None)
    source = payload.get("source")
    if isinstance(source, dict):
        payload["source"] = {k: v for k, v in source.items() if k != "retrieved_at"}
    ai = payload.get("ai_policy")
    if isinstance(ai, dict):
        payload["ai_policy"] = {k: v for k, v in ai.items() if k not in {"activation"}}
    return payload


def policy_fingerprint(data: dict) -> str:
    """Hash policy meaning, excluding review and other non-semantic metadata."""
    encoded = json.dumps(_fingerprint_payload(data), sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def _parse_timestamp(value: object) -> datetime | None:
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        return None
    return parsed.replace(tzinfo=UTC) if parsed.tzinfo is None else parsed.astimezone(UTC)


def policy_status(
    policy: ProgramPolicy | dict, *, now: datetime | None = None,
    max_review_age_days: int = DEFAULT_REVIEW_MAX_AGE_DAYS,
) -> dict[str, object]:
    """Return the fail-closed activation/review state without mutating storage."""
    data = policy.data if isinstance(policy, ProgramPolicy) else policy
    data = policy.data if isinstance(policy, ProgramPolicy) else policy
    ai: dict[str, Any] = data["ai_policy"] if isinstance(data.get("ai_policy"), dict) else {}
    review: dict[str, Any] = data["review"] if isinstance(data.get("review"), dict) else {}
    audit: dict[str, Any] = data["audit"] if isinstance(data.get("audit"), dict) else {}
    activation = str(ai.get("activation") or "inactive")
    status: dict[str, object] = {
        "activation": activation,
        "policy_version": data.get("policy_version", 1),
        "effective": False,
        "state": "inactive",
        "reason": "policy is not activated",
    }
    if activation != "active":
        return status
    if review.get("status") != "approved":
        status.update(state="review_required", reason="human policy review is not approved")
        return status
    expected = str(review.get("reviewed_policy_fingerprint") or "")
    current = policy_fingerprint(data)
    if not expected or expected != current:
        status.update(state="suspended_changed", reason="policy content changed since approval")
        return status
    reviewed_at = _parse_timestamp(review.get("reviewed_at"))
    if reviewed_at is None:
        status.update(state="review_required", reason="approved policy has no valid review timestamp")
        return status
    try:
        age_days = int(max_review_age_days)
    except (TypeError, ValueError):
        age_days = DEFAULT_REVIEW_MAX_AGE_DAYS
    if age_days < 1:
        age_days = DEFAULT_REVIEW_MAX_AGE_DAYS
    current_time = now or datetime.now(UTC)
    if current_time.astimezone(UTC) - reviewed_at > timedelta(days=age_days):
        status.update(state="suspended_stale", reason=f"policy review is older than {age_days} days")
        return status
    coverage = audit.get("coverage")
    if audit.get("complete") is not True or not isinstance(coverage, list) or not REQUIRED_AUDIT_COVERAGE.issubset(coverage):
        status.update(state="audit_incomplete", reason="required policy audit coverage is incomplete")
        return status
    source = data.get("source")
    if not isinstance(source, dict) or not str(source.get("content_sha256") or ""):
        status.update(state="audit_incomplete", reason="approved policy has no source provenance digest")
        return status
    status.update(effective=True, state="approved", reason="approved policy is current and fully audited")
    return status


def review_policy(
    data_dir: str | Path, slug: str, *, reviewer: str,
    source_sha256: str | None = None, expected_version: int | None = None,
    now: datetime | None = None,
) -> ProgramPolicy:
    """Approve the exact current policy content and activate it for gated use."""
    reviewer = (reviewer or "").strip()
    if not reviewer:
        raise PolicyError("human reviewer is required")
    policy = load_policy(data_dir, slug)
    data = deepcopy(policy.data)
    version = int(data.get("policy_version", 1))
    if expected_version is not None and version != expected_version:
        raise PolicyError(f"policy version mismatch: expected {expected_version}, found {version}")
    source: dict[str, Any] = data["source"] if isinstance(data.get("source"), dict) else {}
    actual_source = str(source.get("content_sha256") or "")
    if source_sha256 is not None and source_sha256 != actual_source:
        raise PolicyError("source digest does not match the saved policy provenance")
    reviewed_at = (now or datetime.now(UTC)).astimezone(UTC).isoformat(timespec="seconds")
    data["audit"] = {
        "schema_version": 1,
        "complete": True,
        "coverage": sorted(REQUIRED_AUDIT_COVERAGE),
        "reviewed_at": reviewed_at,
        "reviewed_by": reviewer,
    }
    ai = dict(data.get("ai_policy") or {})
    ai.update({"activation": "active", "execution_enabled": False, "allow_auto_mode": False, "require_human_confirm": True})
    data["ai_policy"] = ai
    data["review"] = {
        "status": "approved",
        "reviewed_at": reviewed_at,
        "reviewed_by": reviewer,
        "reviewed_policy_version": version,
        "reviewed_policy_fingerprint": policy_fingerprint(data),
        "source_content_sha256": actual_source or None,
    }
    return save_policy(data_dir, data)


def suspend_policy_if_stale(
    data_dir: str | Path, slug: str, *, now: datetime | None = None,
) -> ProgramPolicy:
    """Persist a non-operational suspension when an active approval is stale or changed."""
    policy = load_policy(data_dir, slug)
    state = policy_status(policy, now=now)
    if state["state"] not in {"suspended_changed", "suspended_stale", "audit_incomplete", "review_required"}:
        return policy
    data = deepcopy(policy.data)
    ai = dict(data.get("ai_policy") or {})
    ai["activation"] = "suspended_requires_review"
    ai["execution_enabled"] = False
    ai["allow_auto_mode"] = False
    ai["require_human_confirm"] = True
    data["ai_policy"] = ai
    data["suspension"] = {"state": state["state"], "reason": state["reason"], "at": (now or datetime.now(UTC)).astimezone(UTC).isoformat(timespec="seconds")}
    # Keep the suspension marker auditable without changing the reviewed content hash.
    return save_policy(data_dir, data)


def _parse_scopes(raw) -> tuple[ScopeEntry, ...]:
    out = []
    for item in raw or []:
        if isinstance(item, str):
            out.append(ScopeEntry(scope=item))
        elif isinstance(item, dict) and item.get("scope"):
            out.append(ScopeEntry(
                scope=str(item["scope"]),
                type=str(item.get("type") or "web"),
                asset_value=str(item.get("asset_value") or "medium"),
            ))
        else:
            raise PolicyError(f"scope.in_scope entry malformed: {item!r}")
    return tuple(out)


def load_policy(data_dir: str | Path, slug: str) -> ProgramPolicy:
    path = _program_path(data_dir, slug)
    if not path.exists():
        raise PolicyError(f"policy file missing: {path}")
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (ValueError, OSError) as e:
        raise PolicyError(f"policy file malformed ({path}): {e}") from e
    return validate_policy(data, source=str(path))


def validate_policy(
    data: dict, source: str = "<inline>", *, strict_v1: bool = True,
) -> ProgramPolicy:
    if not isinstance(data, dict):
        raise PolicyError(f"policy is not an object ({source})")
    unknown = set(data) - _TOP_KEYS
    if unknown:
        raise PolicyError(f"unknown policy key(s) {sorted(unknown)} ({source})")

    platform = str(data.get("platform") or "").strip().lower()
    if platform not in KNOWN_PLATFORMS:
        raise PolicyError(f"unknown platform '{platform}' ({source})")

    slug = str(data.get("slug") or "").strip()
    if not slug or "/" in slug or "\\" in slug or ".." in slug:
        raise PolicyError(f"missing or invalid slug ({source})")
    version = data.get("policy_version", 1)
    if isinstance(version, bool) or not isinstance(version, int) or version < 1:
        raise PolicyError(f"policy_version must be a positive integer ({source})")
    for key in ("source", "review", "audit"):
        if key in data and not isinstance(data[key], dict):
            raise PolicyError(f"{key} must be an object ({source})")

    tools = data.get("tools") or {}
    if not isinstance(tools, dict) or not tools.get("mode"):
        raise PolicyError(f"missing tools.mode ({source})")

    scope = data.get("scope") or {}
    raw_in = scope.get("in_scope") if isinstance(scope, dict) else None
    if not raw_in:
        raise PolicyError(f"empty scope.in_scope ({source})")
    in_scope = _parse_scopes(raw_in)

    rm = data.get("reward_model") or {}
    rtype = str(rm.get("type") or "").strip().lower()
    if rtype not in REWARD_TYPES:
        raise PolicyError(f"unknown reward_model.type '{rtype}' ({source})")
    if strict_v1 and rtype not in V1_REWARD_TYPES:
        raise PolicyError(
            f"reward_model.type '{rtype}' is not implemented in v1 "
            f"(v1 implements: {', '.join(V1_REWARD_TYPES)}) ({source})"
        )

    return ProgramPolicy(slug=slug, platform=platform, data=data, in_scope=in_scope)


def save_policy(
    data_dir: str | Path, data: dict, *, strict_v1: bool = True,
) -> ProgramPolicy:
    """Validate and persist a program policy JSON file under data/programs/<slug>.json."""
    policy = validate_policy(data, source="<save>", strict_v1=strict_v1)
    path = _program_path(data_dir, policy.slug)
    if path.exists():
        try:
            old = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(old, dict):
                old_version = int(old.get("policy_version", 1))
                approved_exact = (
                    isinstance(policy.data.get("review"), dict)
                    and policy.data["review"].get("status") == "approved"
                    and policy.data["review"].get("reviewed_policy_fingerprint") == policy_fingerprint(policy.data)
                )
                if policy_fingerprint(old) != policy_fingerprint(policy.data) and not approved_exact:
                    updated = deepcopy(policy.data)
                    updated["policy_version"] = old_version + 1
                    review = updated.get("review")
                    if isinstance(review, dict) and review.get("reviewed_policy_fingerprint") != policy_fingerprint(updated):
                        review["status"] = "pending"
                    policy = validate_policy(updated, source="<save>", strict_v1=strict_v1)
        except (OSError, ValueError, TypeError):
            pass
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(policy.data, indent=2), encoding="utf-8")
    return policy


def list_policies(data_dir: str | Path) -> list[dict]:
    """List all persisted program policies with activation and scope summaries."""
    d = Path(data_dir) / PROGRAMS_DIR
    if not d.exists():
        return []
    out: list[dict] = []
    for f in sorted(d.glob("*.json")):
        try:
            p = load_policy(data_dir, f.stem)
            ai_policy = p.data.get("ai_policy") or {}
            out.append({
                "slug": p.slug,
                "platform": p.platform,
                "title": p.data.get("title") or p.slug,
                "program_url": p.data.get("program_url") or "",
                "in_scope_count": len(p.in_scope),
                "in_scope": [s.to_dict() for s in p.in_scope],
                "tools": p.data.get("tools") or {},
                "activation": ai_policy.get("activation", "inactive"),
                "active": ai_policy.get("activation") == "active",
                "policy_version": p.data.get("policy_version", 1),
                "review": (p.data.get("review") or {}).get("status", "required"),
                "state": policy_status(p)["state"],
                "effective": policy_status(p)["effective"],
                "valid": True,
            })
        except PolicyError as exc:
            out.append({
                "slug": f.stem,
                "valid": False,
                "error": exc.message,
                "active": False,
            })
    return out


def set_policy_activation(
    data_dir: str | Path, slug: str, *, active: bool,
) -> ProgramPolicy:
    """Explicitly activate or deactivate a persisted program policy (never enables auto execution)."""
    policy = load_policy(data_dir, slug)
    updated = dict(policy.data)
    ai_policy = dict(updated.get("ai_policy") or {})
    ai_policy["activation"] = "active" if active else "disabled_until_program_approval"
    # Human-in-the-loop remains mandatory even after program activation.
    ai_policy["execution_enabled"] = False
    ai_policy["allow_auto_mode"] = False
    ai_policy["require_human_confirm"] = True
    updated["ai_policy"] = ai_policy
    return save_policy(data_dir, updated)


def compute_payout_estimate(
    policy: ProgramPolicy, target: str, severity: str,
) -> dict:
    """Estimate potential bounty payout from policy reward_model and matched asset_value."""
    sev = (severity or "").strip().lower()
    host = (target or "").strip().lower().split("://", 1)[-1].split("/", 1)[0]
    asset_value = "medium"
    for entry in policy.in_scope:
        s = entry.scope.lower()
        if (s.startswith("*.") and (host.endswith(s[1:]) or host == s[2:])) or host == s.split("://", 1)[-1].split("/", 1)[0]:
            asset_value = entry.asset_value
            break
    rm = policy.data.get("reward_model") or {}
    currency = rm.get("currency") or "EUR"
    amount = None
    if rm.get("type") == "grid":
        for row in rm.get("grid") or []:
            if str(row.get("asset_value") or "").lower() == asset_value.lower():
                amount = row.get(sev)
                break
    return {
        "slug": policy.slug,
        "asset_value": asset_value,
        "severity": sev,
        "currency": currency,
        "estimated_amount": amount,
        "max_reward": rm.get("max_reward"),
    }


def resolve_for_host(data_dir: str | Path, host: str) -> ProgramPolicy | None:
    d = Path(data_dir) / PROGRAMS_DIR
    if not d.exists():
        return None
    matches = []
    for f in sorted(d.glob("*.json")):
        try:
            p = load_policy(data_dir, f.stem)
        except PolicyError:
            continue
        if p.matches(host):
            matches.append(p)
    if len(matches) > 1:
        raise PolicyError(f"multiple policies match {host}: {[m.slug for m in matches]}")
    if not matches:
        return None
    selected = matches[0]
    state = policy_status(selected)
    if not state["effective"]:
        raise PolicyError(f"policy '{selected.slug}' is not operational: {state['reason']}")
    return selected
