"""Program policy loader, validator, resolver (docs/bounty-addon.md §26.1).

A per-program policy file gates every bounty operation. Without a valid
policy matching the target host, the add-on refuses. This is the outer
gate; core/scope.py remains the inner host-level gate.

Platform-agnostic: `platform_extras` is validated only for the named
platform; `reward_model` is a tagged union. v1 implements `grid` only.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

PROGRAMS_DIR = "programs"
KNOWN_PLATFORMS = ("yeswehack", "hackerone", "bugcrowd", "intigriti", "immunefi", "other")
REWARD_TYPES = ("grid", "severity_table", "vrt_tier", "range", "impact_matrix")
V1_REWARD_TYPES = ("grid",)

_TOP_KEYS = {
    "slug", "platform", "program_url", "title", "organization",
    "program_type", "visibility", "last_reviewed", "last_update",
    "supported_languages", "identity", "account_access", "rate",
    "reward_model", "scope", "hunting_requirements", "tools",
    "ai_policy", "reporting", "bug_classes", "platform_extras",
    "population", "override_log",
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
    return matches[0] if matches else None
