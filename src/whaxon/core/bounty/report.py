"""Submission-ready bug-bounty report generator with redaction & override cross-check (§26.4).

Supports ``yeswehack``, ``hackerone``, ``bugcrowd``, ``md``, and ``json`` formats.
Applies deterministic credential/token/cookie/PII redaction on submission
formats and refuses submission-ready output when unacknowledged overrides exist
in ``<slug>.overrides.log`` unless ``force_submit=True`` is explicitly passed.
"""
from __future__ import annotations

import json
import re
import shlex
from datetime import datetime
from pathlib import Path
from typing import Any

from whaxon.core.bounty.override_log import overrides_for_session, record_override
from whaxon.core.program_policy import (
    PROGRAMS_DIR,
    PolicyError,
    compute_payout_estimate,
    load_policy,
)

SUBMISSION_FORMATS = ("yeswehack", "hackerone", "bugcrowd")
INTERNAL_FORMATS = ("md", "json")
ALL_REPORT_FORMATS = (*SUBMISSION_FORMATS, *INTERNAL_FORMATS)

_BEARER_RE = re.compile(r"(Bearer\s+)[A-Za-z0-9._~+/=-]{8,}", re.IGNORECASE)
_BASIC_RE = re.compile(r"(Basic\s+)[A-Za-z0-9+/=]{8,}", re.IGNORECASE)
_JWT_RE = re.compile(r"\beyJ[A-Za-z0-9_-]{6,}\.[A-Za-z0-9_-]{6,}\.[A-Za-z0-9_-]{4,}\b")
_COOKIE_HEADER_RE = re.compile(
    r"(?im)^((?:set-)?cookie|authorization|proxy-authorization|x-api-key|x-auth-token)\s*:\s*.+$"
)
_API_KEY_RE = re.compile(
    r"(?i)\b(api[_-]?key|token|access_token|refresh_token|secret|password|passwd|session_id)\s*[:=]\s*['\"]?([A-Za-z0-9._~+/=-]{6,})['\"]?"
)
_PROVIDER_KEY_RE = re.compile(
    r"\b(?:AKIA[0-9A-Z]{16}|gh[pousr]_[A-Za-z0-9_]{20,}|sk_(?:live|test)_[A-Za-z0-9]{16,}|xox[baprs]-[A-Za-z0-9-]{10,})\b"
)
_QUERY_SECRET_RE = re.compile(
    r"([?&](?:token|access_token|refresh_token|sig|signature|code|api_key|apikey|secret|auth)=)[^&\s\"'<>]+",
    re.IGNORECASE,
)
_PRIVATE_IP_RE = re.compile(
    r"\b(?:10\.\d{1,3}\.\d{1,3}\.\d{1,3}|192\.168\.\d{1,3}\.\d{1,3}|172\.(?:1[6-9]|2\d|3[01])\.\d{1,3}\.\d{1,3})\b"
)
_EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")

_SENSITIVE_JSON_KEYS = frozenset({
    "cookie", "cookies", "set-cookie", "authorization", "proxy-authorization",
    "x-api-key", "x-auth-token", "token", "access_token", "refresh_token",
    "secret", "password", "passwd", "api_key", "session_id",
})

