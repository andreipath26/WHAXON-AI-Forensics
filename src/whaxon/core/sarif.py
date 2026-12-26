"""Bounded SARIF 2.1.0 import and normalization for external scanner results.

This parser does not verify results. It preserves tool/rule provenance and
normalizes only safe, relative source locations. Imported findings remain
observations until WHAXON's own verification workflow accepts them.
"""
from __future__ import annotations

import hashlib
import json
import re
from pathlib import PurePosixPath
from urllib.parse import unquote, urlsplit

from .findings import Finding

MAX_SARIF_BYTES = 32 * 1024 * 1024
MAX_SARIF_RESULTS = 100_000
MAX_TEXT = 4_000
_SEVERITIES = {"critical", "high", "medium", "low", "info"}
_SECRET_PATTERNS = (
    re.compile(r"(?i)(authorization\s*[:=]\s*(?:bearer\s+)?)[^\s,;]+"),
    re.compile(r"(?i)((?:api[_-]?key|token|password|secret)\s*[:=]\s*)[^\s,;]+"),
    re.compile(r"(?i)(https?://[^:/\s]+:)[^@/\s]+@"),
)


def _redact(value: str) -> str:
    cleaned = value[:MAX_TEXT]
    for pattern in _SECRET_PATTERNS:
        cleaned = pattern.sub(r"\1[REDACTED]", cleaned)
    return cleaned


def _mapping(value, *, where: str) -> dict:
    if value is None:
        return {}
    if not isinstance(value, dict):
        raise ValueError(f"{where} must be an object")
    return value


def _safe_text(value, *, where: str, limit: int = MAX_TEXT) -> str:
    if not isinstance(value, str):
        return ""
    return _redact(value[:limit])


def _relative_uri(uri: str) -> str:
    """Return a normalized repo-relative location; reject absolute/remote paths."""
    if not uri or len(uri) > 4096 or any(ord(char) < 32 for char in uri):
        return ""
    try:
        parsed = urlsplit(uri)
    except ValueError:
        return ""
    if parsed.scheme not in ("", "file") or parsed.netloc or parsed.query or parsed.fragment:
        return ""
    path = unquote(parsed.path if parsed.scheme else uri)
    path = path.replace("\\", "/")
    if not path or path.startswith("/") or re.match(r"^[A-Za-z]:", path):
        return ""
    parts = path.split("/")
    if any(part in ("", ".", "..") for part in parts):
        return ""
    normalized = str(PurePosixPath(*parts))
    return normalized if normalized not in ("", ".") else ""


def _severity(result: dict, rule: dict) -> str:
    result_props = result.get("properties")
    rule_props = rule.get("properties")
    props = result_props if isinstance(result_props, dict) else {}
    if not props and isinstance(rule_props, dict):
        props = rule_props
    named = props.get("severity", props.get("security-severity"))
    if isinstance(named, str):
        normalized = named.lower()
        if normalized in _SEVERITIES:
            return normalized
        try:
            named = float(named)
        except ValueError:
            named = None
    if isinstance(named, (int, float)):
        if named >= 9:
            return "critical"
        if named >= 7:
            return "high"
        if named >= 4:
            return "medium"
        if named > 0:
            return "low"
    level = str(result.get("level", "warning")).lower()
    return {"error": "high", "warning": "medium", "note": "low", "none": "info"}.get(
        level, "info"
    )


