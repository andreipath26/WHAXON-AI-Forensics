"""Bounded Engine V2 providers for standalone tech, cookie, and WAF recon.

Each provider performs exactly one scope-pinned HTTPS GET to ``/`` inside a
killable child process (reusing the pinned transport from ``http_recon_v2``)
and emits only its dedicated observation family.
"""
from __future__ import annotations

import asyncio
import ipaddress
import time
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
from .http_recon_v2 import (
    CONNECT_TIMEOUT_S,
    MAX_CHILD_OUTPUT_BYTES,
    MAX_FINDINGS,
    MAX_RESPONSE_HEADER_BYTES,
    MAX_RESPONSE_HEADERS,
    MAX_TEXT,
    PROCESS_TIMEOUT_S,
    TRANSPORT,
    _BoundedHttpsWorker,
    _checked_headers,
    _PinnedHTTPSConnection,
    _safe_text,
    _send_child_result,
    _valid_target,
)
from .provider_execution import provider_execution_job_id
from .recon_checks import (
    _COOKIE_FLAG_KNOWLEDGE,
    _TECH_MARKERS,
    _WAF_FINGERPRINTS,
    _version_from,
)
from .scope import ScopeManager
from .workflow import WorkflowTask

TECH_CAPABILITY_ID = "web.recon.tech"
TECH_PROVIDER_ID = "whaxon.recon.tech"
COOKIES_CAPABILITY_ID = "web.recon.cookies"
COOKIES_PROVIDER_ID = "whaxon.recon.cookies"
WAF_CAPABILITY_ID = "web.recon.waf"
WAF_PROVIDER_ID = "whaxon.recon.waf"
PROVIDER_VERSION = "1.0.0"

_FINDING_KEYS = {
    "kind", "severity", "source", "data", "raw_line", "remediation",
    "impact", "cvss", "cwe", "references", "lookup_hint", "request_context",
}

_MODE_CONFIG: dict[str, dict[str, Any]] = {
    "tech": {
        "capability_id": TECH_CAPABILITY_ID,
        "provider_id": TECH_PROVIDER_ID,
        "source": "recon:tech",
        "allowed_kinds": frozenset({"tech_detected", "open_port", "recon_error"}),
        "severities": ["info"],
        "description": "technology and server banner fingerprinting",
    },
    "cookies": {
        "capability_id": COOKIES_CAPABILITY_ID,
        "provider_id": COOKIES_PROVIDER_ID,
        "source": "recon:cookies",
        "allowed_kinds": frozenset({"cookie_insecure", "recon_error"}),
        "severities": ["info", "low"],
        "description": "Set-Cookie security flag auditing (Secure, HttpOnly, SameSite)",
    },
    "waf": {
        "capability_id": WAF_CAPABILITY_ID,
        "provider_id": WAF_PROVIDER_ID,
        "source": "recon:waf",
        "allowed_kinds": frozenset({"waf_detected", "recon_error"}),
        "severities": ["info"],
        "description": "WAF and CDN header/cookie fingerprinting",
    },
}


def _build_manifest(mode: str) -> CapabilityManifest:
    cfg = _MODE_CONFIG[mode]
    capability_id = cfg["capability_id"]
    provider_id = cfg["provider_id"]
    return CapabilityManifest(
        capability_id=capability_id,
        provider_id=provider_id,
        provider_version=PROVIDER_VERSION,
        transports=(TRANSPORT,),
        protocols=("https",),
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
                "tool_id": {"const": capability_id},
                "target": {"type": "string", "minLength": 1},
                "exit_code": {"type": "integer"},
                "duration_s": {"type": "number", "minimum": 0},
                "findings": {
                    "type": "array",
                    "maxItems": MAX_FINDINGS,
                    "items": {
                        "type": "object",
                        "properties": {
                            "kind": {"enum": sorted(cfg["allowed_kinds"])},
                            "severity": {"enum": cfg["severities"]},
                            "source": {"const": cfg["source"]},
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
                        "required": sorted(_FINDING_KEYS),
                        "additionalProperties": False,
                    },
                },
                "provider_id": {"const": provider_id},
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
            f"Performs {cfg['description']} from exactly one GET / over HTTPS port 443; no redirect following or HTTP fallback.",
            "The child resolves once, checks every answer against scope, and connects only to vetted numeric addresses.",
            "TLS certificate verification uses the standard trust store; response bodies are not read.",
            f"Response headers are capped at {MAX_RESPONSE_HEADERS} fields and {MAX_RESPONSE_HEADER_BYTES} bytes; child IPC output is capped at {MAX_CHILD_OUTPUT_BYTES} bytes.",
            "Only the root response is observed; passive observations do not establish exploitability.",
        ),
    )