_CWE_CVSS_MAP: dict[str, dict[str, Any]] = {
    "cross_owner_read": {
        "cwe": "CWE-639",
        "cvss_vector": "CVSS:3.1/AV:N/AC:L/PR:L/UI:N/S:U/C:H/I:N/A:N",
        "cvss_score": 6.5,
    },
    "cross_owner_write": {
        "cwe": "CWE-639",
        "cvss_vector": "CVSS:3.1/AV:N/AC:L/PR:L/UI:N/S:U/C:N/I:H/A:L",
        "cvss_score": 7.1,
    },
    "unauthenticated_success": {
        "cwe": "CWE-306",
        "cvss_vector": "CVSS:3.1/AV:N/AC:L/PR:N/UI:N/S:U/C:H/I:L/A:N",
        "cvss_score": 8.2,
    },
    "lower_privilege_success": {
        "cwe": "CWE-269",
        "cvss_vector": "CVSS:3.1/AV:N/AC:L/PR:L/UI:N/S:U/C:H/I:H/A:N",
        "cvss_score": 8.1,
    },
    "invariant_violation": {
        "cwe": "CWE-840",
        "cvss_vector": "CVSS:3.1/AV:N/AC:L/PR:L/UI:N/S:U/C:N/I:H/A:N",
        "cvss_score": 6.5,
    },
    "terminal_reentry": {
        "cwe": "CWE-613",
        "cvss_vector": "CVSS:3.1/AV:N/AC:L/PR:L/UI:N/S:U/C:H/I:L/A:N",
        "cvss_score": 7.1,
    },
    "precondition_missing": {
        "cwe": "CWE-841",
        "cvss_vector": "CVSS:3.1/AV:N/AC:L/PR:L/UI:N/S:U/C:N/I:H/A:N",
        "cvss_score": 6.5,
    },
    "entry_point_unexpected": {
        "cwe": "CWE-841",
        "cvss_vector": "CVSS:3.1/AV:N/AC:L/PR:N/UI:N/S:U/C:N/I:L/A:N",
        "cvss_score": 5.3,
    },
    "role_mismatch": {
        "cwe": "CWE-862",
        "cvss_vector": "CVSS:3.1/AV:N/AC:L/PR:L/UI:N/S:U/C:H/I:L/A:N",
        "cvss_score": 7.1,
    },
    "csrf_or_state_reuse": {
        "cwe": "CWE-352",
        "cvss_vector": "CVSS:3.1/AV:N/AC:L/PR:N/UI:R/S:U/C:N/I:H/A:N",
        "cvss_score": 6.5,
    },
}


class BountyReportError(PolicyError):
    """Raised when a bounty report cannot be generated or fails compliance checks."""


def redact_text(text: str, *, out_of_scope_hosts: list[str] | None = None) -> str:
    """Redact tokens, JWTs, cookies, auth headers, PII, private IPs, and OOS hosts."""
    if not text:
        return ""
    redacted = _BEARER_RE.sub(r"\1[REDACTED]", text)
    redacted = _BASIC_RE.sub(r"\1[REDACTED]", redacted)
    redacted = _JWT_RE.sub("[REDACTED_JWT]", redacted)
    redacted = _PROVIDER_KEY_RE.sub("[REDACTED_PROVIDER_KEY]", redacted)
    redacted = _COOKIE_HEADER_RE.sub(
        lambda m: f"{m.group(1)}: [REDACTED]", redacted,
    )
    redacted = _API_KEY_RE.sub(r"\1=[REDACTED]", redacted)
    redacted = _QUERY_SECRET_RE.sub(r"\1[REDACTED]", redacted)
    redacted = _PRIVATE_IP_RE.sub("[REDACTED_INTERNAL_IP]", redacted)
    redacted = _EMAIL_RE.sub("[REDACTED_EMAIL]", redacted)
    for host in out_of_scope_hosts or []:
        cleaned = (host or "").strip()
        if cleaned and "." in cleaned and not cleaned.startswith("All "):
            redacted = re.sub(
                re.escape(cleaned), "[REDACTED_OOS_HOST]", redacted, flags=re.IGNORECASE,
            )
    return redacted


def redact_data(obj: Any, *, out_of_scope_hosts: list[str] | None = None) -> Any:
    """Recursively redact structured JSON objects (including HAR header/cookie arrays)."""
    if isinstance(obj, str):
        return redact_text(obj, out_of_scope_hosts=out_of_scope_hosts)
    if isinstance(obj, list):
        out: list[Any] = []
        for item in obj:
            if isinstance(item, dict) and "name" in item and "value" in item:
                name_lc = str(item.get("name") or "").strip().lower()
                if name_lc in _SENSITIVE_JSON_KEYS:
                    cleaned = dict(item)
                    cleaned["value"] = "[REDACTED]"
                    out.append(cleaned)
                    continue
            out.append(redact_data(item, out_of_scope_hosts=out_of_scope_hosts))
        return out
    if isinstance(obj, dict):
        result: dict[str, Any] = {}
        for k, v in obj.items():
            if str(k).strip().lower() in _SENSITIVE_JSON_KEYS:
                result[k] = "[REDACTED]"
            else:
                result[k] = redact_data(v, out_of_scope_hosts=out_of_scope_hosts)
        return result
    return obj


