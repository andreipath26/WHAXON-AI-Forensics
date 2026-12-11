"""Submission-ready bug-bounty report generator with redaction & override cross-check (§26.4).

Supports ``yeswehack``, ``hackerone``, ``bugcrowd``, ``md``, and ``json`` formats.
Applies deterministic credential/token/cookie/PII redaction on submission
formats and refuses submission-ready output when unacknowledged overrides exist
in ``<slug>.overrides.log`` unless ``force_submit=True`` is explicitly passed.
"""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from whaxon.core.bounty.override_log import overrides_for_session, record_override
from whaxon.core.program_policy import PolicyError, load_policy

SUBMISSION_FORMATS = ("yeswehack", "hackerone", "bugcrowd")
INTERNAL_FORMATS = ("md", "json")
ALL_REPORT_FORMATS = (*SUBMISSION_FORMATS, *INTERNAL_FORMATS)

_BEARER_RE = re.compile(r"(Bearer\s+)[A-Za-z0-9._~+/=-]{8,}", re.IGNORECASE)
_JWT_RE = re.compile(r"\beyJ[A-Za-z0-9_-]{6,}\.[A-Za-z0-9_-]{6,}\.[A-Za-z0-9_-]{4,}\b")
_COOKIE_HEADER_RE = re.compile(r"(?im)^((?:set-)?cookie|authorization|x-api-key)\s*:\s*.+$")
_API_KEY_RE = re.compile(
    r"(?i)\b(api[_-]?key|token|secret|password|passwd|session_id)\s*[:=]\s*['\"]?([A-Za-z0-9._~+/=-]{6,})['\"]?"
)


class BountyReportError(PolicyError):
    """Raised when a bounty report cannot be generated or fails compliance checks."""


def redact_text(text: str, *, out_of_scope_hosts: list[str] | None = None) -> str:
    """Redact tokens, JWTs, cookies, auth headers, and out-of-scope hostnames."""
    if not text:
        return ""
    redacted = _BEARER_RE.sub(r"\1[REDACTED]", text)
    redacted = _JWT_RE.sub("[REDACTED_JWT]", redacted)
    redacted = _COOKIE_HEADER_RE.sub(
        lambda m: f"{m.group(1)}: [REDACTED]", redacted,
    )
    redacted = _API_KEY_RE.sub(r"\1=[REDACTED]", redacted)
    for host in out_of_scope_hosts or []:
        cleaned = (host or "").strip()
        if cleaned and "." in cleaned and not cleaned.startswith("All "):
            redacted = re.sub(
                re.escape(cleaned), "[REDACTED_OOS_HOST]", redacted, flags=re.IGNORECASE,
            )
    return redacted


def _collect_tools_used(finding: dict[str, Any]) -> set[str]:
    tools: set[str] = set()
    src = finding.get("source")
    if isinstance(src, str) and src.strip():
        tools.add(src.strip())
    data = finding.get("data")
    if isinstance(data, dict):
        t = data.get("tool") or data.get("tool_id")
        if isinstance(t, str) and t.strip():
            tools.add(t.strip())
    return tools


