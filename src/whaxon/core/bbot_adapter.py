"""Standalone, non-executing parser for BBOT JSON Lines output.

The adapter converts already-produced BBOT JSONL events into WHAXON's
Finding contract. It never starts BBOT, opens sockets, resolves names, or
executes commands. Invalid/unrecognized records are skipped.
"""
from __future__ import annotations

import ipaddress
import json
import re
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlsplit, urlunsplit

try:
    from whaxon.core.findings import Finding
except ImportError:  # standalone tests; WHAXON supplies its canonical class.
    @dataclass(frozen=True)
    class Finding:  # type: ignore[no-redef]  # fallback when WHAXON is not importable
        kind: str
        severity: str
        source: str
        data: dict
        raw_line: str = ""


SOURCE = "bbot"
MAX_LINE_CHARS = 1_000_000
_ALLOWED_SEVERITIES = {"info", "low", "medium", "high", "critical"}
_PORT_SUFFIX = re.compile(r"^(?P<host>.+):(?P<port>[0-9]{1,5})$")


def parse_bbot_jsonl(lines: Iterable[str]) -> list[Finding]:
    """Parse BBOT JSONL records without any network or process side effects."""
    findings: list[Finding] = []
    for line in lines:
        if not isinstance(line, str) or not line.strip() or len(line) > MAX_LINE_CHARS:
            continue
        try:
            event = json.loads(line)
        except (json.JSONDecodeError, TypeError, RecursionError):
            continue
        if not isinstance(event, dict):
            continue
        finding = _event_to_finding(event, line.rstrip("\r\n"))
        if finding is not None:
            findings.append(finding)
    return findings


def _event_to_finding(event: dict, raw_line: str) -> Finding | None:
    event_type = event.get("type", event.get("event_type", ""))
    if not isinstance(event_type, str):
        return None
    event_type = event_type.strip().upper().replace("-", "_")
    value = event.get("data")
    module = event.get("module")
    common = {
        "event_type": event_type,
        "module": module if isinstance(module, str) else "",
    }

    if event_type in {"DNS_NAME", "SUBDOMAIN"}:
        host = _canonical_host(value)
        if not host or _is_ip(host):
            return None
        return _finding(
            "subdomain" if event_type == "SUBDOMAIN" else "dns_name",
            {**common, "host": host, "value": host, "event": _safe_event_metadata(event)},
            raw_line,
        )

    if event_type in {"IP_ADDRESS", "IP"}:
        address = _canonical_ip(value)
        if not address:
            return None
        return _finding(
            "ip_address",
            {**common, "ip": address, "value": address, "event": _safe_event_metadata(event)},
            raw_line,
        )

    if event_type == "URL":
        url = _canonical_url(value)
        if not url:
            return None
        return _finding(
            "url",
            {**common, "url": url, "host": _url_host(url), "value": url,
             "event": _safe_event_metadata(event)},
            raw_line,
        )

    if event_type == "OPEN_PORT":
        endpoint = _parse_endpoint(value, event)
        if endpoint is None:
            return None
        host, port, protocol = endpoint
        return _finding(
            "open_port",
            {**common, "host": host, "port": port, "protocol": protocol,
             "value": f"{host}:{port}", "event": _safe_event_metadata(event)},
            raw_line,
        )

    if event_type in {"FINDING", "VULNERABILITY"}:
        detail = _finding_detail(value)
        if not detail:
            return None
        severity, original_severity = _severity(event.get("severity"))
        data = {
            **common,
            "event": _safe_event_metadata(event),
            "finding": detail,
            "severity": severity,
        }
        if original_severity:
            data["reported_severity"] = original_severity
        url = _canonical_url(event.get("url"))
        if url:
            data["url"] = url
            data["host"] = _url_host(url)
        else:
            host = _canonical_host(event.get("host"))
            if host:
                data["host"] = host
        return Finding(
            kind="finding",
            severity=severity,
            source=SOURCE,
            data=data,
            raw_line=raw_line,
        )

    return None


def _finding(kind: str, data: dict, raw_line: str) -> Finding:
    return Finding(
        kind=kind,
        severity="info",
        source=SOURCE,
        data=data,
        raw_line=raw_line,
    )


def _safe_event_metadata(event: dict) -> dict:
    """Keep JSON-compatible provenance while bounding copied metadata."""
    allowed = ("id", "scope_distance", "source", "confidence", "description",
               "tag", "tags", "host", "ip", "port", "protocol", "url")
    result: dict[str, Any] = {}
    for key in allowed:
        item = event.get(key)
        if isinstance(item, (str, int, float, bool)) or item is None:
            result[key] = item
        elif key == "tags" and isinstance(item, list):
            result[key] = [tag[:256] for tag in item if isinstance(tag, str)][:100]
    return result