def _response_url(host: str) -> str:
    authority = f"[{host}]" if ":" in host else host
    return f"https://{authority}/"


def _error_finding(mode: str, target: str, message: str) -> Finding:
    safe_message = _safe_text(message)
    return Finding(
        kind="recon_error",
        severity="info",
        source=_MODE_CONFIG[mode]["source"],
        data={"target": target, "error": safe_message},
        raw_line=_safe_text(f"{mode} GET {target} failed: {message}"),
    )


def _collect_mode_findings(
    mode: str, target: str, host: str, headers: list[tuple[str, str]],
) -> list[Finding]:
    url = _response_url(host)
    normalized = {name.lower(): value for name, value in headers}
    cookies = [value for name, value in headers if name.lower() == "set-cookie"]
    findings: list[Finding] = []

    if mode == "tech":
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
                    data={
                        "product": canonical,
                        "banner": _safe_text(raw, 2048),
                        "url": url,
                        "version": version,
                    },
                    raw_line=_safe_text(f"{url}: {raw}"),
                    lookup_hint=_safe_text(f"{canonical} {version}".strip()),
                ))
                if version:
                    findings.append(Finding(
                        kind="open_port",
                        severity="info",
                        source="recon:tech",
                        data={
                            "port": 443,
                            "protocol": "tcp",
                            "state": "open",
                            "service": canonical,
                            "version": _safe_text(raw, 2048),
                        },
                        raw_line=_safe_text(f"443/tcp open  https   {raw}"),
                    ))
                break
    elif mode == "cookies":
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
                        "url": url,
                        "cookie": name,
                        "missing": flag,
                        "raw": _safe_text(raw, 500),
                    },
                    raw_line=_safe_text(f"{url}: cookie '{name}' missing {flag}"),
                    remediation=_safe_text(knowledge["remediation"]),
                    impact=_safe_text(knowledge["impact"]),
                    cwe=_safe_text(knowledge["cwe"]),
                    cvss=knowledge["cvss"],
                ))
    elif mode == "waf":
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
                    data={
                        "url": url,
                        "waf": _safe_text(name, 128),
                        "evidence": evidence[:32],
                    },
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
    else:
        raise ValueError(f"unsupported recon mode: {mode}")

    if len(findings) > MAX_FINDINGS:
        raise ValueError(f"{mode} recon produced too many findings")
    return findings


def _run_single_check_worker(
    conn: Connection, target: str, scope_path: str, *, mode: str,
) -> None:
    """Resolve and scope in the child, then inspect one fixed HTTPS response."""
    try:
        if not _valid_target(target):
            _send_child_result(conn, {"status": "error", "error": f"invalid {mode} target"})
            return
        scope = ScopeManager(Path(scope_path))
        resolution = scope.resolve_for_execution(target, port=443)
        if not resolution.allowed or not resolution.addresses:
            _send_child_result(conn, {
                "status": "scope_denied",
                "reason": _safe_text(resolution.reason or "scope denied"),
            })
            return
        host = target.strip("[]").rstrip(".")
        connection = _PinnedHTTPSConnection(
            host, resolution.addresses, timeout=CONNECT_TIMEOUT_S,
        )
        response = None
        try:
            host_header = f"[{host}]" if ":" in host else host
            connection.request("GET", "/", headers={
                "Host": host_header,
                "User-Agent": "WHAXON-recon/2.0",
                "Connection": "close",
            })
            response = connection.getresponse()
            headers = _checked_headers(response.getheaders())
            findings = _collect_mode_findings(mode, target, host, headers)
            if not 200 <= int(response.status) < 300:
                findings.append(_error_finding(
                    mode, target, f"HTTPS returned status {response.status}",
                ))
            _send_child_result(conn, {
                "status": "complete",
                "findings": [finding.to_dict() for finding in findings],
            })
        finally:
            if response is not None:
                response.close()
            connection.close()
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


def _tech_worker(conn: Connection, target: str, scope_path: str) -> None:
    _run_single_check_worker(conn, target, scope_path, mode="tech")


def _cookies_worker(conn: Connection, target: str, scope_path: str) -> None:
    _run_single_check_worker(conn, target, scope_path, mode="cookies")


def _waf_worker(conn: Connection, target: str, scope_path: str) -> None:
    _run_single_check_worker(conn, target, scope_path, mode="waf")