def _known_findings_path(data_dir: str | Path, slug: str) -> Path:
    return Path(data_dir) / PROGRAMS_DIR / f"{slug}.known_findings.json"


def list_known_findings(data_dir: str | Path, slug: str) -> list[dict[str, Any]]:
    path = _known_findings_path(data_dir, slug)
    if not path.exists():
        return []
    raw = json.loads(path.read_text(encoding="utf-8"))
    return raw if isinstance(raw, list) else []


def _finding_fingerprint(finding: dict[str, Any]) -> str:
    kind = str(finding.get("kind") or "finding").strip().lower()
    raw_data = finding.get("data")
    data: dict[str, Any] = raw_data if isinstance(raw_data, dict) else {}
    endpoint = str(
        data.get("logical_key")
        or data.get("node")
        or data.get("target")
        or finding.get("raw_line")
        or ""
    ).strip().lower()
    return f"{kind}::{endpoint}"


def check_duplicate_finding(
    data_dir: str | Path, *, slug: str, finding: dict[str, Any],
) -> dict[str, Any] | None:
    fp = _finding_fingerprint(finding)
    for item in list_known_findings(data_dir, slug):
        if item.get("fingerprint") == fp:
            return item
    return None


def record_known_finding(
    data_dir: str | Path, *, slug: str, finding: dict[str, Any], status: str = "submitted",
) -> dict[str, Any]:
    path = _known_findings_path(data_dir, slug)
    path.parent.mkdir(parents=True, exist_ok=True)
    items = list_known_findings(data_dir, slug)
    entry = {
        "fingerprint": _finding_fingerprint(finding),
        "kind": str(finding.get("kind") or "finding"),
        "severity": str(finding.get("severity") or "medium").lower(),
        "status": status,
        "recorded_at": datetime.now().astimezone().isoformat(timespec="seconds"),
    }
    if not any(i.get("fingerprint") == entry["fingerprint"] for i in items):
        items.append(entry)
        path.write_text(json.dumps(items, indent=2), encoding="utf-8")
    return entry


