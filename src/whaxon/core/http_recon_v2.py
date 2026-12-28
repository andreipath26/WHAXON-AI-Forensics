"""Fixed, bounded Engine V2 HTTP reconnaissance for an authorized target.

One pinned HTTPS GET (with HTTP fallback on transport failure) to the root path supplies headers for the legacy header,
technology, cookie and WAF observations. It never follows redirects or falls
back to HTTP. DNS resolution and TLS/network activity run inside a killable
child process.
"""
from __future__ import annotations

import asyncio
import http.client
import ipaddress
import json
import multiprocessing
import socket
import ssl
import threading
import time
import unicodedata
from multiprocessing.connection import Connection
from pathlib import Path
from typing import Any

from .capabilities import (
    CapabilityManifest,
    CapabilityRegistry,
    CapabilityRequirements,
    CapabilityResolution,
    CapabilityUnavailable,
)
from .findings import Finding
from .provider_execution import provider_execution_job_id
from .recon_checks import (
    _COOKIE_FLAG_KNOWLEDGE,
    _MISSING_HEADER_KNOWLEDGE,
    _TECH_MARKERS,
    _WAF_FINGERPRINTS,
    _version_from,
)
from .recon_v2 import _valid_hostname
from .scope import PinnedSocketAddress, ScopeManager
from .workflow import WorkflowTask

CAPABILITY_ID = "web.recon.passive"
PROVIDER_ID = "whaxon.recon.https"
PROVIDER_VERSION = "1.0.0"
TRANSPORT = "isolated_process"
PROCESS_TIMEOUT_S = 40.0
CONNECT_TIMEOUT_S = 8.0
MAX_CHILD_OUTPUT_BYTES = 1_048_576
MAX_FINDINGS = 2048
MAX_TEXT = 8192
MAX_RESPONSE_HEADERS = 100
MAX_RESPONSE_HEADER_BYTES = 65_536
_ALLOWED_KINDS = {
    "http_header_missing",
    "tech_detected",
    "open_port",
    "cookie_insecure",
    "waf_detected",
    "recon_error",
}
_ALLOWED_SOURCES = {
    "recon:headers", "recon:tech", "recon:cookies", "recon:waf", "recon:https",
}
_FINDING_KEYS = {
    "kind", "severity", "source", "data", "raw_line", "remediation",
    "impact", "cvss", "cwe", "references", "lookup_hint", "request_context",
}

_MANIFEST = CapabilityManifest(
    capability_id=CAPABILITY_ID,
    provider_id=PROVIDER_ID,
    provider_version=PROVIDER_VERSION,
    transports=(TRANSPORT,),
    protocols=("http", "https"),
    scope_mode="pinned_network",
    target_types=("hostname", "ip"),
    permissions=("network.scan",),
    side_effects=("https_requests", "network_traffic", "target_service_logs"),
    impact="moderate",
    readiness="registered",
    timeout_s=PROCESS_TIMEOUT_S,
    input_schema={
        "type": "object",
        "properties": {},
        "required": [],
        "additionalProperties": False,
    },
    output_schema={
        "type": "object",
        "properties": {
            "job_id": {"type": "string", "minLength": 1},
            "tool_id": {"const": CAPABILITY_ID},
            "target": {"type": "string", "minLength": 1},
            "exit_code": {"type": "integer"},
            "duration_s": {"type": "number", "minimum": 0},
            "findings": {
                "type": "array",
                "maxItems": MAX_FINDINGS,
                "items": {
                    "type": "object",
                    "properties": {
                        "kind": {"enum": sorted(_ALLOWED_KINDS)},
                        "severity": {"enum": ["info", "low", "medium"]},
                        "source": {"enum": sorted(_ALLOWED_SOURCES)},
                        "data": {"type": "object"},
                        "raw_line": {"type": "string", "maxLength": MAX_TEXT},
                        "remediation": {"type": "string", "maxLength": MAX_TEXT},
                        "impact": {"type": "string", "maxLength": MAX_TEXT},
                        "cvss": {"type": ["number", "null"], "minimum": 0, "maximum": 10},
                        "cwe": {"type": "string", "maxLength": MAX_TEXT},
                        "references": {
                            "type": "array",
                            "items": {"type": "string", "maxLength": MAX_TEXT},
                        },
                        "lookup_hint": {"type": "string", "maxLength": MAX_TEXT},
                        "request_context": {"type": "object"},
                    },
                    "required": [
                        "kind", "severity", "source", "data", "raw_line",
                        "remediation", "impact", "cvss", "cwe", "references",
                        "lookup_hint", "request_context",
                    ],
                    "additionalProperties": False,
                },
            },
            "provider_id": {"const": PROVIDER_ID},
            "provider_version": {"const": PROVIDER_VERSION},
            "manifest_fingerprint": {"type": "string", "pattern": "^[0-9a-f]{64}$"},
            "registry_digest": {"type": "string", "pattern": "^[0-9a-f]{64}$"},
            "transport": {"const": TRANSPORT},
        },
        "required": [
            "job_id", "tool_id", "target", "exit_code", "duration_s",
            "findings", "provider_id", "provider_version",
            "manifest_fingerprint", "registry_digest", "transport",
        ],
        "additionalProperties": False,
    },
    limitations=(
        "One fixed GET / request over HTTPS port 443, with one HTTP port-80 fallback only after a transport failure; redirects are not followed.",
        "The child resolves the target once, scope-checks every address, then connects only to returned numeric addresses.",
        "TLS certificate verification and hostname validation use the standard trust store.",
        "Only response headers are inspected; response bodies are not read.",
        "Response headers are capped at 100 fields and 64 KiB total; child output is capped at 1 MiB.",
        "Observations describe the root response only and do not establish service ownership.",
    ),
)


def _valid_target(value: object) -> bool:
    if not isinstance(value, str) or not value or value != value.strip():
        return False
    if any(ord(char) < 33 or ord(char) == 127 for char in value):
        return False
    try:
        address = ipaddress.ip_address(value)
        return value == address.compressed
    except ValueError:
        return _valid_hostname(value)


def _safe_text(value: object, limit: int = MAX_TEXT) -> str:
    """Escape terminal-active and invisible Unicode controls before persistence."""
    output: list[str] = []
    length = 0
    for char in str(value):
        category = unicodedata.category(char)
        codepoint = ord(char)
        if category in {"Cc", "Cf", "Cs", "Zl", "Zp"}:
            if codepoint < 0x20 or codepoint == 0x7F:
                visible = f"\\x{codepoint:02x}"
            elif codepoint <= 0xFFFF:
                visible = f"\\u{codepoint:04x}"
            else:
                visible = f"\\U{codepoint:08x}"
        else:
            visible = char
        if length + len(visible) > limit:
            break
        output.append(visible)
        length += len(visible)
    return "".join(output)