def parse_sarif_document(
    document: dict | str | bytes,
    *,
    source: str = "sarif",
    deduplicate: bool = False,
) -> list[Finding]:
    """Parse bounded SARIF 2.1.0 into unverified WHAXON findings.

    Unsupported URI schemes and absolute paths are omitted from locations. The
    parser rejects malformed top-level structures rather than guessing.
    """
    if isinstance(document, bytes):
        if len(document) > MAX_SARIF_BYTES:
            raise ValueError("SARIF document exceeds the import size limit")
        try:
            document = document.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise ValueError("SARIF document must be UTF-8") from exc
    if isinstance(document, str):
        if len(document.encode("utf-8")) > MAX_SARIF_BYTES:
            raise ValueError("SARIF document exceeds the import size limit")
        try:
            document = json.loads(document)
        except json.JSONDecodeError as exc:
            raise ValueError("invalid SARIF JSON") from exc
    root = _mapping(document, where="SARIF document")
    if root.get("version") != "2.1.0":
        raise ValueError("only SARIF version 2.1.0 is supported")
    runs = root.get("runs")
    if not isinstance(runs, list):
        raise ValueError("SARIF runs must be an array")

    findings: list[Finding] = []
    total = 0
    for run_index, run_value in enumerate(runs):
        run = _mapping(run_value, where=f"runs[{run_index}]")
        tool = _mapping(run.get("tool"), where="run.tool")
        driver = _mapping(tool.get("driver"), where="run.tool.driver")
        tool_name = _safe_text(driver.get("name"), where="driver.name", limit=200) or "unknown"
        rules_value = driver.get("rules", [])
        if not isinstance(rules_value, list):
            raise ValueError("SARIF driver.rules must be an array")
        rules: dict[str, dict] = {}
        for rule_value in rules_value:
            rule = _mapping(rule_value, where="driver.rules[]")
            rule_id = _safe_text(rule.get("id"), where="rule.id", limit=256)
            if rule_id:
                rules[rule_id] = rule

        results = run.get("results", [])
        if not isinstance(results, list):
            raise ValueError("SARIF run.results must be an array")
        total += len(results)
        if total > MAX_SARIF_RESULTS:
            raise ValueError("SARIF document exceeds the result-count limit")
        for result_index, result_value in enumerate(results):
            result = _mapping(result_value, where="run.results[]")
            rule_id = _safe_text(result.get("ruleId"), where="result.ruleId", limit=256)
            rule = rules.get(rule_id, {})
            message_obj = result.get("message")
            message = (
                _safe_text(message_obj.get("text"), where="message.text")
                if isinstance(message_obj, dict) else ""
            )
            locations = result.get("locations", [])
            if not isinstance(locations, list):
                raise ValueError("SARIF result.locations must be an array")
            physical = {}
            region = {}
            uri = ""
            if locations and isinstance(locations[0], dict):
                physical = _mapping(
                    locations[0].get("physicalLocation"), where="physicalLocation"
                )
                artifact = _mapping(physical.get("artifactLocation"), where="artifactLocation")
                uri = _relative_uri(str(artifact.get("uri", "")))
                region = _mapping(physical.get("region"), where="region")
            start_line = region.get("startLine")
            start_column = region.get("startColumn")
            if not isinstance(start_line, int) or start_line < 1:
                start_line = None
            if not isinstance(start_column, int) or start_column < 1:
                start_column = None

            partial = result.get("partialFingerprints")
            if not isinstance(partial, dict):
                partial = {}
            fingerprint = next(
                (
                    _safe_text(value, where="partialFingerprint", limit=512)
                    for _, value in sorted(partial.items())
                    if isinstance(value, str) and value
                ),
                "",
            )
            if not fingerprint:
                seed = "\0".join(
                    (tool_name, rule_id, uri, str(start_line or ""), str(start_column or ""), message)
                )
                fingerprint = hashlib.sha256(seed.encode("utf-8")).hexdigest()

            descriptor = rule.get("shortDescription")
            description = (
                _safe_text(descriptor.get("text"), where="rule.shortDescription")
                if isinstance(descriptor, dict) else ""
            )
            suppressions = result.get("suppressions", [])
            suppressed = isinstance(suppressions, list) and bool(suppressions)
            data = {
                "external_tool": tool_name,
                "rule_id": rule_id,
                "message": message,
                "description": description,
                "location": {
                    "uri": uri,
                    "line": start_line,
                    "column": start_column,
                },
                "fingerprint": fingerprint,
                "suppressed": suppressed,
                "imported_unverified": True,
            }
            findings.append(Finding(
                kind="imported_static_analysis",
                severity=_severity(result, rule),
                source=_safe_text(source, where="source", limit=200) or "sarif",
                data=data,
                raw_line=f"SARIF {tool_name}:{rule_id} result {result_index}",
                impact="Imported scanner output is an observation; WHAXON has not independently verified it.",
            ))
    if deduplicate:
        from .finding_dedup import deduplicate_findings

        return deduplicate_findings(findings).unique_findings
    return findings