def _finding_detail(value) -> str:
    if isinstance(value, str):
        detail = value.strip()
    elif isinstance(value, dict):
        detail = value.get("description") or value.get("title") or value.get("name") or ""
        if not isinstance(detail, str):
            return ""
        detail = detail.strip()
    else:
        return ""
    return detail[:10_000] if detail else ""


def _severity(value) -> tuple[str, str]:
    if not isinstance(value, str):
        return "info", ""
    reported = value.strip().lower()
    aliases = {"informational": "info", "none": "info"}
    normalized = aliases.get(reported, reported)
    return (normalized, "") if normalized in _ALLOWED_SEVERITIES else ("info", value[:64])


def _canonical_host(value) -> str:
    if not isinstance(value, str) or not value or value != value.strip():
        return ""
    candidate = value.rstrip(".")
    if not candidate or len(candidate) > 1024 or any(ch.isspace() or ord(ch) < 33 for ch in candidate):
        return ""
    address = _canonical_ip(candidate)
    if address:
        return address
    if any(ch in candidate for ch in "/?#@:%[]\\"):
        return ""
    try:
        candidate = candidate.encode("idna").decode("ascii").lower()
    except (UnicodeError, ValueError):
        return ""
    if len(candidate) > 253:
        return ""
    labels = candidate.split(".")
    if any(not label or len(label) > 63 for label in labels):
        return ""
    if any(
        not re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", label)
        and not re.fullmatch(r"_[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", label)
        for label in labels
    ):
        return ""
    return candidate


def _canonical_ip(value) -> str:
    if not isinstance(value, str) or not value or value != value.strip():
        return ""
    try:
        return ipaddress.ip_address(value).compressed
    except ValueError:
        return ""


def _is_ip(value: str) -> bool:
    try:
        ipaddress.ip_address(value)
        return True
    except ValueError:
        return False


def _canonical_url(value) -> str:
    if not isinstance(value, str) or not value or value != value.strip():
        return ""
    try:
        parsed = urlsplit(value)
        if parsed.scheme.lower() not in {"http", "https"} or not parsed.netloc:
            return ""
        if parsed.username is not None or parsed.password is not None or parsed.fragment:
            return ""
        host = _canonical_host(parsed.hostname or "")
        if not host:
            return ""
        port = parsed.port
        if port is not None and not 1 <= port <= 65535:
            return ""
        authority = f"[{host}]" if ":" in host else host
        if port is not None:
            authority = f"{authority}:{port}"
        return urlunsplit((parsed.scheme.lower(), authority, parsed.path or "/", parsed.query, ""))
    except (ValueError, UnicodeError):
        return ""


def _url_host(url: str) -> str:
    try:
        return _canonical_host(urlsplit(url).hostname or "")
    except ValueError:
        return ""


def _parse_endpoint(value, event: dict) -> tuple[str, int, str] | None:
    host = ""
    port_value = None
    protocol_value = ""
    if isinstance(value, dict):
        host = value.get("host") or value.get("ip") or event.get("host") or event.get("ip") or ""
        port_value = value.get("port", event.get("port"))
        protocol_value = value.get("protocol", event.get("protocol", "tcp"))
    elif isinstance(value, str):
        candidate = value.strip()
        if candidate.startswith("["):
            close = candidate.find("]")
            suffix = candidate[close + 1:] if close >= 0 else ""
            if close <= 1 or not suffix.startswith(":") or not suffix[1:].isdigit():
                return None
            host, port_value = candidate[1:close], suffix[1:]
        else:
            match = _PORT_SUFFIX.fullmatch(candidate)
            if match:
                host, port_value = match.group("host"), match.group("port")
            else:
                return None
        protocol_value = event.get("protocol", "tcp")
    else:
        return None

    canonical_host = _canonical_host(host)
    if not canonical_host:
        return None
    if isinstance(port_value, bool):
        return None
    if isinstance(port_value, int):
        port = port_value
    elif isinstance(port_value, str) and port_value.isdigit():
        port = int(port_value)
    else:
        return None
    if not 1 <= port <= 65535:
        return None
    protocol = protocol_value.lower() if isinstance(protocol_value, str) else ""
    if protocol not in {"tcp", "udp"}:
        return None
    return canonical_host, port, protocol