def _response_url(host: str, scheme: str = "https") -> str:
    authority = f"[{host}]" if ":" in host else host
    return f"{scheme}://{authority}/"


def _finding_error(target: str, message: str, scheme: str = "https") -> Finding:
    return Finding(
        kind="recon_error",
        severity="info",
        source="recon:https",
        data={"target": target, "scheme": scheme, "error": _safe_text(message)},
        raw_line=_safe_text(f"{scheme} GET {target} failed: {message}"),
    )


def _checked_headers(headers: object) -> list[tuple[str, str]]:
    if not isinstance(headers, list) or len(headers) > MAX_RESPONSE_HEADERS:
        raise ValueError("HTTPS response exceeded the header count limit")
    checked: list[tuple[str, str]] = []
    total = 0
    for item in headers:
        if (
            not isinstance(item, tuple) or len(item) != 2
            or not isinstance(item[0], str) or not isinstance(item[1], str)
        ):
            raise ValueError("HTTPS response contained malformed headers")
        name, value = item
        total += len(name.encode("utf-8")) + len(value.encode("utf-8")) + 4
        if len(name) > 1024 or len(value) > MAX_RESPONSE_HEADER_BYTES:
            raise ValueError("HTTPS response contained an oversized header")
        if total > MAX_RESPONSE_HEADER_BYTES:
            raise ValueError("HTTPS response exceeded the aggregate header limit")
        checked.append((name, value))
    return checked


def _collect_findings(
    target: str, host: str, headers: list[tuple[str, str]], scheme: str = "https",
) -> list[Finding]:
    url = _response_url(host, scheme)
    normalized = {key.lower(): value for key, value in headers}
    cookies = [value for key, value in headers if key.lower() == "set-cookie"]
    findings: list[Finding] = []

    for header, info in _MISSING_HEADER_KNOWLEDGE.items():
        if header in normalized:
            continue
        findings.append(Finding(
            kind="http_header_missing",
            severity=info["severity"],
            source="recon:headers",
            data={"header": header, "url": url},
            raw_line=_safe_text(f"{url}: missing {header}"),
            remediation=_safe_text(info["remediation"]),
            impact=_safe_text(info["impact"]),
            cwe=_safe_text(info["cwe"]),
            cvss=info["cvss"],
        ))

    for raw in (normalized.get("server", ""), normalized.get("x-powered-by", "")):
        if not raw:
            continue
        raw_l = raw.lower()
        for marker, canonical in _TECH_MARKERS:
            if marker not in raw_l:
                continue
            version = _version_from(raw_l, marker)
            findings.append(Finding(
                kind="tech_detected",
                severity="info",
                source="recon:tech",
                data={"product": canonical, "banner": _safe_text(raw, 2048),
                      "url": url, "version": version},
                raw_line=_safe_text(f"{url}: {raw}"),
                lookup_hint=_safe_text(f"{canonical} {version}".strip()),
            ))
            if version:
                findings.append(Finding(
                    kind="open_port",
                    severity="info",
                    source="recon:tech",
                    data={
                        "port": 443 if scheme == "https" else 80, "protocol": "tcp", "state": "open",
                        "service": canonical, "version": _safe_text(raw, 2048),
                    },
                    raw_line=_safe_text(f"{443 if scheme == 'https' else 80}/tcp open  {scheme}   {raw}"),
                ))
            break

    for raw in cookies:
        parts = [part.strip() for part in raw.split(";") if part.strip()]
        if not parts:
            continue
        name = _safe_text(parts[0].split("=", 1)[0].strip(), 128)
        attrs = {part.split("=", 1)[0].strip().lower() for part in parts[1:]}
        for flag, knowledge in _COOKIE_FLAG_KNOWLEDGE.items():
            if flag in attrs:
                continue
            findings.append(Finding(
                kind="cookie_insecure",
                severity=knowledge["severity"],
                source="recon:cookies",
                data={
                    "url": url, "cookie": name, "missing": flag,
                    "raw": _safe_text(raw, 500),
                },
                raw_line=_safe_text(f"{url}: cookie '{name}' missing {flag}"),
                remediation=_safe_text(knowledge["remediation"]),
                impact=_safe_text(knowledge["impact"]),
                cwe=_safe_text(knowledge["cwe"]),
                cvss=knowledge["cvss"],
            ))

    cookie_blob = " ".join(cookies).lower()
    for name, header_rules, cookie_subs in _WAF_FINGERPRINTS:
        evidence: list[str] = []
        for header_key, value_sub in header_rules:
            value = normalized.get(header_key)
            if value is None:
                continue
            if value_sub == "":
                evidence.append(f"header {header_key}")
            elif value_sub in value.lower():
                evidence.append(f"header {header_key}~{value_sub}")
        for substring in cookie_subs:
            if substring in cookie_blob:
                evidence.append(f"cookie {substring}")
        if evidence:
            findings.append(Finding(
                kind="waf_detected",
                severity="info",
                source="recon:waf",
                data={"url": url, "waf": _safe_text(name, 128),
                      "evidence": evidence[:32]},
                raw_line=_safe_text(
                    f"{url}: WAF/CDN detected -> {name} ({', '.join(evidence[:32])})",
                ),
                remediation=(
                    "No action required. Record the observed WAF/CDN because it "
                    "may affect authorized testing behavior."
                ),
                impact=(
                    "A WAF/CDN may filter requests and can change the behavior "
                    "of authorized tests."
                ),
            ))
    if len(findings) > MAX_FINDINGS:
        raise ValueError("HTTPS recon produced too many findings")
    return findings


class _PinnedHTTPSConnection(http.client.HTTPSConnection):
    """HTTPSConnection that dials only scope-vetted numeric socket addresses."""

    def __init__(
        self,
        host: str,
        addresses: tuple[PinnedSocketAddress, ...],
        *,
        timeout: float,
        context: Any | None = None,
        socket_factory=None,
    ) -> None:
        tls_context = context or ssl.create_default_context()
        super().__init__(
            host=host,
            port=443,
            timeout=timeout,
            context=tls_context,
        )
        self._tls_context = tls_context
        self._pinned_addresses = addresses
        self._socket_factory = socket_factory or socket.socket

    def connect(self) -> None:
        last_error: OSError | None = None
        for address in self._pinned_addresses:
            raw = self._socket_factory(
                address.family, address.socktype, address.proto,
            )
            try:
                raw.settimeout(self.timeout)
                raw.connect(address.sockaddr)
                self.sock = self._tls_context.wrap_socket(
                    raw, server_hostname=self.host,
                )
                return
            except (OSError, ssl.SSLError) as exc:
                last_error = exc
                try:
                    raw.close()
                except OSError:
                    pass
        if last_error is not None:
            raise last_error
        raise OSError("scope returned no vetted HTTPS socket addresses")


