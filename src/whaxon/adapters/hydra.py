"""Hydra adapter with credential values redacted before evidence persistence."""
from __future__ import annotations

import re
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from ..core.findings import Finding
from .base import Adapter
from .registry import register

_SUCCESS_RE = re.compile(
    r"^\[(?P<port>\d+)\]\[(?P<module>[^\]]+)\]\s+host:\s*(?P<host>\S+)"
    r"(?:\s+misc:\s*.*?)?\s+login:\s*(?P<login>\S+)\s+password:\s*(?P<password>.*)$"
)
_ORACLE_SID_RE = re.compile(
    r"^\[(?P<port>\d+)\]\[oracle-sid\]\s+host:\s*(?P<host>\S+)"
    r"\s+login:\s*(?P<sid>[^\s]+)$"
)
_PROXY_URLENUM_RE = re.compile(
    r"^\[(?P<port>\d+)\]\[http-proxy-urlenum\]\s+host:\s*(?P<host>\S+)"
    r"\s+url:\s*(?P<url>\S+)$"
)
_SENSITIVE_QUERY_PARTS = {
    "auth", "authorization", "bearer", "cookie", "credential", "credentials",
    "jwt", "key", "password", "passwd", "secret", "session", "token",
}


def _redact_sensitive_url(url: str) -> str:
    """Mask secret-like query values before URL-enumeration findings are stored."""
    parsed = urlsplit(url)
    netloc = parsed.netloc
    if "@" in netloc:
        # Preserve the endpoint while ensuring userinfo never reaches evidence.
        netloc = "[REDACTED]@" + netloc.rsplit("@", 1)[1]
    pairs = []
    for name, value in parse_qsl(parsed.query, keep_blank_values=True):
        parts = set(re.split(r"[^a-z0-9]+", name.casefold()))
        if parts & _SENSITIVE_QUERY_PARTS:
            value = "[REDACTED]"
        pairs.append((name, value))
    query = urlencode(pairs, doseq=True)
    return urlunsplit((parsed.scheme, netloc, parsed.path, query, ""))


def redact_success_line(line: str) -> str:
    """Replace Hydra's plaintext success secret before JobOutput is persisted."""
    value = (line or "").strip()
    match = _SUCCESS_RE.match(value)
    if not match:
        return value
    return (
        f"[{match.group('port')}][{match.group('module')}] host: "
        f"{match.group('host')} login: {match.group('login')} password: [REDACTED]"
    )


class HydraAdapter(Adapter):
    tool_id = "hydra"

    def parse(self, lines, ctx=None):
        out = []
        seen = set()
        for _stream, text in (lines or []):
            safe_line = redact_success_line(str(text or ""))
            match = _SUCCESS_RE.match(safe_line)
            if match:
                port = int(match.group("port"))
                service = match.group("module")
                host = match.group("host")
                username = match.group("login")
                key = (host, port, service, username)
                if key in seen:
                    continue
                seen.add(key)
                out.append(Finding(
                    kind="credential_check_success",
                    severity="high",
                    source="hydra",
                    data={
                        "host": host,
                        "port": port,
                        "service": service,
                        "username": username,
                        "authenticated": True,
                        "secret_value": "redacted",
                    },
                    raw_line=safe_line[:200],
                    remediation="Rotate the tested account credential and review authentication logs.",
                    impact="Hydra reported successful authentication; plaintext credential values are redacted.",
                    references=("https://github.com/vanhauser-thc/thc-hydra",),
                ))
                continue

            match = _ORACLE_SID_RE.match(safe_line)
            if match:
                port = int(match.group("port"))
                host = match.group("host")
                sid = match.group("sid")
                key = ("oracle-sid", host, port, sid)
                if key in seen:
                    continue
                seen.add(key)
                out.append(Finding(
                    kind="oracle_sid_valid",
                    severity="medium",
                    source="hydra",
                    data={
                        "host": host,
                        "port": port,
                        "service": "oracle-sid",
                        "sid": sid,
                        "validated": True,
                    },
                    raw_line=safe_line[:200],
                    remediation="Review exposed Oracle service names and restrict listener access where appropriate.",
                    impact="Hydra reported this Oracle SID as accepted by the target listener.",
                    references=("https://github.com/vanhauser-thc/thc-hydra",),
                ))
                continue

            match = _PROXY_URLENUM_RE.match(safe_line)
            if not match:
                continue
            port = int(match.group("port"))
            host = match.group("host")
            url = match.group("url")
            try:
                parsed_url = urlsplit(url)
                if (
                    parsed_url.scheme not in {"http", "https"}
                    or not parsed_url.hostname
                    or parsed_url.fragment
                ):
                    continue
                _ = parsed_url.port
            except ValueError:
                continue
            safe_url = _redact_sensitive_url(url)
            safe_line = safe_line.replace(url, safe_url)
            key = ("http-proxy-urlenum", host, port, safe_url)
            if key in seen:
                continue
            seen.add(key)
            out.append(Finding(
                kind="proxy_url_enum_candidate",
                severity="info",
                source="hydra",
                data={
                    "proxy_host": host,
                    "proxy_port": port,
                    "requested_url": safe_url,
                    "result": "reported_by_hydra",
                    "http_status": None,
                },
                raw_line=safe_line[:200],
                remediation="Review proxy logs and target authorization before treating this URL as reachable.",
                impact="Hydra reported this URL in proxy enumeration output; the output does not include its HTTP status or independent proxy receipt.",
                references=("https://github.com/vanhauser-thc/thc-hydra",),
            ))
        return out


register(HydraAdapter())