_WORKERS = {
    "tech": _tech_worker,
    "cookies": _cookies_worker,
    "waf": _waf_worker,
}


def _decode_findings(mode: str, value: object, target: str) -> list[Finding]:
    cfg = _MODE_CONFIG[mode]
    if not isinstance(value, list) or len(value) > MAX_FINDINGS:
        raise RuntimeError(f"{mode} child returned an invalid finding list")
    findings: list[Finding] = []
    for item in value:
        if not isinstance(item, dict) or set(item) != _FINDING_KEYS:
            raise RuntimeError(f"{mode} child returned a malformed finding")
        if (
            item.get("kind") not in cfg["allowed_kinds"]
            or item.get("severity") not in cfg["severities"]
            or item.get("source") != cfg["source"]
            or not isinstance(item.get("data"), dict)
            or not isinstance(item.get("raw_line"), str)
            or len(item["raw_line"]) > MAX_TEXT
            or not isinstance(item.get("remediation"), str)
            or len(item["remediation"]) > MAX_TEXT
            or not isinstance(item.get("impact"), str)
            or len(item["impact"]) > MAX_TEXT
            or not isinstance(item.get("cwe"), str)
            or len(item["cwe"]) > MAX_TEXT
            or not isinstance(item.get("references"), list)
            or any(not isinstance(ref, str) or len(ref) > MAX_TEXT for ref in item["references"])
            or not isinstance(item.get("lookup_hint"), str)
            or len(item["lookup_hint"]) > MAX_TEXT
            or not isinstance(item.get("request_context"), dict)
            or (
                item.get("cvss") is not None
                and (
                    isinstance(item.get("cvss"), bool)
                    or not isinstance(item.get("cvss"), (int, float))
                    or not 0 <= item["cvss"] <= 10
                )
            )
        ):
            raise RuntimeError(f"{mode} child returned an invalid finding contract")
        if item["kind"] == "recon_error":
            data = item["data"]
            if set(data) != {"target", "error"} or data.get("target") != target:
                raise RuntimeError(f"{mode} child returned an invalid error observation")
        findings.append(Finding(**item))
    return findings