class _PinnedHTTPConnection(http.client.HTTPConnection):
    """HTTPConnection that dials only scope-vetted numeric socket addresses."""

    def __init__(self, host: str, port: int, addresses: tuple[PinnedSocketAddress, ...], *, timeout: float,
                 socket_factory=None) -> None:
        super().__init__(host=host, port=port, timeout=timeout)
        self._pinned_addresses = addresses
        self._socket_factory = socket_factory or socket.socket

    def connect(self) -> None:
        last_error: OSError | None = None
        for address in self._pinned_addresses:
            raw = self._socket_factory(address.family, address.socktype, address.proto)
            try:
                raw.settimeout(self.timeout)
                raw.connect(address.sockaddr)
                self.sock = raw
                return
            except OSError as exc:
                last_error = exc
                try:
                    raw.close()
                except OSError:
                    pass
        raise last_error or OSError("scope returned no vetted HTTP socket addresses")


def _resolve_addresses(scope: ScopeManager, target: str, port: int):
    resolution = scope.resolve_for_execution(target, port=port)
    if not resolution.allowed or not resolution.addresses:
        raise PermissionError(_safe_text(resolution.reason or "scope denied"))
    return resolution.addresses


def _request_pinned(
    scope: ScopeManager, target: str, path: str, scheme: str, *,
    timeout: float = CONNECT_TIMEOUT_S, body_limit: int = 0,
    https_connection_cls=None, http_connection_cls=None,
    pinned_addresses=None,
) -> tuple[int, list[tuple[str, str]], bytes | None]:
    """Make one bounded request after resolving and pinning the exact port."""
    port = 443 if scheme == "https" else 80
    addresses = pinned_addresses if pinned_addresses is not None else _resolve_addresses(scope, target, port)
    host = target.strip("[]").rstrip(".")
    if scheme == "https":
        connection: Any = (https_connection_cls or _PinnedHTTPSConnection)(host, addresses, timeout=timeout)
    else:
        connection = (http_connection_cls or _PinnedHTTPConnection)(host, port, addresses, timeout=timeout)
    response = None
    try:
        host_header = f"[{host}]" if ":" in host else host
        connection.request("GET", path, headers={
            "Host": host_header, "User-Agent": "WHAXON-recon/2.0",
            "Connection": "close",
        })
        response = connection.getresponse()
        headers = _checked_headers(response.getheaders())
        status = int(response.status)
        body = None
        if body_limit and 200 <= status < 300:
            body = response.read(body_limit + 1)
            if not isinstance(body, bytes):
                raise TypeError("HTTP body reader returned non-bytes")
        return status, headers, body
    finally:
        if response is not None:
            close = getattr(response, "close", None)
            if callable(close):
                close()
        connection.close()


def _send_child_result(conn: Connection, payload: dict[str, Any]) -> None:
    encoded = json.dumps(
        payload, ensure_ascii=False, allow_nan=False,
        separators=(",", ":"), sort_keys=True,
    ).encode("utf-8")
    if len(encoded) > MAX_CHILD_OUTPUT_BYTES:
        encoded = json.dumps({
            "status": "error",
            "error": "child output exceeded the configured limit",
        }, separators=(",", ":")).encode("utf-8")
    conn.send_bytes(encoded)


def _https_worker(conn: Connection, target: str, scope_path: str) -> None:
    try:
        if not _valid_target(target):
            _send_child_result(conn, {"status": "error", "error": "invalid HTTPS target"})
            return
        scope = ScopeManager(Path(scope_path))
        host = target.strip("[]").rstrip(".")
        scheme = "https"
        try:
            status, headers, _ = _request_pinned(scope, target, "/", "https")
        except (OSError, ssl.SSLError, TimeoutError) as https_error:
            # HTTP fallback is deliberately limited to transport failure. A
            # valid HTTPS response (including 4xx/5xx) is never retried over HTTP.
            try:
                status, headers, _ = _request_pinned(scope, target, "/", "http")
                scheme = "http"
            except PermissionError as exc:
                _send_child_result(conn, {"status": "scope_denied", "reason": str(exc)})
                return
            except BaseException as http_error:
                _send_child_result(conn, {"status": "complete", "findings": [
                    _finding_error(target, f"HTTPS: {https_error}; HTTP: {http_error}", "http").to_dict(),
                ]})
                return
        except PermissionError as exc:
            _send_child_result(conn, {"status": "scope_denied", "reason": str(exc)})
            return
        findings = _collect_findings(target, host, headers, scheme)
        if status < 200 or status >= 300:
            findings.append(_finding_error(target, f"{scheme.upper()} returned status {status}", scheme))
        _send_child_result(conn, {"status": "complete", "findings": [finding.to_dict() for finding in findings]})
    except BaseException as exc:
        try:
            _send_child_result(conn, {
                "status": "error",
                "error": _safe_text(f"{type(exc).__name__}: {exc}"),
            })
        except Exception:
            pass
    finally:
        conn.close()


def _terminate_process(process) -> None:
    try:
        if process.pid is None:
            return
        if not process.is_alive():
            process.join(timeout=0)
            return
    except (AssertionError, ValueError):
        return
    process.terminate()
    process.join(timeout=1.0)
    if process.is_alive():
        kill = getattr(process, "kill", None)
        if callable(kill):
            kill()
        else:
            process.terminate()
        process.join(timeout=1.0)


