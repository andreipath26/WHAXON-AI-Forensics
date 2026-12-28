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
                raise RuntimeError("HTTPS child sent a×o8ÞÚ$z{-®éÜj×OH[ÈÛÝ\ÙOHXÛÛØÝÈ]OY]K]×Û[OWÜØYWÝ^
]×Û[JK
BYÜ\ÙWÜØÝÊÜÝÝÙN]\ËØÚ[YNÝHÈHO\ÝÑ[[×N^HÙKXÛÙJ]N\ÜÏH\XÙHB\HÜ\ÜÛÙWÝ\
ÜÝÜØÝËØÚ[YJB[[ÜÎ\ÝÑ[[×HH×BÜ[H[^Ü][\Ê
N[HH[KÝ\

BYÝ[HÜ[KÝ\ÝÚ]
ÈNÛÛ[YBÝÈH[KÝÙ\
BYÝËÝ\ÝÚ]
\Ø[ÝÎN]H[KÜ]
JVÌWKÝ\

BY]Y[]
HPVÕVZ\ÙH[YQ\ÜØÝË]^ÙYYYH^[Z]BØYWÜ]HÜØYWÝ^
]
B[[ÜË\[
Ù[[ÊØÝ×Ù\Ø[ÝÈÈ\\]ØYWÜ]KÝ\N\Ø[ÝÈÜØYWÜ]H
JB[YÝËÝ\ÝÚ]
Ú][X\NÚ][X\H[KÜ]
JVÌWKÝ\

BYÚ][X\Y[Ú][X\
HPVÕVZ\ÙH[YQ\ÜØÝËÚ][X\Y\[ÙH^ÙYYYH^[Z]BØYWÜÚ][X\HÜØYWÝ^
Ú][X\
B[[ÜË\[
Ù[[ÊØÝ×ÜÚ][X\ÜYÈ\\Ú][X\ØYWÜÚ][X\KÝ\NÚ][X\ÜØYWÜÚ][X\H
JBY[[[ÜÊHPVÑSSÔÎZ\ÙH[YQ\ÜØÝËÙXÙYÛÈX[H[[ÜÈB]\[[ÜÂYÜ\ÙWÜÚ][X\
ÜÝÝÙN]\ËØÚ[YNÝHÈHO\ÝÑ[[×N^HÙKXÛÙJ]N\ÜÏH\XÙHBÚ][X\Ý\HÜ\ÜÛÙWÝ\
ÜÝÜÚ][X\[ØÚ[YJB[[ÜÎ\ÝÑ[[×HH×BÜØÈ[ÓÐ×ÔK[[
^
VÎPVÔÒUSPTÕT×NY[ØÊHPVÕVZ\ÙH[YQ\ÜÚ][X\ØØ][Û^ÙYYYH^[Z]BØYWÛØÈHÜØYWÝ^
ØÊB[[ÜË\[
Ù[[ÊÚ][X\Ý\ÈÚ][X\Ú][X\Ý\\ØYWÛØßKÜÚ][X\Ý\NÜØYWÛØßH
JB]\[[ÜÂYÜ\]Y\ÝÙ^YÜ]
ÛÛXÝ[ÛÔ[YÐÛÛXÝ[ÛÜÝÝ]ÝHO\VÚ[]\ÈÛWNÜÝÚXY\HÞÚÜÝWHY[ÜÝ[ÙHÜÝ\ÜÛÙHHÛBNÛÛXÝ[Û\]Y\Ý
ÑU]XY\Ï^ÂÜÝÜÝÚXY\\Ù\PYÙ[ÒVÓ\XÛÛÌÛÛXÝ[ÛÛÜÙHK
B\ÜÛÙHHÛÛXÝ[ÛÙ]\ÜÛÙJ
BØÚXÚÙYÚXY\Ê\ÜÛÙKÙ]XY\Ê
JBÝ]\ÈH[
\ÜÛÙKÝ]\ÊBYÝ]\ÈÜÝ]\ÈHÌ]\Ý]\ËÛBÙHH\ÜÛÙKXY
PVÐÑWÐUTÈ
ÈJBYÝ\Ú[Ý[ÙJÙK]\ÊNZ\ÙH\Q\ÜÈÙHXY\]\YÛX]\ÈB]\Ý]\ËÙB[[NY\ÜÛÙH\ÈÝÛN\ÜÛÙKÛÜÙJ
BÈH^^Y]XÛÛXÝÈÝYÚHØ[YHY\ÜÈÙ][XYBÈ]\YH\ÛÛWÙÜÙ^XÝ][ÛÈÛÜÚ[ÈØ[ÝYÙÙ\ËÛÛXÝ[ÛÛÜÙJ
BYÜØÝ×ÝÛÜÙ\ÛÛ\Ù]ÝØÛÜWÜ]ÝHOÛN\ÛÛH[ØÛÜHÛÙK[\]Y\ÝÛHHÛÈ^YÈ]ËNYÝÝ[YÝ\Ù]
\Ù]
NÜÙ[ØÚ[Ü\Ý[
ÛÛÈÝ]\È\Ü\Ü[[YØÝÈ\Ù]JB]\ØÛÜHHØÛÜSX[YÙ\]
ØÛÜWÜ]
JB\ÛÛ][ÛHØÛÜK\ÛÛWÙÜÙ^XÝ][Û\Ù]ÜMÊBYÝ\ÛÛ][Û[ÝÙYÜÝ\ÛÛ][ÛY\ÜÙ\ÎÜÙ[ØÚ[Ü\Ý[
ÛÛÈÝ]\ÈØÛÜWÙ[YYX\ÛÛÜØYWÝ^
\ÛÛ][ÛX\ÛÛÜØÛÜH[YY_JB]\ÜÝH\Ù]Ý\
×HKÝ\
B[[ÜÎ\ÝÑ[[×HH×BNÜ][TUQTÕÔUÎØÚ[YHHÈNÝ]\ËXY\ËÙHHÜ\]Y\ÝÜ[Y
ØÛÜK\Ù]]ÈÙWÛ[Z]SPVÐÑWÐUTË×ØÛÛXÝ[ÛØÛÏWÔ[YÐÛÛXÝ[Û[YØY\ÜÙ\Ï\\ÛÛ][ÛY\ÜÙ\ÊB^Ù\
ÔÑ\Ü[Y[Ý]\ÜÛÛXÝ[Û\ÜH\È×Ù\ÜNÝ]\ËXY\ËÙHHÜ\]Y\ÝÜ[Y
ØÛÜK\Ù]]ÙWÛ[Z]SPVÐÑWÐUTÊBØÚ[YHH^Ù\\Z\ÜÚ[Û\Ü\È^Î[[ÜË\[
Ù\ÜÙ[[Ê\Ù]]Ý^ÊKJBÛÛ[YB^Ù\\ÙQ^Ù\[Û\ÈÙ\Ü[[ÜË\[
Ù\ÜÙ[[Ê\Ù]]ÎÚ×Ù\ÜNÈÚÙ\ÜHJBÛÛ[YBÈ\Ù\HHXÝ]Ø\ÈÙ[XÝYY\ÈZ[YNYÝ]\ÈÜÝ]\ÈHÌ[[ÜË\[
Ù\ÜÙ[[Ê\Ù]]ÜØÚ[YK\\
_H]\YÝ]\ÈÜÝ]\ßHØÚ[YK
JBÛÛ[YBYÙH\ÈÛN[[ÜË\[
Ù\ÜÙ[[Ê\Ù]]ÜØÚ[YK\\
_H\ÜÛÙHYÝ[ÛYHHXYXHÙHØÚ[YK
JBÛÛ[YBY[ÙJHPVÐÑWÐUTÎ[[ÜË\[
Ù\ÜÙ[[Ê\Ù]]\ÜÛÙHÙH^ÙYYYHÚP[Z]ØÚ[YK
JBÛÛ[YB\ÙYH
Ü\ÙWÜØÝÊÜÝÙKØÚ[YJBY]OHÜØÝË[ÙHÜ\ÙWÜÚ][X\
ÜÝÙKØÚ[YJB
BY[[[ÜÊH
È[\ÙY
HPVÑSSÔÎ[[ÜÈH[[ÜÖÎPVÑSSÔÈHWB[[ÜË\[
Ù\ÜÙ[[Ê\Ù]]ØÝÈ\ÜÛÙH^ÙYYYH[[È[Z]
JBÛÛ[YB[[ÜË^[
\ÙY
B^Ù\\ÙQ^Ù\[Û\È^ÎÈ\Ù\H[\ÜØÙ\][ÛÜ\È^Y]È]\ÈZ[\]HZ[Y\]Y\Ý\È[XÙ[[K[[ÜÈH[[ÜÖÎPVÑSSÔÈHWB[[ÜË\[
Ù\ÜÙ[[Ê\Ù]]Ý\J^ÊK×Û[YW×ßNÙ^ßHØÚ[YK
JBY[[[ÜÊHPVÑSSÔÎZ\ÙH[YQ\ÜØÝÈXÛÛÙXÙYÛÈX[H[[ÜÈBÜÙ[ØÚ[Ü\Ý[
ÛÛÂÝ]\ÈÛÛ\]H[[ÜÈÙ[[Ë×ÙXÝ

HÜ[[È[[[Ü×KJB[[N\ÜÂ^Ù\\ÙQ^Ù\[Û\È^ÎNÜÙ[ØÚ[Ü\Ý[
ÛÛÂÝ]\È\Ü\ÜÜØYWÝ^
Ý\J^ÊK×Û[YW×ßNÙ^ßHKJB^Ù\^Ù\[Û\ÜÂ[[NÛÛÛÜÙJ
BYÙXÛÙWÙ[[ÜÊ[YNØXÝ
HO\ÝÑ[[×NYÝ\Ú[Ý[ÙJ[YK\Ý
HÜ[[YJHPVÑSSÔÎZ\ÙH[[YQ\ÜØÝÈÚ[]\Y[[[Y[[È\ÝB[[ÜÎ\ÝÑ[[×HH×BÜ][H[[YNYÝ\Ú[Ý[ÙJ][KXÝ
HÜÙ]
][JHOHÑSS×ÒÑVTÎZ\ÙH[[YQ\ÜØÝÈÚ[]\YHX[ÜYY[[ÈBY
][KÙ]
Ú[HÝ[ÐSÕÑQÒÒSÂÜ][KÙ]
Ù]\]HHOH[ÈÜ][KÙ]
ÛÝ\ÙHHOHXÛÛØÝÈÜÝ\Ú[Ý[ÙJ][KÙ]
]HKXÝ
BÜÝ\Ú[Ý[ÙJ][KÙ]
]×Û[HKÝBÜ[][VÈ]×Û[HJHPVÕVÜÝ\Ú[Ý[ÙJ][KÙ]
[YYX][ÛKÝBÜ[][VÈ[YYX][ÛJHPVÕVÜÝ\Ú[Ý[ÙJ][KÙ]
[\XÝKÝBÜ[][VÈ[\XÝJHPVÕVÜÝ\Ú[Ý[ÙJ][KÙ]
ÝÙHKÝBÜÝ\Ú[Ý[ÙJ][KÙ]
Y\[Ù\ÈK\Ý
BÜ[JÝ\Ú[Ý[ÙJYÝHÜ[YHPVÕVÜY[][VÈY\[Ù\ÈJBÜÝ\Ú[Ý[ÙJ][KÙ]
ÛÚÝ\Ú[KÝBÜ[][VÈÛÚÝ\Ú[JHPVÕVÜÝ\Ú[Ý[ÙJ][KÙ]
\]Y\ÝØÛÛ^KXÝ
BÜ
][KÙ]
ÝÜÈH\ÈÝÛB[
\Ú[Ý[ÙJ][KÙ]
ÝÜÈKÛÛ
BÜÝ\Ú[Ý[ÙJ][KÙ]
ÝÜÈK
[Ø]
JBÜÝH][VÈÝÜÈHHL
B
B
NZ\ÙH[[YQ\ÜØÝÈÚ[]\Y[[[Y[[ÈÛÛXÝB[[ÜË\[
[[Ê
][JJB]\[[ÜÂÛ\ÜÈØÝÔXÛÛÝY\ÝY\ÜH^YØÝË[Ú][X\È\]Y\ÝËY×Ú[]×ÊÙ[
ÝÜKYÚ\ÝNØ\X[]TYÚ\ÝKØÛÜNØÛÜSX[YÙ\HOÛNÙ[ÝÜHHÝÜBÙ[YÚ\ÝHHYÚ\ÝBÙ[ØÛÜHHØÛÜBÙ[ÛX[Y\ÝHÓPSQTÕÙ[YÚ\ÝKYÚ\Ý\Ù[ÛX[Y\Ý
BY[[ÜÊÙ[HO\VÐØ\X[]SX[Y\ÝN]\
Ù[ÛX[Y\Ý
BYÜXY[\ÜÊÙ[HOÛÛ]\YBYÜ\Ú\ÝÙZ[\JÙ[ØÚYÝY\ÜØYÙNÝHOÛNNÙ[ÝÜK\[Û[JØÚYÝ\Y\ÜØYÙVÎPVÕVJBÙ[ÝÜKÙ]ÙZ[Y
ØÚYY\ÜØYÙVÎPVÕVJB^Ù\^Ù\[Û\ÜÂYÜ\Ú\ÝÙ[[ÜÊÙ[ØÚYÝ[[ÜÎ\ÝÑ[[×KÝ\YØ]
HO\VÙØ]\ÝÙXÝÜÝ[WWWNÜÙ\K[[È[[[Y\]J[[ÜÊNY[[Ë]×Û[NÙ[ÝÜK\[Û[JØÚYÝÝ][[Ë]×Û[JBÙ[ÝÜK\[Ù[[ÊØÚY[[ËÙ\JB\Ú\ÝYHÙ[ÝÜKÙ]Ù[[ÜÊØÚY
BYÝ\Ú[Ý[ÙJ\Ú\ÝY\Ý
HÜ[\Ú\ÝY
HOH[[[ÜÊNZ\ÙH[[YQ\ÜØÝÈ]Y[ÙH[[ÜÈYÝ\Ú\ÝÛÛ\][HB\][ÛÜÈH[YK[ÛÝÛXÊ
HHÝ\YYÝÙ[ÝÜKÙ]Ù[\ÚY
ØÚY\][ÛÜÊNZ\ÙH[[YQ\ÜÛÝ[Ý[\ÚØÝÈ]Y[ÙHØBYÝÙ[ÝÜKÙX[Ù[Ú[WÝÜÝY\Ü\Ý[
ØÚY
NZ\ÙH[[YQ\ÜÛÝ[ÝÙX[ÛÛ\]HÝY\Ý]]B]\\][ÛÜË\Ú\ÝYY\ÛÛWÝ\ÚÊÙ[\ÚÎÛÜÙÝÕ\ÚË
\]Z\WÚ[Ý[YÛÛH[ÙK
HOØ\X[]T\ÛÛ][ÛYÝ\Ú[Ý[ÙJ\ÚËÛÜÙÝÕ\ÚÊHÜ\ÚËØ\X[]WÚYOHÐTPSUWÒQZ\ÙHØ\X[]U[]Z[XJÐTPSUWÒQ
\ÚÈØ\X[]HÙ\ÈÝX]ÚÝY\
JBYÝ\Ú[Ý[ÙJ\ÚË[]ËXÝ
HÜ\ÚË[]ÎZ\ÙHØ\X[]U[]Z[XJÐTPSUWÒQ
ØÝÈ[]È]\ÝH[\H
JBY\ÚË[\XÝOHÙ[ÛX[Y\Ý[\XÝÜÙ]
\ÚË\Z\ÜÚ[ÛÊHOHÙ]
Ù[ÛX[Y\Ý\Z\ÜÚ[ÛÊNZ\ÙHØ\X[]U[]Z[XJÐTPSUWÒQ
\ÚÈ\Z\ÜÚ[ÛËÚ[\XÝY\ÛHX[Y\Ý
JBYÝÝ[YÝ\Ù]
\ÚË\Ù]
NZ\ÙHØ\X[]U[]Z[XJÐTPSUWÒQ
\Ù]]\ÝHH\HÜÝ[YHÜT]\[
JB\Ù]Ý\HH\N\Y\ÜË\ØY\ÜÊ\ÚË\Ù]
B^Ù\[YQ\Ü\Ù]Ý\HHÜÝ[YH\ÛÛ][ÛHÙ[YÚ\ÝK\ÛÛJÐTPSUWÒQØ\X[]T\]Z\[Y[Ê\Ù]Ý\O]\Ù]Ý\KÝØÛÛHÈ[ÜÜUSÔÔ\]Z\YÜ\Z\ÜÚ[ÛÏ\Ù[ÛX[Y\Ý\Z\ÜÚ[ÛËX^[][WÚ[\XÝ\Ù[ÛX[Y\Ý[\XÝ\]Z\YÚ[]ÜØÚ[XO\Ù[ÛX[Y\Ý[]ÜØÚ[XK[ÝÙYÜÝY\ÏJÕQTÒQ
K[ÝÙYÝ\Ú[ÛÏJÕQTÕTÒSÓ
K[ÝÙYÙ[Ù\[ÏJÙ[ÛX[Y\Ý[Ù\[
K[ÝÙYÜÚYWÙYXÝÏ\Ù[ÛX[Y\ÝÚYWÙYXÝË
K
BY\ÛÛ][ÛX[Y\Ý[Ù\[OHÙ[ÛX[Y\Ý[Ù\[Z\ÙHØ\X[]U[]Z[XJÐTPSUWÒQ
ÝY\X[Y\Ý[Ù\[Ú[ÙY
JBY\]Z\WÚ[Ý[Y[ÝÙ[ÜXY[\ÜÊ
NZ\ÙHØ\X[]U[]Z[XJÐTPSUWÒQ
ØÝÈ[ÜÜ\ÈÝXYH
JB]\\ÛÛ][Û\Þ[ÈY\Ü]Ú
Ù[\ÚÎÛÜÙÝÕ\ÚÊHOXÝÜÝ[WN\ÛÛ][ÛHÙ[\ÛÛWÝ\ÚÊ\ÚË\]Z\WÚ[Ý[YUYJBØÚYHÝY\Ù^XÝ][ÛÚØÚY
\ÚÊBYÙ[ÝÜKÙ]
ØÚY
H\ÈÝÛNZ\ÙH[[YQ\ÜØÝÈ]Y[ÙHØYÛÛ\Ú[ÛBÙ[ÝÜKÜX]JØÚY
BYÝÙ[ÝÜKÙ]ÜÝ\Y
ØÚYÐTPSUWÒQ\ÚË\Ù]
NZ\ÙH[[YQ\ÜÛÝ[ÝÝ\ØÝÈ]Y[ÙHØBÙ[ÝÜKX\×Ù[Ú[WÝÙ^XÝ][ÛÚØØÚY\ÛÛ][ÛX[Y\Ý
BÝ\YH[YK[ÛÝÛXÊ
BÚ[HÐÝ[YÕÛÜÙ\\ÚË\Ù]ÝÙ[ØÛÜK]\ÛÛJ
JKZ[Ø]
\ÚË[Y[Ý]ÜÊKÙ[ÛX[Y\Ý[Y[Ý]ÜÊKÛÜÙ\Ý\Ù]WÜØÝ×ÝÛÜÙ\
BNN^[ØYH]ØZ]\Þ[Ú[Ë×ÝXY
Ú[[B^Ù\\Þ[Ú[ËØ[Ù[Y\ÜÚ[\]Y\ÝÝ\Z[][Û
BZ\ÙBY^[ØYÙ]
Ý]\ÈHOHØÛÜWÙ[YYZ\ÙH\Z\ÜÚ[Û\ÜÝ\[ØÛÜH[YYHØÝÈÜ\][ÛBY^[ØYÙ]
Ý]\ÈHOHÛÛ\]HÜÙ]
^[ØY
HOHÈÝ]\È[[ÜÈNZ\ÙH[[YQ\ÜÝ^[ØYÙ]
\Ü[[YØÝÈÚ[Ý]\ÈJVÎPVÕVJB[[ÜÈHÙXÛÙWÙ[[ÜÊ^[ØYÈ[[ÜÈJB\][ÛÜË\Ú\ÝYH]ØZ]\Þ[Ú[Ë×ÝXY
Ù[Ü\Ú\ÝÙ[[ÜËØÚY[[ÜËÝ\Y
B^Ù\\Þ[Ú[ËØ[Ù[Y\ÜÚ[\]Y\ÝÝ\Z[][Û
B]ØZ]\Þ[Ú[Ë×ÝXY
Ù[Ü\Ú\ÝÙZ[\KØÚYØ[Ù[Y\ÜÚ[ØÙ\ÜÈ\Z[][Û\]Y\ÝYÈØÝÈÝ]ÛÛYHÝÛÛ\YY
BZ\ÙB^Ù\^Ù\[Û\È^ÎY\ÜØYÙHHÜØYWÝ^
Ý\J^ÊK×Û[YW×ßNÙ^ßHB]ØZ]\Þ[Ú[Ë×ÝXY
Ù[Ü\Ú\ÝÙZ[\KØÚYY\ÜØYÙJBZ\ÙB]\ÂØÚYØÚYÛÛÚYÐTPSUWÒQ\Ù]\ÚË\Ù]^]ØÛÙH\][ÛÜÈ\][ÛÜË[[ÜÈ\Ú\ÝYÝY\ÚY\ÛÛ][ÛX[Y\ÝÝY\ÚYÝY\Ý\Ú[Û\ÛÛ][ÛX[Y\ÝÝY\Ý\Ú[ÛX[Y\ÝÙ[Ù\[\ÛÛ][ÛX[Y\Ý[Ù\[YÚ\ÝWÙYÙ\Ý\ÛÛ][ÛYÚ\ÝWÙYÙ\Ý[ÜÜSÔÔBY[[ÜJÙ[HO\ÝÙXÝÜÝ[WWN]\ÞÂØ\X[]WÚYÐTPSUWÒQÝY\ÚYÕQTÒQÝY\Ý\Ú[ÛÕQTÕTÒSÓX[Y\ÝÙ[Ù\[Ù[ÛX[Y\Ý[Ù\[[ÜÜSÔÔ\Ù]Ý\\È\Ý
Ù[ÛX[Y\Ý\Ù]Ý\\ÊKYÚ\ÝWÙYÙ\ÝÙ[YÚ\ÝKYÙ\ÝYÚ\Ý\YYKÙ[XÝYÙÜÙ^XÝ][ÛYK[Ý[YYK^XÝ]XHYKXY[\ÜÈ[Ý[YWB