class _PinnedRootReconProvider:
    """Base V2 provider for single-concern root HTTPS recon checks."""

    MODE: str = ""

    def __init__(self, *, store, registry: CapabilityRegistry, scope: ScopeManager) -> None:
        self.store = store
        self.registry = registry
        self.scope = scope
        self._manifest = _build_manifest(self.MODE)
        self.registry.register(self._manifest)

    def bindings(self) -> tuple[CapabilityManifest, ...]:
        return (self._manifest,)

    def _readiness(self) -> bool:
        return True

    def _persist_failure(self, job_id: str, message: str) -> None:
        try:
            self.store.append_line(job_id, "stderr", message[:MAX_TEXT])
            self.store.set_failed(job_id, message[:MAX_TEXT])
        except Exception:
            pass

    def _persist_findings(
        self, job_id: str, findings: list[Finding], started: float,
    ) -> tuple[float, list[dict[str, Any]]]:
        for sequence, finding in enumerate(findings):
            if finding.raw_line:
                self.store.append_line(job_id, "stdout", finding.raw_line)
            self.store.append_finding(job_id, finding, sequence)
        persisted = self.store.get_findings(job_id)
        if not isinstance(persisted, list) or len(persisted) != len(findings):
            raise RuntimeError(f"{self.MODE} evidence findings did not persist completely")
        duration_s = time.monotonic() - started
        if not self.store.set_finished(job_id, 0, duration_s):
            raise RuntimeError(f"could not finish {self.MODE} evidence job")
        if not self.store.seal_engine_v2_provider_result(job_id):
            raise RuntimeError("could not seal complete provider output")
        return duration_s, persisted

    def resolve_task(
        self, task: WorkflowTask, *, require_installed: bool = False,
    ) -> CapabilityResolution:
        capability_id = self._manifest.capability_id
        if not isinstance(task, WorkflowTask) or task.capability_id != capability_id:
            raise CapabilityUnavailable(capability_id, ("task capability does not match provider",))
        if not isinstance(task.inputs, dict) or task.inputs:
            raise CapabilityUnavailable(capability_id, (f"{self.MODE} inputs must be empty",))
        if task.impact != self._manifest.impact or set(task.permissions) != set(self._manifest.permissions):
            raise CapabilityUnavailable(capability_id, ("task permissions/impact differ from manifest",))
        if not _valid_target(task.target):
            raise CapabilityUnavailable(capability_id, ("target must be a bare hostname or IP literal",))
        target_type = "ip"
        try:
            ipaddress.ip_address(task.target)
        except ValueError:
            target_type = "hostname"
        resolution = self.registry.resolve(
            capability_id,
            CapabilityRequirements(
                target_type=target_type,
                protocol="https",
                transport=TRANSPORT,
                required_permissions=self._manifest.permissions,
                maximum_impact=self._manifest.impact,
                required_input_schema=self._manifest.input_schema,
                allowed_providers=(self._manifest.provider_id,),
                allowed_versions=(self._manifest.provider_version,),
                allowed_fingerprints=(self._manifest.fingerprint,),
                allowed_side_effects=self._manifest.side_effects,
            ),
        )
        if resolution.manifest.fingerprint != self._manifest.fingerprint:
            raise CapabilityUnavailable(capability_id, ("provider manifest fingerprint changed",))
        if require_installed and not self._readiness():
            raise CapabilityUnavailable(capability_id, (f"{self.MODE} transport is not ready",))
        return resolution

    async def dispatch(self, task: WorkflowTask) -> dict[str, Any]:
        resolution = self.resolve_task(task, require_installed=True)
        capability_id = self._manifest.capability_id
        job_id = provider_execution_job_id(task)
        if self.store.get(job_id) is not None:
            raise RuntimeError(f"{self.MODE} evidence job id collision")
        self.store.create(job_id)
        if not self.store.set_started(job_id, capability_id, task.target):
            raise RuntimeError(f"could not start {self.MODE} evidence job")
        self.store.mark_engine_v2_execution_job(job_id, resolution.manifest)
        started = time.monotonic()
        child = _BoundedHttpsWorker(
            task.target,
            str(self.scope.path.resolve()),
            min(float(task.timeout_s), self._manifest.timeout_s),
            worker_target=_WORKERS[self.MODE],
        )
        try:
            try:
                payload = await asyncio.to_thread(child.run)
            except asyncio.CancelledError:
                child.request_termination()
                raise
            if payload.get("status") == "scope_denied":
                raise PermissionError(f"current scope denied the {self.MODE} operation")
            if payload.get("status") != "complete" or set(payload) != {"status", "findings"}:
                raise RuntimeError(str(payload.get("error", f"invalid {self.MODE} child status"))[:MAX_TEXT])
            findings = _decode_findings(self.MODE, payload["findings"], task.target)
            duration_s, persisted = await asyncio.to_thread(
                self._persist_findings, job_id, findings, started,
            )
        except asyncio.CancelledError:
            child.request_termination()
            await asyncio.to_thread(
                self._persist_failure, job_id,
                f"CancelledError: child process termination requested; {self.MODE} outcome not confirmed",
            )
            raise
        except Exception as exc:
            message = _safe_text(f"{type(exc).__name__}: {exc}")
            await asyncio.to_thread(self._persist_failure, job_id, message)
            raise
        return {
            "job_id": job_id,
            "tool_id": capability_id,
            "target": task.target,
            "exit_code": 0,
            "duration_s": duration_s,
            "findings": persisted,
            "provider_id": resolution.manifest.provider_id,
            "provider_version": resolution.manifest.provider_version,
            "manifest_fingerprint": resolution.manifest.fingerprint,
            "registry_digest": resolution.registry_digest,
            "transport": TRANSPORT,
        }

    def inventory(self) -> list[dict[str, Any]]:
        return [{
            "capability_id": self._manifest.capability_id,
            "provider_id": self._manifest.provider_id,
            "provider_version": self._manifest.provider_version,
            "manifest_fingerprint": self._manifest.fingerprint,
            "transport": TRANSPORT,
            "target_types": list(self._manifest.target_types),
            "registry_digest": self.registry.digest,
            "registered": True,
            "selected_for_execution": True,
            "installed": True,
            "executable": True,
            "readiness": "installed",
        }]


class TechReconProvider(_PinnedRootReconProvider):
    """Standalone V2 provider for passive HTTPS technology fingerprinting."""

    MODE = "tech"


class CookiesReconProvider(_PinnedRootReconProvider):
    """Standalone V2 provider for passive HTTPS Set-Cookie flag auditing."""

    MODE = "cookies"


class WafReconProvider(_PinnedRootReconProvider):
    """Standalone V2 provider for passive HTTPS WAF/CDN fingerprinting."""

    MODE = "waf"