class _BoundedHttpsWorker:
    def __init__(self, target: str, scope_path: str, timeout_s: float, *, worker_target=None) -> None:
        self.target = target
        self.scope_path = scope_path
        self.timeout_s = timeout_s
        self.worker_target = worker_target or _https_worker
        self._lock = threading.Lock()
        self._process: Any = None
        self._started = False
        self._cancel_requested = False

    def request_termination(self) -> None:
        with self._lock:
            self._cancel_requested = True
            process = self._process
            started = self._started
        if process is not None and started:
            try:
                if process.is_alive():
                    process.terminate()
            except (AssertionError, OSError, ValueError):
                pass

    def run(self) -> dict[str, Any]:
        context = multiprocessing.get_context("spawn")
        parent_conn, child_conn = context.Pipe(duplex=False)
        process = context.Process(
            target=self.worker_target,
            args=(child_conn, self.target, self.scope_path),
            name="whaxon-v2-https-recon",
            daemon=True,
        )
        with self._lock:
            self._process = process
        started_at = time.monotonic()
        try:
            process.start()
            with self._lock:
                self._started = True
                cancelled = self._cancel_requested
            child_conn.close()
            if cancelled:
                process.terminate()
                raise RuntimeError("HTTPS child cancelled before dispatch")
            remaining = max(0.0, self.timeout_s - (time.monotonic() - started_at))
            if not parent_conn.poll(remaining):
                raise TimeoutError("HTTPS child exceeded its hard deadline")
            raw = parent_conn.recv_bytes(MAX_CHILD_OUTPUT_BYTES)
            remaining = max(0.0, self.timeout_s - (time.monotonic() - started_at))
            process.join(timeout=min(0.5, remaining))
            if process.is_alive():
                raise RuntimeError("HTTPS child sent a×o8ŞÚ$z{-®éÜj×OHš[™›È‹ˆÛİ\˜ÙOHœ™XÛÛœ›Ø›İÈ‹ˆ]OY]Kˆ˜]×Û[™OWÜØY™Wİ^
˜]×Û[™JKˆ
B‚‚™YˆÜ\œÙWÜ›Ø›İÊÜİˆİ‹›ÙNˆ]\ËØÚ[YNˆİˆHšÈŠHOˆ\İÑš[™[™×N‚ˆ^H›ÙK™XÛÙJ]‹N‹\œ›ÜœÏHœ™\XÙHŠBˆ\›HÜ™\ÜÛœÙWİ\›
Üİ‹Ü›Ø›İË‹ØÚ[YJBˆš[™[™ÜÎˆ\İÑš[™[™×HH×Bˆ›Üˆ[™H[ˆ^œÜ][™\Ê
N‚ˆ[™HH[™Kœİš\

BˆYˆ›İ[™HÜˆ[™Kœİ\İÚ]
ˆÈŠN‚ˆÛÛ[YBˆİÈH[™K›İÙ\Š
BˆYˆİËœİ\İÚ]
™\Ø[İÎˆŠN‚ˆ]H[™KœÜ]
ˆ‹JVÌWKœİš\

BˆYˆ]‚ˆYˆ[Š]
HˆPVÕV‚ˆ˜Z\ÙH˜[YQ\œ›ÜŠœ›Ø›İË]^ÙYYYH^[Z]ŠBˆØY™WÜ]HÜØY™Wİ^
]
Bˆš[™[™ÜË˜\[™
Ùš[™[™Êˆœ›Ø›İ×Ù\Ø[İÈ‹ˆÈ\›ˆ\›œ]ˆØY™WÜ]Kˆˆİ\›Nˆ\Ø[İÈÜØY™WÜ]H‹ˆ
JBˆ[YˆİËœİ\İÚ]
œÚ][X\ˆŠN‚ˆÚ][X\H[™KœÜ]
ˆ‹JVÌWKœİš\

BˆYˆÚ][X\‚ˆYˆ[ŠÚ][X\
HˆPVÕV‚ˆ˜Z\ÙH˜[YQ\œ›ÜŠœ›Ø›İËÚ][X\™Y™\™[˜ÙH^ÙYYYH^[Z]ŠBˆØY™WÜÚ][X\HÜØY™Wİ^
Ú][X\
Bˆš[™[™ÜË˜\[™
Ùš[™[™Êˆœ›Ø›İ×ÜÚ][X\Ü™Yˆ‹ˆÈ\›ˆ\›œÚ][X\ˆØY™WÜÚ][X\Kˆˆİ\›NˆÚ][X\ÜØY™WÜÚ][X\H‹ˆ
JBˆYˆ[Šš[™[™ÜÊHˆPVÑ’S‘S‘ÔÎ‚ˆ˜Z\ÙH˜[YQ\œ›ÜŠœ›Ø›İË›ÙXÙYÛÈX[Hš[™[™ÜÈŠBˆ™]\›ˆš[™[™ÜÂ‚‚™YˆÜ\œÙWÜÚ][X\
Üİˆİ‹›ÙNˆ]\ËØÚ[YNˆİˆHšÈŠHOˆ\İÑš[™[™×N‚ˆ^H›ÙK™XÛÙJ]‹N‹\œ›ÜœÏHœ™\XÙHŠBˆÚ][X\İ\›HÜ™\ÜÛœÙWİ\›
Üİ‹ÜÚ][X\[‹ØÚ[YJBˆš[™[™ÜÎˆ\İÑš[™[™×HH×Bˆ›ÜˆØÈ[ˆÓĞ×Ô‘K™š[™[
^
VÎ“PVÔÒUSPTÕT“×N‚ˆYˆ[ŠØÊHˆPVÕV‚ˆ˜Z\ÙH˜[YQ\œ›ÜŠœÚ][X\ØØ][Ûˆ^ÙYYYH^[Z]ŠBˆØY™WÛØÈHÜØY™Wİ^
ØÊBˆš[™[™ÜË˜\[™
Ùš[™[™ÊˆœÚ][X\İ\›‹ˆÈœÚ][X\ˆÚ][X\İ\›\›ˆØY™WÛØßKˆˆÜÚ][X\İ\›NˆÜØY™WÛØßH‹ˆ
JBˆ™]\›ˆš[™[™ÜÂ‚‚™YˆÜ™\]Y\İÙš^YÜ]
ˆÛÛ›™Xİ[ÛˆÔ[›™YĞÛÛ›™Xİ[Û‹ˆÜİˆİ‹ˆ]ˆİ‹ŠHOˆ\VÚ[]\È›Û™WN‚ˆÜİÚXY\ˆHˆ–ŞÚÜİWHˆYˆˆˆ[ˆÜİ[ÙHÜİˆ™\ÜÛœÙHH›Û™BˆN‚ˆÛÛ›™Xİ[Û‹œ™\]Y\İ
ˆ‘ÑU‹ˆ]ˆXY\œÏ^Âˆ’ÜİˆÜİÚXY\‹ˆ•\Ù\‹PYÙ[ˆ•ÒVÓ‹\™XÛÛ‹Ì‹Œ‹ˆÛÛ›™Xİ[Ûˆˆ˜ÛÜÙH‹ˆKˆ
Bˆ™\ÜÛœÙHHÛÛ›™Xİ[Û‹™Ù]™\ÜÛœÙJ
BˆØÚXÚÙYÚXY\œÊ™\ÜÛœÙK™Ù]XY\œÊ
JBˆİ]\ÈH[
™\ÜÛœÙKœİ]\ÊBˆYˆİ]\ÈŒÜˆİ]\ÈHÌ‚ˆ™]\›ˆİ]\Ë›Û™Bˆ›ÙHH™\ÜÛœÙKœ™XY
PVĞ“ÑWĞ–UTÈ
ÈJBˆYˆ›İ\Ú[œİ[˜ÙJ›ÙK]\ÊN‚ˆ˜Z\ÙH\Q\œ›ÜŠ’È›ÙH™XY\ˆ™]\›™Y›Û‹X]\ÈŠBˆ™]\›ˆİ]\Ë›ÙBˆš[˜[N‚ˆYˆ™\ÜÛœÙH\È›İ›Û™N‚ˆ™\ÜÛœÙK˜ÛÜÙJ
BˆÈH™^š^Y]™XÛÛ›™XİÈ›İYÚHØ[YHY™\ÜÈÙ][™XYBˆÈ™]\›™YH™\ÛÛ™WÙ›Ü—Ù^Xİ][ÛÈÛÜÚ[™ÈØ[››İšYÙÙ\ˆ”Ë‚ˆÛÛ›™Xİ[Û‹˜ÛÜÙJ
B‚‚™YˆÜ›Ø›İ×İÛÜšÙ\ŠÛÛ›‹\™Ù]ˆİ‹ØÛÜWÜ]ˆİŠHOˆ›Û™N‚ˆˆˆ”™\ÛÛ™H[™ØÛÜHÛ˜ÙK[ˆ™\]Y\İÛ›HHÛÈš^YÈ]Ëˆˆˆ‚ˆN‚ˆYˆ›İİ˜[Yİ\™Ù]
\™Ù]
N‚ˆÜÙ[™ØÚ[Ü™\İ[
ÛÛ›‹Èœİ]\Èˆ™\œ›Üˆ‹™\œ›Üˆˆš[˜[Y›Ø›İÈ\™Ù]ŸJBˆ™]\›‚ˆØÛÜHHØÛÜSX[˜YÙ\Š]
ØÛÜWÜ]
JBˆ™\ÛÛ][ÛˆHØÛÜKœ™\ÛÛ™WÙ›Ü—Ù^Xİ][ÛŠ\™Ù]ÜMÊBˆYˆ›İ™\ÛÛ][Û‹˜[İÙYÜˆ›İ™\ÛÛ][Û‹˜Y™\ÜÙ\Î‚ˆÜÙ[™ØÚ[Ü™\İ[
ÛÛ›‹Èœİ]\ÈˆœØÛÜWÙ[šYY‹œ™X\ÛÛˆˆÜØY™Wİ^
™\ÛÛ][Û‹œ™X\ÛÛˆÜˆœØÛÜH[šYYŠ_JBˆ™]\›‚ˆÜİH\™Ù]œİš\
–×HŠKœœİš\
‹ˆŠBˆš[™[™ÜÎˆ\İÑš[™[™×HH×BˆN‚ˆ›Üˆ][ˆ‘TUQTÕÔUÎ‚ˆØÚ[YHHšÈ‚ˆN‚ˆİ]\ËXY\œË›ÙHHÜ™\]Y\İÜ[›™Y
ØÛÜK\™Ù]]šÈ‹›ÙWÛ[Z]SPVĞ“ÑWĞ–UTË×ØÛÛ›™Xİ[Û—ØÛÏWÔ[›™YĞÛÛ›™Xİ[Û‹[›™YØY™\ÜÙ\Ï\™\ÛÛ][Û‹˜Y™\ÜÙ\ÊBˆ^Ù\
ÔÑ\œ›Ü‹[Y[İ]\œ›Ü‹ÛÛ›™Xİ[Û‘\œ›ÜŠH\È×Ù\œ›Ü‚ˆN‚ˆİ]\ËXY\œË›ÙHHÜ™\]Y\İÜ[›™Y
ØÛÜK\™Ù]]š‹›ÙWÛ[Z]SPVĞ“ÑWĞ–UTÊBˆØÚ[YHHš‚ˆ^Ù\\›Z\ÜÚ[Û‘\œ›Üˆ\È^Î‚ˆš[™[™ÜË˜\[™
Ù\œ›Ü—Ùš[™[™Ê\™Ù]]İŠ^ÊKšŠJBˆÛÛ[YBˆ^Ù\˜\ÙQ^Ù\[Ûˆ\ÈÙ\œ›Ü‚ˆš[™[™ÜË˜\[™
Ù\œ›Ü—Ùš[™[™Ê\™Ù]]ˆ’ÎˆÚ×Ù\œ›ÜŸNÈˆÚÙ\œ›ÜŸH‹šŠJBˆÛÛ[YBˆÈ™\Ù\™HH˜Xİ]Ø\ÈÙ[XİYY\ˆÈ˜Z[Y‚ˆN‚ˆYˆİ]\ÈŒÜˆİ]\ÈHÌ‚ˆš[™[™ÜË˜\[™
Ù\œ›Ü—Ùš[™[™Êˆ\™Ù]]ˆÜØÚ[YK\\Š
_H™]\›™Yİ]\ÈÜİ]\ßH‹ØÚ[YKˆ
JBˆÛÛ[YBˆYˆ›ÙH\È›Û™N‚ˆš[™[™ÜË˜\[™
Ù\œ›Ü—Ùš[™[™Êˆ\™Ù]]ˆÜØÚ[YK\\Š
_H™\ÜÛœÙHY›İ[˜ÛYHH™XYX›H›ÙH‹ØÚ[YKˆ
JBˆÛÛ[YBˆYˆ[Š›ÙJHˆPVĞ“ÑWĞ–UTÎ‚ˆš[™[™ÜË˜\[™
Ù\œ›Ü—Ùš[™[™Êˆ\™Ù]]œ™\ÜÛœÙH›ÙH^ÙYYYHÚPˆ[Z]‹ØÚ[YKˆ
JBˆÛÛ[YBˆ\œÙYH
ˆÜ\œÙWÜ›Ø›İÊÜİ›ÙKØÚ[YJBˆYˆ]OH‹Ü›Ø›İË‚ˆ[ÙHÜ\œÙWÜÚ][X\
Üİ›ÙKØÚ[YJBˆ
BˆYˆ[Šš[™[™ÜÊH
È[Š\œÙY
HˆPVÑ’S‘S‘ÔÎ‚ˆš[™[™ÜÈHš[™[™ÜÖÎ“PVÑ’S‘S‘ÔÈHWBˆš[™[™ÜË˜\[™
Ù\œ›Ü—Ùš[™[™Êˆ\™Ù]]œ›Ø›İÈ™\ÜÛœÙH^ÙYYYHš[™[™È[Z]‹ˆ
JBˆÛÛ[YBˆš[™[™ÜË™^[™
\œÙY
Bˆ^Ù\˜\ÙQ^Ù\[Ûˆ\È^Î‚ˆÈ™\Ù\™H[ˆ\œ›ÜˆØœÙ\˜][Ûˆ›Üˆ\Èš^Y]È™]™\‚ˆÈ™Z[\œ™]H˜Z[Y™\]Y\İ\È[ˆXœÙ[š[K‚ˆš[™[™ÜÈHš[™[™ÜÖÎ“PVÑ’S‘S‘ÔÈHWBˆš[™[™ÜË˜\[™
Ù\œ›Ü—Ùš[™[™Êˆ\™Ù]]ˆİ\J^ÊK—×Û˜[YW×ßNˆÙ^ßH‹ØÚ[YKˆ
JBˆYˆ[Šš[™[™ÜÊHˆPVÑ’S‘S‘ÔÎ‚ˆ˜Z\ÙH˜[YQ\œ›ÜŠœ›Ø›İÈ™XÛÛˆ›ÙXÙYÛÈX[Hš[™[™ÜÈŠBˆÜÙ[™ØÚ[Ü™\İ[
ÛÛ›‹Âˆœİ]\Èˆ˜ÛÛ\]H‹ˆ™š[™[™ÜÈˆÙš[™[™Ë×ÙXİ

H›Üˆš[™[™È[ˆš[™[™Ü×KˆJBˆš[˜[N‚ˆ\ÜÂˆ^Ù\˜\ÙQ^Ù\[Ûˆ\È^Î‚ˆN‚ˆÜÙ[™ØÚ[Ü™\İ[
ÛÛ›‹Âˆœİ]\Èˆ™\œ›Üˆ‹ˆ™\œ›ÜˆˆÜØY™Wİ^
ˆİ\J^ÊK—×Û˜[YW×ßNˆÙ^ßHŠKˆJBˆ^Ù\^Ù\[Û‚ˆ\ÜÂˆš[˜[N‚ˆÛÛ›‹˜ÛÜÙJ
B‚‚™YˆÙXÛÙWÙš[™[™ÜÊ˜[YNˆØš™Xİ
HOˆ\İÑš[™[™×N‚ˆYˆ›İ\Ú[œİ[˜ÙJ˜[YK\İ
HÜˆ[Š˜[YJHˆPVÑ’S‘S‘ÔÎ‚ˆ˜Z\ÙH[[YQ\œ›ÜŠœ›Ø›İÈÚ[™]\›™Y[ˆ[˜[Yš[™[™È\İŠBˆš[™[™ÜÎˆ\İÑš[™[™×HH×Bˆ›Üˆ][H[ˆ˜[YN‚ˆYˆ›İ\Ú[œİ[˜ÙJ][KXİ
HÜˆÙ]
][JHOHÑ’S‘S‘×ÒÑVTÎ‚ˆ˜Z\ÙH[[YQ\œ›ÜŠœ›Ø›İÈÚ[™]\›™YHX[›Ü›YYš[™[™ÈŠBˆYˆ
ˆ][K™Ù]
šÚ[™ŠH›İ[ˆĞSÕÑQÒÒS‘ÂˆÜˆ][K™Ù]
œÙ]™\š]HŠHOHš[™›È‚ˆÜˆ][K™Ù]
œÛİ\˜ÙHŠHOHœ™XÛÛœ›Ø›İÈ‚ˆÜˆ›İ\Ú[œİ[˜ÙJ][K™Ù]
™]HŠKXİ
BˆÜˆ›İ\Ú[œİ[˜ÙJ][K™Ù]
œ˜]×Û[™HŠKİŠBˆÜˆ[Š][VÈœ˜]×Û[™H—JHˆPVÕVˆÜˆ›İ\Ú[œİ[˜ÙJ][K™Ù]
œ™[YYX][ÛˆŠKİŠBˆÜˆ[Š][VÈœ™[YYX][Ûˆ—JHˆPVÕVˆÜˆ›İ\Ú[œİ[˜ÙJ][K™Ù]
š[\XİŠKİŠBˆÜˆ[Š][VÈš[\Xİ—JHˆPVÕVˆÜˆ›İ\Ú[œİ[˜ÙJ][K™Ù]
˜İÙHŠKİŠBˆÜˆ›İ\Ú[œİ[˜ÙJ][K™Ù]
œ™Y™\™[˜Ù\ÈŠK\İ
BˆÜˆ[J›İ\Ú[œİ[˜ÙJ™Y‹İŠHÜˆ[Š™YŠHˆPVÕV›Üˆ™Yˆ[ˆ][VÈœ™Y™\™[˜Ù\È—JBˆÜˆ›İ\Ú[œİ[˜ÙJ][K™Ù]
›ÛÚİ\Ú[ŠKİŠBˆÜˆ[Š][VÈ›ÛÚİ\Ú[—JHˆPVÕVˆÜˆ›İ\Ú[œİ[˜ÙJ][K™Ù]
œ™\]Y\İØÛÛ^ŠKXİ
BˆÜˆ
ˆ][K™Ù]
˜İœÜÈŠH\È›İ›Û™Bˆ[™
ˆ\Ú[œİ[˜ÙJ][K™Ù]
˜İœÜÈŠK›ÛÛ
BˆÜˆ›İ\Ú[œİ[˜ÙJ][K™Ù]
˜İœÜÈŠK
[›Ø]
JBˆÜˆ›İH][VÈ˜İœÜÈ—HHLˆ
Bˆ
Bˆ
N‚ˆ˜Z\ÙH[[YQ\œ›ÜŠœ›Ø›İÈÚ[™]\›™Y[ˆ[˜[Yš[™[™ÈÛÛ˜XİŠBˆš[™[™ÜË˜\[™
š[™[™Ê
Šš][JJBˆ™]\›ˆš[™[™ÜÂ‚‚˜Û\ÜÈ›Ø›İÔ™XÛÛ”›İšY\‚ˆˆˆ•Œˆ›İšY\ˆ›ÜˆHš^Y›Ø›İË[™Ú][X\È™\]Y\İËˆˆˆ‚‚ˆYˆ×Ú[š]×ÊÙ[‹
‹İÜ™K™YÚ\İNˆØ\Xš[]T™YÚ\İKØÛÜNˆØÛÜSX[˜YÙ\ŠHOˆ›Û™N‚ˆÙ[‹œİÜ™HHİÜ™BˆÙ[‹œ™YÚ\İHH™YÚ\İBˆÙ[‹œØÛÜHHØÛÜBˆÙ[‹—ÛX[šY™\İHÓPS’Q‘TÕˆÙ[‹œ™YÚ\İKœ™YÚ\İ\ŠÙ[‹—ÛX[šY™\İ
B‚ˆYˆš[™[™ÜÊÙ[ŠHOˆ\VĞØ\Xš[]SX[šY™\İ‹‹—N‚ˆ™]\›ˆ
Ù[‹—ÛX[šY™\İ
B‚ˆYˆÜ™XY[™\ÜÊÙ[ŠHOˆ›ÛÛ‚ˆ™]\›ˆYB‚ˆYˆÜ\œÚ\İÙ˜Z[\™JÙ[‹›Ø—ÚYˆİ‹Y\ÜØYÙNˆİŠHOˆ›Û™N‚ˆN‚ˆÙ[‹œİÜ™K˜\[™Û[™J›Ø—ÚYœİ\œˆ‹Y\ÜØYÙVÎ“PVÕVJBˆÙ[‹œİÜ™KœÙ]Ù˜Z[Y
›Ø—ÚYY\ÜØYÙVÎ“PVÕVJBˆ^Ù\^Ù\[Û‚ˆ\ÜÂ‚ˆYˆÜ\œÚ\İÙš[™[™ÜÊˆÙ[‹›Ø—ÚYˆİ‹š[™[™ÜÎˆ\İÑš[™[™×Kİ\Yˆ›Ø]ˆ
HOˆ\VÙ›Ø]\İÙXİÜİ‹[WWWN‚ˆ›ÜˆÙ\Kš[™[™È[ˆ[[Y\˜]Jš[™[™ÜÊN‚ˆYˆš[™[™Ëœ˜]×Û[™N‚ˆÙ[‹œİÜ™K˜\[™Û[™J›Ø—ÚYœİİ]‹š[™[™Ëœ˜]×Û[™JBˆÙ[‹œİÜ™K˜\[™Ùš[™[™Ê›Ø—ÚYš[™[™ËÙ\JBˆ\œÚ\İYHÙ[‹œİÜ™K™Ù]Ùš[™[™ÜÊ›Ø—ÚY
BˆYˆ›İ\Ú[œİ[˜ÙJ\œÚ\İY\İ
HÜˆ[Š\œÚ\İY
HOH[Šš[™[™ÜÊN‚ˆ˜Z\ÙH[[YQ\œ›ÜŠœ›Ø›İÈ]šY[˜ÙHš[™[™ÜÈY›İ\œÚ\İÛÛ\][HŠBˆ\˜][Û—ÜÈH[YK›[Û›İÛšXÊ
HHİ\YˆYˆ›İÙ[‹œİÜ™KœÙ]Ùš[š\ÚY
›Ø—ÚY\˜][Û—ÜÊN‚ˆ˜Z\ÙH[[YQ\œ›ÜŠ˜Ûİ[›İš[š\Ú›Ø›İÈ]šY[˜ÙH›ØˆŠBˆYˆ›İÙ[‹œİÜ™KœÙX[Ù[™Ú[™WİŒ—Ü›İšY\—Ü™\İ[
›Ø—ÚY
N‚ˆ˜Z\ÙH[[YQ\œ›ÜŠ˜Ûİ[›İÙX[ÛÛ\]H›İšY\ˆİ]]ŠBˆ™]\›ˆ\˜][Û—ÜË\œÚ\İY‚ˆYˆ™\ÛÛ™Wİ\ÚÊˆÙ[‹\ÚÎˆÛÜšÙ›İÕ\ÚË
‹™\]Z\™WÚ[œİ[Yˆ›ÛÛH˜[ÙKˆ
HOˆØ\Xš[]T™\ÛÛ][Û‚ˆYˆ›İ\Ú[œİ[˜ÙJ\ÚËÛÜšÙ›İÕ\ÚÊHÜˆ\ÚË˜Ø\Xš[]WÚYOHĞTP’SUWÒQ‚ˆ˜Z\ÙHØ\Xš[]U[˜]˜Z[X›JĞTP’SUWÒQ
\ÚÈØ\Xš[]HÙ\È›İX]Ú›İšY\ˆ‹
JBˆYˆ›İ\Ú[œİ[˜ÙJ\ÚËš[œ]ËXİ
HÜˆ\ÚËš[œ]Î‚ˆ˜Z\ÙHØ\Xš[]U[˜]˜Z[X›JĞTP’SUWÒQ
œ›Ø›İÈ[œ]È]\İ™H[\H‹
JBˆYˆ\ÚËš[\XİOHÙ[‹—ÛX[šY™\İš[\XİÜˆÙ]
\ÚËœ\›Z\ÜÚ[ÛœÊHOHÙ]
Ù[‹—ÛX[šY™\İœ\›Z\ÜÚ[ÛœÊN‚ˆ˜Z\ÙHØ\Xš[]U[˜]˜Z[X›JĞTP’SUWÒQ
\ÚÈ\›Z\ÜÚ[ÛœËÚ[\XİY™™\ˆœ›ÛHX[šY™\İ‹
JBˆYˆ›İİ˜[Yİ\™Ù]
\ÚË\™Ù]
N‚ˆ˜Z\ÙHØ\Xš[]U[˜]˜Z[X›JĞTP’SUWÒQ
\™Ù]]\İ™HH˜\™HÜİ˜[YHÜˆT]\˜[‹
JBˆ\™Ù]İ\HHš\‚ˆN‚ˆ\Y™\ÜËš\ØY™\ÜÊ\ÚË\™Ù]
Bˆ^Ù\˜[YQ\œ›Ü‚ˆ\™Ù]İ\HHšÜİ˜[YH‚ˆ™\ÛÛ][ÛˆHÙ[‹œ™YÚ\İKœ™\ÛÛ™JˆĞTP’SUWÒQˆØ\Xš[]T™\]Z\™[Y[Êˆ\™Ù]İ\O]\™Ù]İ\Kˆ›İØÛÛHšÈ‹ˆ˜[œÜÜUS”ÔÔ•ˆ™\]Z\™YÜ\›Z\ÜÚ[ÛœÏ\Ù[‹—ÛX[šY™\İœ\›Z\ÜÚ[ÛœËˆX^[][WÚ[\Xİ\Ù[‹—ÛX[šY™\İš[\Xİˆ™\]Z\™YÚ[œ]ÜØÚ[XO\Ù[‹—ÛX[šY™\İš[œ]ÜØÚ[XKˆ[İÙYÜ›İšY\œÏJ“Õ’QT—ÒQ
Kˆ[İÙYİ™\œÚ[ÛœÏJ“Õ’QT—Õ‘T”ÒSÓ‹
Kˆ[İÙYÙš[™Ù\œš[ÏJÙ[‹—ÛX[šY™\İ™š[™Ù\œš[
Kˆ[İÙYÜÚYWÙY™™XİÏ\Ù[‹—ÛX[šY™\İœÚYWÙY™™XİËˆ
Kˆ
BˆYˆ™\ÛÛ][Û‹›X[šY™\İ™š[™Ù\œš[OHÙ[‹—ÛX[šY™\İ™š[™Ù\œš[‚ˆ˜Z\ÙHØ\Xš[]U[˜]˜Z[X›JĞTP’SUWÒQ
œ›İšY\ˆX[šY™\İš[™Ù\œš[Ú[™ÙY‹
JBˆYˆ™\]Z\™WÚ[œİ[Y[™›İÙ[‹—Ü™XY[™\ÜÊ
N‚ˆ˜Z\ÙHØ\Xš[]U[˜]˜Z[X›JĞTP’SUWÒQ
œ›Ø›İÈ˜[œÜÜ\È›İ™XYH‹
JBˆ™]\›ˆ™\ÛÛ][Û‚‚ˆ\Ş[˜ÈYˆ\Ü]Ú
Ù[‹\ÚÎˆÛÜšÙ›İÕ\ÚÊHOˆXİÜİ‹[WN‚ˆ™\ÛÛ][ÛˆHÙ[‹œ™\ÛÛ™Wİ\ÚÊ\ÚË™\]Z\™WÚ[œİ[YUYJBˆ›Ø—ÚYH›İšY\—Ù^Xİ][Û—Ú›Ø—ÚY
\ÚÊBˆYˆÙ[‹œİÜ™K™Ù]
›Ø—ÚY
H\È›İ›Û™N‚ˆ˜Z\ÙH[[YQ\œ›ÜŠœ›Ø›İÈ]šY[˜ÙH›ØˆYÛÛ\Ú[ÛˆŠBˆÙ[‹œİÜ™K˜Ü™X]J›Ø—ÚY
BˆYˆ›İÙ[‹œİÜ™KœÙ]Üİ\Y
›Ø—ÚYĞTP’SUWÒQ\ÚË\™Ù]
N‚ˆ˜Z\ÙH[[YQ\œ›ÜŠ˜Ûİ[›İİ\›Ø›İÈ]šY[˜ÙH›ØˆŠBˆÙ[‹œİÜ™K›X\š×Ù[™Ú[™WİŒ—Ù^Xİ][Û—Ú›ØŠ›Ø—ÚY™\ÛÛ][Û‹›X[šY™\İ
Bˆİ\YH[YK›[Û›İÛšXÊ
BˆÚ[HĞ›İ[™YÕÛÜšÙ\Šˆ\ÚË\™Ù]ˆİŠÙ[‹œØÛÜKœ]œ™\ÛÛ™J
JKˆZ[Š›Ø]
\ÚË[Y[İ]ÜÊKÙ[‹—ÛX[šY™\İ[Y[İ]ÜÊKˆÛÜšÙ\—İ\™Ù]WÜ›Ø›İ×İÛÜšÙ\‹ˆ
BˆN‚ˆN‚ˆ^[ØYH]ØZ]\Ş[˜Ú[Ë×İ™XY
Ú[œ[ŠBˆ^Ù\\Ş[˜Ú[ËØ[˜Ù[Y\œ›Ü‚ˆÚ[œ™\]Y\İİ\›Z[˜][ÛŠ
Bˆ˜Z\ÙBˆYˆ^[ØY™Ù]
œİ]\ÈŠHOHœØÛÜWÙ[šYY‚ˆ˜Z\ÙH\›Z\ÜÚ[Û‘\œ›ÜŠ˜İ\œ™[ØÛÜH[šYYH›Ø›İÈÜ\˜][ÛˆŠBˆYˆ^[ØY™Ù]
œİ]\ÈŠHOH˜ÛÛ\]HˆÜˆÙ]
^[ØY
HOHÈœİ]\È‹™š[™[™ÜÈŸN‚ˆ˜Z\ÙH[[YQ\œ›ÜŠİŠ^[ØY™Ù]
™\œ›Üˆ‹š[˜[Y›Ø›İÈÚ[İ]\ÈŠJVÎ“PVÕVJBˆš[™[™ÜÈHÙXÛÙWÙš[™[™ÜÊ^[ØYÈ™š[™[™ÜÈ—JBˆ\˜][Û—ÜË\œÚ\İYH]ØZ]\Ş[˜Ú[Ë×İ™XY
ˆÙ[‹—Ü\œÚ\İÙš[™[™ÜË›Ø—ÚYš[™[™ÜËİ\Yˆ
Bˆ^Ù\\Ş[˜Ú[ËØ[˜Ù[Y\œ›Ü‚ˆÚ[œ™\]Y\İİ\›Z[˜][ÛŠ
Bˆ]ØZ]\Ş[˜Ú[Ë×İ™XY
ˆÙ[‹—Ü\œÚ\İÙ˜Z[\™K›Ø—ÚYˆØ[˜Ù[Y\œ›ÜˆÚ[›ØÙ\ÜÈ\›Z[˜][Ûˆ™\]Y\İYÈ›Ø›İÈİ]ÛÛYH›İÛÛ™š\›YY‹ˆ
Bˆ˜Z\ÙBˆ^Ù\^Ù\[Ûˆ\È^Î‚ˆY\ÜØYÙHHÜØY™Wİ^
ˆİ\J^ÊK—×Û˜[YW×ßNˆÙ^ßHŠBˆ]ØZ]\Ş[˜Ú[Ë×İ™XY
Ù[‹—Ü\œÚ\İÙ˜Z[\™K›Ø—ÚYY\ÜØYÙJBˆ˜Z\ÙBˆ™]\›ˆÂˆš›Ø—ÚYˆ›Ø—ÚYˆÛÛÚYˆĞTP’SUWÒQˆ\™Ù]ˆ\ÚË\™Ù]ˆ™^]ØÛÙHˆˆ™\˜][Û—ÜÈˆ\˜][Û—ÜËˆ™š[™[™ÜÈˆ\œÚ\İYˆœ›İšY\—ÚYˆ™\ÛÛ][Û‹›X[šY™\İœ›İšY\—ÚYˆœ›İšY\—İ™\œÚ[Ûˆˆ™\ÛÛ][Û‹›X[šY™\İœ›İšY\—İ™\œÚ[Û‹ˆ›X[šY™\İÙš[™Ù\œš[ˆ™\ÛÛ][Û‹›X[šY™\İ™š[™Ù\œš[ˆœ™YÚ\İWÙYÙ\İˆ™\ÛÛ][Û‹œ™YÚ\İWÙYÙ\İˆ˜[œÜÜˆS”ÔÔ•ˆB‚ˆYˆ[™[ÜJÙ[ŠHOˆ\İÙXİÜİ‹[WWN‚ˆ™]\›ˆŞÂˆ˜Ø\Xš[]WÚYˆĞTP’SUWÒQˆœ›İšY\—ÚYˆ“Õ’QT—ÒQˆœ›İšY\—İ™\œÚ[Ûˆˆ“Õ’QT—Õ‘T”ÒSÓ‹ˆ›X[šY™\İÙš[™Ù\œš[ˆÙ[‹—ÛX[šY™\İ™š[™Ù\œš[ˆ˜[œÜÜˆS”ÔÔ•ˆ\™Ù]İ\\Èˆ\İ
Ù[‹—ÛX[šY™\İ\™Ù]İ\\ÊKˆœ™YÚ\İWÙYÙ\İˆÙ[‹œ™YÚ\İK™YÙ\İˆœ™YÚ\İ\™YˆYKˆœÙ[XİYÙ›Ü—Ù^Xİ][ÛˆˆYKˆš[œİ[YˆYKˆ™^Xİ]X›HˆYKˆœ™XY[™\ÜÈˆš[œİ[Y‹ˆWB‚