def _build_curl_poc(data: dict[str, Any], *, redact: bool, oos_hosts: list[str]) -> str | None:
    raw_ev = data.get("evidence")
    ev: dict[str, Any] = raw_ev if isinstance(raw_ev, dict) else {}
    raw_b = ev.get("b")
    b_info: dict[str, Any] = raw_b if isinstance(raw_b, dict) else {}
    url = str(b_info.get("url") or data.get("url") or data.get("target") or "").strip()
    if not url:
        return None
    method = str(b_info.get("method") or data.get("method") or "GET").upper()
    if redact:
        url = redact_text(url, out_of_scope_hosts=oos_hosts)
    parts = ["curl", "-i", "-X", shlex.quote(method), shlex.quote(url), "-H", shlex.quote("Authorization: Bearer [REDACTED]")]
    return " ".join(parts)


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
    check_duplicates: bool = True,
    record_submission: bool = False,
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

    dup_match = check_duplicate_finding(data_dir, slug=slug, finding=finding) if check_duplicates else None
    duplicate_warning = (
        f"Possible duplicate of previously recorded finding ({dup_match['fingerprint']} on {dup_match.get('recorded_at')})."
        if dup_match
        else None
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

    oos_hosts = [
        str(x) for x in ((policy.data.get("scope") or {}).get("out_of_scope") or [])
        if isinstance(x, str)
    ]
    is_submission = normalized_fmt in SUBMISSION_FORMATS
    if is_submission:
        raw_line = redact_text(raw_line, out_of_scope_hosts=oos_hosts)
        impact = redact_text(impact, out_of_scope_hosts=oos_hosts)
        remediation = redact_text(remediation, out_of_scope_hosts=oos_hosts)
        data = redact_data(data, out_of_scope_hosts=oos_hosts)
    evidence_json = json.dumps(data, indent=2, sort_keys=True, ensure_ascii=False)
    if is_submission:
        evidence_json = redact_text(evidence_json, out_of_scope_hosts=oos_hosts)

    cwe_cvss = _CWE_CVSS_MAP.get(kind.lower(), {
        "cwe": "CWE-284",
        "cvss_vector": "CVSS:3.1/AV:N/AC:L/PR:L/UI:N/S:U/C:L/I:L/A:N",
        "cvss_score": 5.4,
    })
    raw_ev_obj = data.get("evidence")
    ev_obj: dict[str, Any] = raw_ev_obj if isinstance(raw_ev_obj, dict) else {}
    raw_ev_b = ev_obj.get("b")
    ev_b: dict[str, Any] = raw_ev_b if isinstance(raw_ev_b, dict) else {}
    payout_target = str(
        ev_b.get("url")
        or data.get("target")
        or (policy.in_scope[0].scope if policy.in_scope else policy.slug)
    )
    payout_est = compute_payout_estimate(policy, payout_target, severity.lower())
    curl_poc = _build_curl_poc(data, redact=is_submission, oos_hosts=oos_hosts)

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
        "cwe": cwe_cvss["cwe"],
        "cvss_vector": cwe_cvss["cvss_vector"],
        "cvss_score": cwe_cvss["cvss_score"],
        "payout_estimate": payout_est,
        "curl_poc": curl_poc,
        "duplicate_warning": duplicate_warning,
        "description": description_text,
        "exploit": exploit_text,
        "impact": impact,
        "remediation": remediation,
        "proof": evidence_json,
        "repro_steps": repro_steps,
        "warning_banner": warning_banner,
        "overrides_count": len(overrides),
        "redacted": is_submission,
    }

    md_lines: list[str] = [f"# {title}", ""]
    if warning_banner:
        md_lines.extend([f"> **{warning_banner}**", ""])
    if duplicate_warning:
        md_lines.extend([f"> **DUPLICATE CHECK:** {duplicate_warning}", ""])
    md_lines.extend([
        f"- **Program:** `{policy.slug}` ({policy.platform})",
        f"- **Severity:** `{severity}` (`{cwe_cvss['cwe']}` · `{cwe_cvss['cvss_vector']}` · Score `{cwe_cvss['cvss_score']}`)",
    ])
    if payout_est.get("estimated_amount") is not None:
        md_lines.append(
            f"- **Estimated Payout:** `{payout_est['estimated_amount']} {payout_est.get('currency', '')}`"
        )
    md_lines.extend([
        "",
        "## Description",
        description_text,
        "",
        "## Exploit / Reproduction Steps",
        exploit_text,
        "",
        *repro_steps,
    ])
    if curl_poc:
        md_lines.extend(["", "```bash", curl_poc, "```"])
    md_lines.extend([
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

    if record_submission:
        record_known_finding(data_dir, slug=slug, finding=finding, status="submitted")

    return {
        "report": sections,
        "markdown": "\n".join(md_lines),
        "json": json.dumps(sections, indent=2, sort_keys=True, ensure_ascii=False),
    }


def generate_bounty_bundle_report(
    data_dir: str | Path,
    *,
    slug: str,
    findings: list[dict[str, Any]],
    title: str | None = None,
    fmt: str = "yeswehack",
    session_id: str | None = None,
    force_submit: bool = False,
    operator: str | None = None,
) -> dict[str, Any]:
    """Bundle multiple related findings into a single chained submission report."""
    if not findings:
        raise BountyReportError("bundle report requires at least one finding")
    reports = [
        generate_bounty_report(
            data_dir,
            slug=slug,
            finding=f,
            fmt=fmt,
            session_id=session_id,
            force_submit=force_submit,
            operator=operator,
            check_duplicates=False,
        )
        for f in findings
    ]
    bundle_title = title or f"Chained Findings Report ({len(reports)} issues) on {slug}"
    md_parts = [f"# {bundle_title}", ""]
    for idx, item in enumerate(reports, 1):
        md_parts.append(f"---\n\n## Chain Step {idx}\n")
        md_parts.append(item["markdown"])
    bundle_data = {
        "title": bundle_title,
        "program_slug": slug,
        "format": fmt,
        "count": len(reports),
        "items": [r["report"] for r in reports],
    }
    return {
        "bundle": bundle_data,
        "markdown": "\n".join(md_parts),
        "json": json.dumps(bundle_data, indent=2, sort_keys=True, ensure_ascii=False),
    }