def generate_bounty_report(
    data_dir: str | Path,
    *,
    slug: str,
    finding: dict[str, Any],
    fmt: str = "yeswehack",
    session_id: str | None = None,
    force_submit: bool = False,
    operator: str | None = None,
) -> dict[str, Any]:
    """Generate a redacted, override-checked bug-bounty report."""
    normalized_fmt = (fmt or "").strip().lower()
    if normalized_fmt not in ALL_REPORT_FORMATS:
        raise BountyReportError(
            f"unsupported report format {fmt!r}; expected one of {', '.join(ALL_REPORT_FORMATS)}"
        )

    policy = load_policy(data_dir, slug)
    tools_used = _collect_tools_used(finding)
    overrides = overrides_for_session(
        data_dir,
        slug,
        session_id=session_id,
        tools_used=tools_used or None,
    )

    warning_banner: str | None = None
    if normalized_fmt in SUBMISSION_FORMATS and overrides:
        if not force_submit:
            names = ", ".join(
                f"{o.get('kind')}({o.get('tool') or o.get('flag') or o.get('reason')})"
                for o in overrides
            )
            raise BountyReportError(
                f"submission report refused: {len(overrides)} policy override(s) recorded [{names}]. "
                "Pass force_submit=True (--force-submit) to acknowledge and generate with a warning banner."
            )
        record_override(
            data_dir,
            slug=slug,
            kind="force_submit",
            reason=f"operator forced submission report despite {len(overrides)} prior override(s)",
            operator=operator,
            session_id=session_id,
        )
        warning_banner = (
            f"WARNING: Generated with --force-submit; {len(overrides)} policy override(s) "
            "were recorded in the program override log."
        )

    kind = str(finding.get("kind") or "finding")
    severity = str(finding.get("severity") or "medium").upper()
    raw_line = str(finding.get("raw_line") or "")
    impact = str(finding.get("impact") or raw_line or "Unauthorized access or state transition observed.")
    remediation = str(
        finding.get("remediation")
        or "Enforce server-side authorization and state precondition checks for every request."
    )
    raw_data = finding.get("data")
    data: dict[str, Any] = dict(raw_data) if isinstance(raw_data, dict) else {}
    evidence_json = json.dumps(data, indent=2, sort_keys=True, ensure_ascii=False)

    oos_hosts = [
        str(x) for x in ((policy.data.get("scope") or {}).get("out_of_scope") or [])
        if isinstance(x, str)
    ]
    if normalized_fmt in SUBMISSION_FORMATS:
        raw_line = redact_text(raw_line, out_of_scope_hosts=oos_hosts)
        impact = redact_text(impact, out_of_scope_hosts=oos_hosts)
        remediation = redact_text(remediation, out_of_scope_hosts=oos_hosts)
        evidence_json = redact_text(evidence_json, out_of_scope_hosts=oos_hosts)

    title = f"[{severity}] {kind.replace('_', ' ').title()} on {policy.data.get('title') or policy.slug}"
    description_text = raw_line or f"Observed {kind} during scoped assessment."
    endpoint_label = data.get("logical_key") or data.get("target") or "in-scope endpoint"
    exploit_text = f"Reproduced via {finding.get('source') or 'bounty-analysis'} on {endpoint_label}."
    repro_steps: list[str] = [
        "1. Authenticate under the authorized test accounts within program scope.",
        f"2. Replay the target operation ({data.get('logical_key') or raw_line or kind}).",
        "3. Observe the authorization or invariant violation in the attached proof.",
    ]
    sections: dict[str, Any] = {
        "title": title,
        "program_slug": policy.slug,
        "platform": policy.platform,
        "format": normalized_fmt,
        "severity": severity.lower(),
        "description": description_text,
        "exploit": exploit_text,
        "impact": impact,
        "remediation": remediation,
        "proof": evidence_json,
        "repro_steps": repro_steps,
        "warning_banner": warning_banner,
        "overrides_count": len(overrides),
        "redacted": normalized_fmt in SUBMISSION_FORMATS,
    }

    md_lines: list[str] = [f"# {title}", ""]
    if warning_banner:
        md_lines.extend([f"> **{warning_banner}**", ""])
    md_lines.extend([
        f"- **Program:** `{policy.slug}` ({policy.platform})",
        f"- **Severity:** `{severity}`",
        "",
        "## Description",
        description_text,
        "",
        "## Exploit / Reproduction Steps",
        exploit_text,
        "",
        *repro_steps,
        "",
        "## Impact",
        impact,
        "",
        "## Proof",
        "```json",
        evidence_json,
        "```",
        "",
        "## Remediation",
        remediation,
        "",
    ])

    return {
        "report": sections,
        "markdown": "\n".join(md_lines),
        "json": json.dumps(sections, indent=2, sort_keys=True, ensure_ascii=False),
    }
