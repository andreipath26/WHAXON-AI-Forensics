"""Bounded Engine V2 providers for Metasploit and SMB session operations.

These providers enforce Engine V2 plan, scope, approval, process and evidence
controls. Fixed inspection and secretsdump operations are provided here;
plan-bound SSH/WMI commands are registered by CommandSessionCapabilityProvider.
"""
from __future__ import annotations

import asyncio
import ipaddress
import json
import os
import re
import shutil
import stat
import time
import uuid
from dataclasses import replace
from typing import Any

from .capabilities import (
    CapabilityManifest,
    CapabilityRegistry,
    CapabilityRequirements,
    CapabilityResolution,
    CapabilityUnavailable,
)
from .provider_execution import provider_execution_job_id
from .providers import _target_type
from .workflow import WorkflowPlan, WorkflowTask

_COMMAND_USERNAME_RE = re.compile(r"^[A-Za-z0-9._-]{1,128}$")
_SESSION_ID_RE = re.compile(r"^[0-9]{1,10}$")
_SMB_USERNAME_RE = re.compile(r"^[A-Za-z0-9._-]{1,128}$")
_SMB_DOMAIN_LABEL_RE = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?$")


def _valid_smb_domain(domain: str) -> bool:
    return (
        isinstance(domain, str)
        and len(domain) <= 253
        and (not domain or all(_SMB_DOMAIN_LABEL_RE.fullmatch(label) for label in domain.split(".")))
    )
_SMB_SHARE_RE = re.compile(r"^[A-Za-z0-9_.$-]{1,128}$")


async def _session_call_with_reconnect(store, session_id, operation, *, retries=2):
    """Run one session operation with durable reconnect state transitions."""
    last_error = None
    for attempt in range(retries + 1):
        current = store.get_session(session_id)
        if isinstance(current, dict) and current.get("status") == "cancel_requested":
            raise asyncio.CancelledError("session operation cancellation was requested") from None
        if isinstance(current, dict) and current.get("status") in {"closed", "failed"}:
            raise RuntimeError(f"session {session_id} is not available: {current['status']}")
        try:
            result = operation()
            if hasattr(result, "__await__"):
                result = await result
            current = store.get_session(session_id)
            if isinstance(current, dict) and current.get("status") == "cancel_requested":
                raise asyncio.CancelledError("session operation cancellation was requested") from None
            if current is not None and current.get("status") == "reconnecting":
                store.reconnect_session(session_id, info=current.get("info"))
            return result
        except asyncio.CancelledError:
            try:
                store.request_session_cancellation(
                    session_id, reason="provider_operation_cancelled",
                )
            except Exception:
                pass
            raise
        except Exception as exc:
            last_error = exc
            try:
                store.transition_session(
                    session_id, "reconnecting" if attempt < retries else "failed",
                    reason="session_transport_failure",
                    error=f"{type(exc).__name__}: {exc}",
                    detail={"attempt": attempt + 1, "retries": retries},
                )
            except Exception:
                pass
            current = store.get_session(session_id)
            if isinstance(current, dict) and current.get("status") == "cancel_requested":
                raise asyncio.CancelledError("session operation cancellation was requested") from None
            if attempt < retries:
                await asyncio.sleep(min(0.25 * (2 ** attempt), 1.0))
    raise last_error


def _canonical_host(value: str) -> str:
    raw = str(value or "").strip()
    if raw.startswith("[") and "]" in raw:
        raw = raw[1:raw.index("]")]
    elif raw.count(":") == 1:
        host, port = raw.rsplit(":", 1)
        if port.isdigit():
            raw = host
    try:
        return ipaddress.ip_address(raw).compressed
    except ValueError:
        return raw.rstrip(".").lower()


class MsfSessionCapabilityProvider:
    """Bounded Engine V2 provider for fixed Metasploit session inspection.

    Accepts only fixed commands (``sysinfo``, ``getuid``, ``hashdump``) over
    loopback Metasploit RPC, re-verifies live target scope and session peer
    identity before dispatch, parses findings through ``SessionAdapter``, and
    seals the resulting evidence job.
    """

    SYSINFO = "session.msf.sysinfo"
    GETUID = "session.msf.getuid"
    HASHDUMP = "session.msf.hashdump"
    PROVIDER_ID = "whaxon.session.msf"
    PROVIDER_VERSION = "v2-msf-session.1"
    TRANSPORT = "msf_rpc_loopback"

    _OPERATIONS: dict[str, dict[str, Any]] = {
        SYSINFO: {
            "tool_id": "msf_sysinfo",
            "command": "sysinfo",
            "required_session_type": "meterpreter",
            "impact": "high",
            "permissions": ("session.inspect",),
            "side_effects": ("remote_session_query", "target_service_logs"),
            "description": "fixed Metasploit meterpreter sysinfo collection",
        },
        GETUID: {
            "tool_id": "msf_getuid",
            "command": "getuid",
            "required_session_type": "",
            "impact": "high",
            "permissions": ("session.inspect",),
            "side_effects": ("remote_session_query", "target_service_logs"),
            "description": "fixed Metasploit session current-user inspection",
        },
        HASHDUMP: {
            "tool_id": "msf_hashdump",
            "command": "hashdump",
            "required_session_type": "meterpreter",
            "impact": "critical",
            "permissions": ("session.credential_access",),
            "side_effects": ("remote_credential_access", "target_service_logs"),
            "description": "fixed Metasploit meterpreter local hashdump",
        },
    }

    def __init__(self, *, store, registry: CapabilityRegistry, scope, msf, runner) -> None:
        self.store = store
        self.registry = registry
        self.scope = scope
        self.msf = msf
        self.runner = runner
        self._manifests: dict[str, CapabilityManifest] = {}
        input_schema = {
            "type": "object",
            "properties": {
                "session_id": {
                    "type": "string",
                    "pattern": "^[0-9]{1,10}$",
                },
            },
            "required": ["session_id"],
            "additionalProperties": False,
        }
        output_schema = {
            "type": "object",
            "required": [
                "job_id", "tool_id", "session_id", "target", "exit_code",
                "findings", "provider_id", "provider_version",
                "manifest_fingerprint", "registry_digest", "transport",
            ],
        }
        for capability_id, spec in self._OPERATIONS.items():
            manifest = CapabilityManifest(
                capability_id=capability_id,
                provider_id=self.PROVIDER_ID,
                provider_version=self.PROVIDER_VERSION,
                transports=(self.TRANSPORT,),
                target_types=("hostname", "ip"),
                permissions=spec["permissions"],
                side_effects=spec["side_effects"],
                impact=spec["impact"],
                readiness="registered",
                timeout_s=60.0,
                input_schema=input_schema,
                output_schema=output_schema,
                limitations=(
                    f"Executes only {spec['description']} on an existing Metasploit session.",
                    "Requires loopback-bound Metasploit RPC, matching live session peer host, active scope, and exact plan approval.",
                    "No arbitrary session commands are accepted; uncertain outcomes require manual reconciliation.",
                ),
            )
            registry.register(manifest)
            self._manifests[capability_id] = manifest


    def bindings(self) -> tuple[CapabilityManifest, ...]:
        return tuple(self._manifests[key] for key in sorted(self._manifests))

    def _assert_loopback_rpc(self) -> None:
        rpc_host = str(getattr(getattr(self.msf, "config", None), "host", "127.0.0.1"))
        host_norm = rpc_host.strip("[]").lower().rstrip(".")
        if host_norm in {"localhost", "127.0.0.1", "::1"}:
            return
        try:
            if ipaddress.ip_address(host_norm).is_loopback:
                return
        except ValueError:
            pass
        raise ValueError("Metasploit RPC must bind to loopback")

    def resolve_task(
        self, task: WorkflowTask, *, require_installed: bool = False,
    ) -> CapabilityResolution:
        if not isinstance(task, WorkflowTask):
            raise TypeError("session task must be a WorkflowTask")
        expected = self._manifests.get(task.capability_id)
        if expected is None:
            raise CapabilityUnavailable(task.capability_id, ("unsupported MSF session operation",))
        target_type = _target_type(task.target)
        if target_type not in expected.target_types:
            raise ValueError("MSF session capability requires a hostname or IP target")
        if (
            not isinstance(task.inputs, dict)
            or set(task.inputs) != {"session_id"}
            or not isinstance(task.inputs.get("session_id"), str)
            or not _SESSION_ID_RE.fullmatch(task.inputs["session_id"])
        ):
            raise ValueError("MSF session capability requires a numeric session_id input")
        if task.impact != expected.impact or set(task.permissions) != set(expected.permissions):
            raise CapabilityUnavailable(
                task.capability_id, ("task permissions/impact differ from session manifest",),
            )
        current = next((
            item for item in self.registry.list(task.capability_id)
            if item.provider_id == expected.provider_id
            and item.provider_version == expected.provider_version
        ), None)
        if current is None or current.fingerprint != expected.fingerprint:
            raise CapabilityUnavailable(task.capability_id, ("session manifest binding changed",))
        return self.registry.resolve(
            task.capability_id,
            CapabilityRequirements(
                transport=self.TRANSPORT,
                target_type=target_type,
                required_permissions=tuple(task.permissions),
                maximum_impact=task.impact,
                allowed_providers=(expected.provider_id,),
                allowed_versions=(expected.provider_version,),
                allowed_fingerprints=(expected.fingerprint,),
                allowed_side_effects=expected.side_effects,
            ),
        )

    async def dispatch(self, task: WorkflowTask) -> dict[str, Any]:
        resolution = self.resolve_task(task, require_installed=True)
        expected = resolution.manifest
        spec = self._OPERATIONS[task.capability_id]
        session_id = task.inputs["session_id"]

        self._assert_loopback_rpc()
        self.scope.load()
        decision = self.scope.check_for_execution(task.target)
        if not decision.allowed:
            raise PermissionError(f"MSF session target is out of scope: {decision.reason}")

        is_up = await asyncio.to_thread(self.msf.is_up)
        if not is_up:
            raise RuntimeError("Metasploit RPC is not reachable")
        sessions = await asyncio.to_thread(self.msf.sessions)
        if not isinstance(sessions, dict) or session_id not in sessions:
            raise ValueError(f"Metasploit session {session_id} not found")
        info = sessions[session_id] or {}
        live_host = (
            info.get("target_host") or info.get("session_host")
            or info.get("tunnel_peer") or info.get("peer_host")
        )
        if not live_host:
            raise ValueError(f"Metasploit session {session_id} has no verifiable peer host")
        if _canonical_host(str(live_host)) != _canonical_host(task.target):
            raise ValueError(
                f"Metasploit session {session_id} peer host does not match task target"
            )
        live_decision = self.scope.check_for_execution(_canonical_host(str(live_host)))
        if not live_decision.allowed:
            raise PermissionError(f"Metasploit session peer is out of scope: {live_decision.reason}")

        actual_type = str(info.get("type") or "")
        self.store.upsert_session(
            session_id, _canonical_host(str(live_host)), actual_type or "unknown", info,
            transport="msf",
        )

        required_type = spec["required_session_type"]
        if required_type and actual_type != required_type:
            raise ValueError(
                f"Metasploit session {session_id} is type {actual_type!r}; "
                f"{task.capability_id} requires {required_type!r}"
            )

        job_id = provider_execution_job_id(task)
        if self.store.get(job_id) is not None:
            raise RuntimeError("session evidence job id collision")
        self.store.create(job_id)
        if not self.store.set_started(job_id, task.capability_id, task.target):
            raise RuntimeError("could not start MSF session evidence job")
        self.store.mark_engine_v2_execution_job(job_id, expected)
        started = time.monotonic()
        timeout_s = min(float(task.timeout_s), expected.timeout_s)

        try:
            output = await _session_call_with_reconnect(
                self.store, session_id,
                lambda: self.runner.execute_session_transport(
                    "msf", session_id, spec["command"], timeout_s,
                    expected_host=task.target, client=self.msf,
                ),
            )
            text = str(output or "")
            from ..adapters import get_adapter

            adapter = get_adapter(spec["tool_id"])
            lines = [("stdout", line) for line in text.splitlines()]
            for _stream, line in lines:
                self.store.append_line(job_id, "stdout", line)
            parsed_findings = (
                adapter.parse(lines, ctx={"session_id": session_id, "target": task.target})
                if adapter is not None else []
            )
            for seq, finding in enumerate(parsed_findings):
                self.store.append_finding(job_id, finding, seq)
            persisted = self.store.get_findings(job_id)
            if not isinstance(persisted, list) or len(persisted) != len(parsed_findings):
                raise RuntimeError("MSF session findings did not persist completely")
            duration_s = time.monotonic() - started
            if not self.store.set_finished(job_id, 0, duration_s):
                raise RuntimeError("could not finish MSF session evidence job")
            if not self.store.seal_engine_v2_provider_result(job_id):
                raise RuntimeError("could not seal complete MSF session output")
        except asyncio.CancelledError:
            try:
                self.store.set_failed(job_id, "MSF session task cancelled before sealing evidence")
            except Exception:
                pass
            raise
        except Exception as exc:
            try:
                self.store.set_failed(job_id, f"MSF session task failed: {type(exc).__name__}: {exc}")
            except Exception:
                pass
            raise
        return {
            "job_id": job_id,
            "tool_id": task.capability_id,
            "session_id": session_id,
            "durable_session_identity": self.store.get_session(session_id)["durable_identity"],
            "target": task.target,
            "exit_code": 0,
            "duration_s": duration_s,
            "findings": persisted,
            "provider_id": expected.provider_id,
            "provider_version": expected.provider_version,
            "manifest_fingerprint": expected.fingerprint,
            "registry_digest": resolution.registry_digest,
            "transport": self.TRANSPORT,
        }

    def inventory(self) -> list[dict[str, Any]]:
        rpc_reachable = False
        active_session_count = 0
        failure_reason = ""
        try:
            self._assert_loopback_rpc()
            rpc_reachable = bool(self.msf.is_up())
            if rpc_reachable:
                sessions = self.msf.sessions()
                active_session_count = len(sessions) if isinstance(sessions, dict) else 0
        except Exception as exc:
            failure_reason = type(exc).__name__
        runtime_ready = rpc_reachable and active_session_count > 0
        return [
            {
                "capability_id": manifest.capability_id,
                "catalog_tool_id": {
                    self.SYSINFO: "msf_sysinfo", self.GETUID: "msf_getuid",
                    self.HASHDUMP: "msf_hashdump",
                }.get(manifest.capability_id, ""),
                "provider_id": manifest.provider_id,
                "provider_version": manifest.provider_version,
                "manifest_fingerprint": manifest.fingerprint,
                "transport": self.TRANSPORT,
                "target_types": list(manifest.target_types),
                "registry_digest": self.registry.digest,
                "registered": True,
                "installed": rpc_reachable,
                "executable": runtime_ready,
                "readiness": "installed" if runtime_ready else "registered" if rpc_reachable else "blocked",
                "reason": (
                    "loopback_msf_rpc_ready_with_active_sessions" if runtime_ready
                    else "metasploit_rpc_reachable_no_active_sessions" if rpc_reachable
                    else "metasploit_rpc_unavailable_or_not_loopback"
                ),
                "rpc_reachable": rpc_reachable,
                "active_session_count": active_session_count,
                "readiness_error_type": failure_reason,
                "authorization_required": True,
                "smoke_tested": False,
                "lab_validated": False,
                "end_to_end_verified": False,
            }
            for manifest in self.bindings()
        ]


class SmbSessionCapabilityProvider:
    """Bounded Engine V2 provider for SMB shares, directory listing, and secretsdump.

    Uses ToolRunner transports with credentials kept out of plan inputs and argv,
    rechecks exact target/port scope, parses findings through registered adapters,
    and seals task-linked evidence.
    """

    SHARES = "session.smb.shares"
    LIST = "session.smb.list"
    SECRETS_DUMP = "session.smb.secretsdump"
    IMPACKET_ALIAS = "tool.impacket"
    SECRETS_CAPABILITIES = frozenset({SECRETS_DUMP, IMPACKET_ALIAS})
    PROVIDER_ID = "whaxon.session.smb"
    PROVIDER_VERSION = "v2-smb-session.2"
    TRANSPORT = "smb_session"
    BINARY = "impacket-smbclient"
    SECRETSDUMP_BINARY = "impacket-secretsdump"

    def __init__(self, *, store, registry: CapabilityRegistry, scope, runner) -> None:
        self.store = store
        self.registry = registry
        self.scope = scope
        self.runner = runner
        self._manifests: dict[str, CapabilityManifest] = {}
        output_schema = {
            "type": "object",
            "required": [
                "job_id", "tool_id", "session_id", "target", "exit_code",
                "findings", "provider_id", "provider_version",
                "manifest_fingerprint", "registry_digest", "transport",
            ],
        }
        specs = (
            (
                self.SHARES,
                "fixed SMB share enumeration",
                {
                    "type": "object",
                    "properties": {
                        "username": {"type": "string", "pattern": "^[A-Za-z0-9._-]{1,128}$"},
                        "port": {"type": "integer", "minimum": 1, "maximum": 65535},
                    },
                    "required": ["username"],
                    "additionalProperties": False,
                },
            ),
            (
                self.LIST,
                "bounded SMB share root directory listing",
                {
                    "type": "object",
                    "properties": {
                        "username": {"type": "string", "pattern": "^[A-Za-z0-9._-]{1,128}$"},
                        "share": {"type": "string", "pattern": "^[A-Za-z0-9_.$-]{1,128}$"},
                        "port": {"type": "integer", "minimum": 1, "maximum": 65535},
                    },
                    "required": ["username", "share"],
                    "additionalProperties": False,
                },
            ),
        )
        for capability_id, description, input_schema in specs:
            manifest = CapabilityManifest(
                capability_id=capability_id,
                provider_id=self.PROVIDER_ID,
                provider_version=self.PROVIDER_VERSION,
                transports=(self.TRANSPORT,),
                target_types=("hostname", "ip"),
                permissions=("session.inspect",),
                side_effects=("network_traffic", "remote_session_query", "target_service_logs"),
                impact="high",
                readiness="registered",
                timeout_s=60.0,
                input_schema=input_schema,
                output_schema=output_schema,
                limitations=(
                    f"Executes only {description} via impacket-smbclient.",
                    "Requires impacket-smbclient installed, WHAXON_SMB_PASS set in environment (never in workflow plan inputs), active scope, and exact plan approval.",
                    "Uncertain outcomes require manual reconciliation.",
                ),
            )
            registry.register(manifest)
            self._manifests[capability_id] = manifest

        secrets_input_schema = {
            "type": "object",
            "properties": {
                "username": {"type": "string", "pattern": "^[A-Za-z0-9._-]{1,128}$"},
                "mode": {"type": "string", "enum": ["default_remote", "ntds_ntlm"]},
            },
            "required": ["username", "mode"],
            "additionalProperties": False,
        }
        secrets_manifest = CapabilityManifest(
            capability_id=self.SECRETS_DUMP,
            provider_id=self.PROVIDER_ID,
            provider_version=self.PROVIDER_VERSION,
            transports=(self.TRANSPORT,),
            target_types=("hostname", "ip"),
            permissions=("session.credential_extract",),
            side_effects=(
                "network_traffic", "remote_credential_material_access",
                "target_service_logs", "sensitive_evidence",
            ),
            impact="critical",
            readiness="registered",
            timeout_s=300.0,
            input_schema=secrets_input_schema,
            output_schema=output_schema,
            limitations=(
                "Runs fixed default_remote or ntds_ntlm secretsdump against the approved SMB endpoint on TCP/445.",
                "Credentials are read from WHAXON_SMB_PASS and WHAXON_SMB_DOMAIN and passed via stdin; they are never plan inputs or argv.",
                "Complete raw output is sealed as task-bound encrypted evidence; failures, timeout, cancellation, and truncation keep their non-success status and partial seal.",
                "Requires enabled scope, exact critical-impact approval, and an operator-managed sensitive-vault key.",
            ),
        )
        registry.register(secrets_manifest)
        self._manifests[self.SECRETS_DUMP] = secrets_manifest
        # The maintained impacket catalog row invokes only secretsdump. Expose
        # that catalog identity as a strict alias of the same typed provider.
        catalog_manifest = replace(secrets_manifest, capability_id=self.IMPACKET_ALIAS)
        registry.register(catalog_manifest)
        self._manifests[self.IMPACKET_ALIAS] = catalog_manifest

    def bindings(self) -> tuple[CapabilityManifest, ...]:
        return tuple(self._manifests[key] for key in sorted(self._manifests))

    def _binary_installed(self) -> bool:
        return shutil.which(self.BINARY) is not None

    @staticmethod
    def _credentials_ready() -> bool:
        import os

        password = os.environ.get("WHAXON_SMB_PASS", "")
        domain = os.environ.get("WHAXON_SMB_DOMAIN", "")
        return (
            bool(password)
            and not any(ch in password for ch in "\r\n\0")
            and _valid_smb_domain(domain)
        )

    def resolve_task(
        self, task: WorkflowTask, *, require_installed: bool = False,
    ) -> CapabilityResolution:
        if not isinstance(task, WorkflowTask):
            raise TypeError("SMB session task must be a WorkflowTask")
        expected = self._manifests.get(task.capability_id)
        if expected is None:
            raise CapabilityUnavailable(task.capability_id, ("unsupported SMB session operation",))
        target_type = _target_type(task.target)
        if target_type not in expected.target_types:
            raise ValueError("SMB session capability requires a hostname or IP target")
        if not isinstance(task.inputs, dict):
            raise ValueError("SMB session inputs must be an object")
        username = task.inputs.get("username")
        if not isinstance(username, str) or not _SMB_USERNAME_RE.fullmatch(username):
            raise ValueError("SMB session username is invalid")
        if task.capability_id in self.SECRETS_CAPABILITIES:
            if set(task.inputs) != {"username", "mode"}:
                raise ValueError("secretsdump accepts only username and a fixed mode")
            mode = task.inputs.get("mode")
            if not isinstance(mode, str) or mode not in {"default_remote", "ntds_ntlm"}:
                raise ValueError("secretsdump mode must be default_remote or ntds_ntlm")
        else:
            port = task.inputs.get("port")
            if port is not None and (type(port) is not int or not 1 <= port <= 65535):
                raise ValueError("SMB session port must be an integer between 1 and 65535")
            if task.capability_id == self.LIST:
                share = task.inputs.get("share")
                if not isinstance(share, str) or not _SMB_SHARE_RE.fullmatch(share):
                    raise ValueError("SMB share name is invalid")
                if set(task.inputs) - {"username", "share", "port"}:
                    raise ValueError("unexpected inputs for SMB share list")
            elif set(task.inputs) - {"username", "port"}:
                raise ValueError("unexpected inputs for SMB share enumeration")
        if task.impact != expected.impact or set(task.permissions) != set(expected.permissions):
            raise CapabilityUnavailable(
                task.capability_id, ("task permissions/impact differ from SMB manifest",),
            )
        current = next((
            item for item in self.registry.list(task.capability_id)
            if item.provider_id == expected.provider_id
            and item.provider_version == expected.provider_version
        ), None)
        if current is None or current.fingerprint != expected.fingerprint:
            raise CapabilityUnavailable(task.capability_id, ("SMB session manifest binding changed",))
        resolution = self.registry.resolve(
            task.capability_id,
            CapabilityRequirements(
                transport=self.TRANSPORT,
                target_type=target_type,
                required_permissions=tuple(task.permissions),
                maximum_impact=task.impact,
                allowed_providers=(expected.provider_id,),
                allowed_versions=(expected.provider_version,),
                allowed_fingerprints=(expected.fingerprint,),
                allowed_side_effects=expected.side_effects,
            ),
        )
        if require_installed:
            binary = (
                self.SECRETSDUMP_BINARY if task.capability_id in self.SECRETS_CAPABILITIES
                else self.BINARY
            )
            if shutil.which(binary) is None:
                raise RuntimeError(f"required tool is not installed: {binary}")
            if not self._credentials_ready():
                raise RuntimeError("SMB capabilities require a valid WHAXON_SMB_PASS credential")
            if task.capability_id in self.SECRETS_CAPABILITIES and not self._sensitive_vault_key_ready():
                raise RuntimeError("secretsdump requires a safe operator-managed sensitive-vault key")
        return resolution

    def _sensitive_vault_key_ready(self) -> bool:
        key_name = os.environ.get("WHAXON_SENSITIVE_VAULT_KEY_FILE")
        if not key_name:
            return False
        try:
            key_path = os.path.abspath(key_name)
            info = os.stat(key_path, follow_symlinks=False)
        except OSError:
            return False
        return (
            stat.S_ISREG(info.st_mode)
            and info.st_uid == os.geteuid()
            and info.st_nlink == 1
            and stat.S_IMODE(info.st_mode) in {0o400, 0o600}
            and info.st_size == 32
        )

    def _readiness(self, manifest: CapabilityManifest) -> dict[str, Any]:
        binary = (
            self.SECRETSDUMP_BINARY
            if manifest.capability_id in self.SECRETS_CAPABILITIES else self.BINARY
        )
        installed = shutil.which(binary) is not None
        is_secretsdump = manifest.capability_id in self.SECRETS_CAPABILITIES
        credentials_configured = self._credentials_ready()
        sensitive_evidence_ready = self._sensitive_vault_key_ready() if is_secretsdump else None
        operational = (
            installed
            and credentials_configured is not False
            and sensitive_evidence_ready is not False
        )
        return {
            "installed": installed,
            "executable": installed,
            "credentials_configured": credentials_configured,
            "sensitive_evidence_key_ready": sensitive_evidence_ready,
            "readiness": (
                "installed" if operational
                else "blocked" if installed else "registered"
            ),
            "reason": (
                ("requires_smb_credentials_scope_approval_and_sensitive_vault_key" if is_secretsdump
                 else "requires_smb_credentials_scope_and_approval")
                if installed and operational
                else "sensitive_evidence_key_missing_or_unsafe"
                if installed and sensitive_evidence_ready is False
                else "credential_missing_or_invalid"
                if installed and credentials_configured is False
                else "binary_not_installed"
            ),
            "authorization_required": True,
        }

    async def dispatch(self, task: WorkflowTask) -> dict[str, Any]:
        resolution = self.resolve_task(task, require_installed=True)
        expected = resolution.manifest
        self.scope.load()
        username = task.inputs["username"]
        host = _canonical_host(task.target)
        port = 445 if task.capability_id in self.SECRETS_CAPABILITIES else task.inputs.get("port")
        scoped_target = (
            f"[{host}]:{port}" if port is not None and ":" in host
            else f"{host}:{port}" if port is not None else host
        )
        decision = self.scope.check_for_execution(scoped_target)
        if not decision.allowed:
            raise PermissionError(f"SMB session target is out of scope: {decision.reason}")

        session_id = f"smb:{username}@{host}" + (f":{port}" if port is not None else "")
        self.store.upsert_session(
            session_id, host, "smb", {
                "username": username, "port": port, "transport": "smb",
            }, transport="smb",
        )
        if task.capability_id == self.SHARES:
            command = "shares"
            adapter_id = "smb_shares"
        elif task.capability_id == self.LIST:
            share = task.inputs["share"]
            command = f"use {share}\nls"
            adapter_id = "smb_ls"
        else:
            command = task.inputs["mode"]
            adapter_id = "impacket"

        job_id = provider_execution_job_id(task)
        if self.store.get(job_id) is not None:
            raise RuntimeError("SMB session evidence job id collision")
        self.store.create(job_id)
        if not self.store.set_started(job_id, task.capability_id, task.target):
            raise RuntimeError("could not start SMB session evidence job")
        self.store.mark_engine_v2_execution_job(job_id, expected)
        started = time.monotonic()
        timeout_s = min(float(task.timeout_s), expected.timeout_s)

        exit_code = 0
        partial_artifact = None
        partial_context = None
        attempt_id = None
        cancelled_process = False
        try:
            if task.capability_id in self.SECRETS_CAPABILITIES:
                result = await _session_call_with_reconnect(
                    self.store, session_id,
                    lambda: self.runner.execute_session_transport(
                        "smb", session_id, command, timeout_s,
                    ),
                )
                text = str(result or "")
                exit_code = int(getattr(result, "exit_code", 0))
                cancelled_process = bool(getattr(result, "cancelled", False))
                # Encrypt the complete output before any line or finding reaches JobStore.
                attempt_id = getattr(task, "_attempt_id", None)
                if not isinstance(attempt_id, str) or not attempt_id:
                    raise RuntimeError("secretsdump requires an active workflow attempt identity")
                attempt = self.store.workflow_attempt_context(attempt_id)
                if not isinstance(attempt, dict):
                    raise RuntimeError("secretsdump workflow attempt is not active")
                from .sensitive_vault import SensitiveEvidenceVault

                vault_root = self.store.path.parent / "sensitive-evidence"
                vault = SensitiveEvidenceVault(vault_root)
                artifact = vault.store(
                    text.encode("utf-8", errors="replace"),
                    job_id=job_id,
                    plan_id=attempt["plan_id"],
                    task_id=attempt["task_id"],
                    attempt_id=attempt["attempt_id"],
                    target=attempt["target"],
                    purpose="impacket-secretsdump",
                    provider_id=expected.provider_id,
                    provider_version=expected.provider_version,
                    manifest_fingerprint=expected.fingerprint,
                )
                partial_artifact = artifact
                partial_context = {
                    "job_id": job_id,
                    "plan_id": attempt["plan_id"],
                    "task_id": attempt["task_id"],
                    "task_key": attempt["task_key"],
                    "attempt_id": attempt["attempt_id"],
                    "target": attempt["target"],
                    "capability_id": task.capability_id,
                    "provider_id": expected.provider_id,
                    "provider_version": expected.provider_version,
                    "manifest_fingerprint": expected.fingerprint,
                }
                account_names = set()
                for output_line in text.splitlines():
                    match = re.match(r"^([^\\/:]+)[\\/]([^:]+):[0-9]+:", output_line)
                    if match:
                        account_names.add(match.group(2).casefold())
                user_count = len(account_names)
                context = {
                    "job_id": job_id,
                    "attempt_id": attempt["attempt_id"],
                    "plan_id": attempt["plan_id"],
                    "task_id": attempt["task_id"],
                    "task_key": attempt["task_key"],
                    "target": attempt["target"],
                    "capability_id": task.capability_id,
                    "purpose": "impacket-secretsdump",
                    "provider_id": expected.provider_id,
                    "provider_version": expected.provider_version,
                    "manifest_fingerprint": expected.fingerprint,
                }
                evidence_note = json.dumps(
                    {"artifact": artifact, "context": context},
                    sort_keys=True, separators=(",", ":"),
                )
                self.store.add_evidence(
                    job_id, "sensitive_evidence", artifact["artifact_id"],
                    path=artifact["path"], note=evidence_note,
                )
                output_truncated = bool(getattr(result, "output_truncated", False))
                capture_status = (
                    "partial" if exit_code != 0 or cancelled_process or text.startswith("[error]")
                    else "complete"
                )
                if output_truncated:
                    capture_status = "truncated"
                summary = (
                    f"secretsdump capture_status={capture_status}; "
                    f"artifact={artifact['artifact_id']}; "
                    f"ciphertext_sha256={artifact['ciphertext_sha256']}; "
                    f"accounts={user_count}; exit_code={exit_code}"
                )
                lines = [("stdout", summary)]
                self.store.append_line(job_id, "stdout", summary)
                self.store.append_finding(job_id, {
                    "kind": "sensitive_credential_material",
                    "severity": "critical",
                    "source": "impacket-secretsdump",
                    "data": {
                        "artifact_id": artifact["artifact_id"],
                        "ciphertext_sha256": artifact["ciphertext_sha256"],
                        "account_count": user_count,
                        "attempt_id": attempt_id,
                        "capture_status": capture_status,
                        "exit_code": exit_code,
                        "output_truncated": output_truncated,
                    },
                    "raw_line": "",
                    "impact": "Secretsdump output was captured as encrypted evidence; inspect the separate operation outcome status.",
                }, 0)
                expected_finding_count = 1
            else:
                result = await _session_call_with_reconnect(
                    self.store, session_id,
                    lambda: self.runner.execute_session_transport(
                        "smb", session_id, command, timeout_s,
                    ),
                )
                text = str(result or "")
                exit_code = int(getattr(result, "exit_code", 0))
                from ..adapters import get_adapter

                adapter = get_adapter(adapter_id)
                lines = [("stdout", line) for line in text.splitlines()]
                for _stream, line in lines:
                    self.store.append_line(job_id, "stdout", line)
                if exit_code != 0 or text.startswith("[error]"):
                    raise RuntimeError(text or f"SMB provider exited with status {exit_code}")
                parsed_findings = (
                    adapter.parse(
                        lines,
                        ctx={"session_id": session_id, "target": task.target, "argv": []},
                    )
                    if adapter is not None else []
                )
                for seq, finding in enumerate(parsed_findings):
                    self.store.append_finding(job_id, finding, seq)
                expected_finding_count = len(parsed_findings)
            failed_process = text.startswith("[error]") or exit_code != 0 or cancelled_process
            if failed_process:
                if cancelled_process:
                    raise asyncio.CancelledError
                raise RuntimeError(f"SMB provider exited with status {exit_code}")
            persisted = self.store.get_findings(job_id)
            if not isinstance(persisted, list) or len(persisted) != expected_finding_count:
                raise RuntimeError("SMB session findings did not persist completely")
            duration_s = time.monotonic() - started
            if not self.store.set_finished(job_id, exit_code, duration_s):
                raise RuntimeError("could not finish SMB session evidence job")
            if not self.store.seal_engine_v2_provider_result(job_id):
                raise RuntimeError("could not seal complete SMB session output")
        except asyncio.CancelledError:
            self.store.set_failed(job_id, "SMB session task cancelled before sealing evidence")
            if partial_artifact is not None and partial_context is not None:
                if not self.store.record_terminal_partial_evidence_seal(
                    attempt_id, job_id, partial_artifact, partial_context,
                ):
                    raise RuntimeError("could not seal partial secretsdump evidence") from None
            raise
        except Exception as exc:
            self.store.set_failed(
                job_id, f"SMB session task failed: {type(exc).__name__}: {exc}",
            )
            if partial_artifact is not None and partial_context is not None:
                if not self.store.record_terminal_partial_evidence_seal(
                    attempt_id, job_id, partial_artifact, partial_context,
                ):
                    raise RuntimeError("could not seal partial secretsdump evidence") from exc
            raise
        return {
            "job_id": job_id,
            "tool_id": task.capability_id,
            "session_id": session_id,
            "durable_session_identity": self.store.get_session(session_id)["durable_identity"],
            "target": task.target,
            "exit_code": exit_code,
            "duration_s": duration_s,
            "findings": persisted,
            "provider_id": expected.provider_id,
            "provider_version": expected.provider_version,
            "manifest_fingerprint": expected.fingerprint,
            "registry_digest": resolution.registry_digest,
            "transport": self.TRANSPORT,
        }

    def inventory(self) -> list[dict[str, Any]]:
        return [
            {
                "capability_id": manifest.capability_id,
                "catalog_tool_id": {
                    self.SHARES: "smb_shares", self.LIST: "smb_ls",
                    self.SECRETS_DUMP: "impacket", self.IMPACKET_ALIAS: "impacket",
                }.get(manifest.capability_id, ""),
                "provider_id": manifest.provider_id,
                "provider_version": manifest.provider_version,
                "manifest_fingerprint": manifest.fingerprint,
                "transport": self.TRANSPORT,
                "target_types": list(manifest.target_types),
                "registry_digest": self.registry.digest,
                "registered": True,
                **self._readiness(manifest),
                "smoke_tested": False,
                "lab_validated": False,
                "end_to_end_verified": False,
            }
            for manifest in self.bindings()
        ]


class CommandSessionCapabilityProvider:
    """Plan-bound SSH and WMI command execution with durable output evidence.

    Each command is part of the immutable workflow plan and requires exact task
    approval. SSH keys/agent state and WMI passwords remain in the operator
    environment; credential values are never accepted as workflow inputs.
    """

    SSH = "session.ssh.command"
    WMI = "session.wmi.command"
    SSH_IDENTITY = "session.ssh.identity"
    SSH_SYSTEM_INFO = "session.ssh.system_info"
    SSH_HOSTNAME = "session.ssh.hostname"
    WMI_IDENTITY = "session.wmi.identity"
    WMI_SYSTEM_INFO = "session.wmi.system_info"
    WMI_HOSTNAME = "session.wmi.hostname"
    PROVIDER_ID = "whaxon.session.command"
    PROVIDER_VERSION = "v2-command-session.2"
    # The command capability is retained for compatibility with the existing
    # reviewed transport.  The fixed operations below are the preferred typed
    # parity surface: callers select an operation, never a command string.
    _TOOLS = {
        SSH: ("ssh_cmd", "ssh", "ssh", None),
        WMI: ("wmi_exec", "wmi", "impacket-wmiexec", None),
        SSH_IDENTITY: ("ssh_cmd", "ssh", "ssh", "id"),
        SSH_SYSTEM_INFO: ("ssh_cmd", "ssh", "ssh", "uname -a"),
        SSH_HOSTNAME: ("ssh_cmd", "ssh", "ssh", "hostname"),
        WMI_IDENTITY: ("wmi_exec", "wmi", "impacket-wmiexec", "whoami"),
        WMI_SYSTEM_INFO: ("wmi_exec", "wmi", "impacket-wmiexec", "systeminfo"),
        WMI_HOSTNAME: ("wmi_exec", "wmi", "impacket-wmiexec", "hostname"),
    }

    FIXED_OPERATIONS = frozenset(
        capability_id for capability_id, spec in _TOOLS.items()
        if spec[3] is not None
    )

    def __init__(self, *, store, registry: CapabilityRegistry, scope, runner, suppress_legacy_followup=None) -> None:
        self.store = store
        self.registry = registry
        self.scope = scope
        self.runner = runner
        self._suppress_legacy_followup = suppress_legacy_followup
        self._manifests = {}
        for capability_id, (_tool, transport, _binary, fixed_command) in self._TOOLS.items():
            properties = {
                "username": {"type": "string", "pattern": "^[A-Za-z0-9._-]{1,128}$"},
                "port": {"type": "integer", "minimum": 1, "maximum": 65535},
            }
            required = ["username"]
            if fixed_command is None:
                properties["command"] = {
                    "type": "string", "minLength": 1, "maxLength": 8192,
                }
                required.append("command")
            if transport == "wmi":
                # The exact Windows DCOM dynamic RPC window is part of the
                # approved task digest. It must match the target's configured
                # RPC range; no implicit/all-port allowance is created.
                properties.update({
                    "rpc_port_min": {"type": "integer", "minimum": 1, "maximum": 65535},
                    "rpc_port_max": {"type": "integer", "minimum": 1, "maximum": 65535},
                })
                required.extend(["rpc_port_min", "rpc_port_max"])
            input_schema = {
                "type": "object",
                "properties": properties,
                "required": required,
                "additionalProperties": False,
            }
            manifest = CapabilityManifest(
                capability_id=capability_id,
                provider_id=self.PROVIDER_ID,
                provider_version=self.PROVIDER_VERSION,
                transports=(transport,),
                target_types=("hostname", "ip"),
                permissions=("session.command",) if fixed_command is None else ("session.inspect",),
                side_effects=(
                    ("network_traffic", "remote_command_execution", "target_system_state", "target_service_logs")
                    if fixed_command is None else
                    ("network_traffic", "remote_session_query", "target_service_logs")
                ),
                impact="critical" if fixed_command is None else "moderate",
                readiness="registered",
                timeout_s=300.0,
                input_schema=input_schema,
                output_schema={
                    "type": "object",
                    "required": [
                        "job_id", "tool_id", "session_id", "target", "command",
                        "findings", "provider_id", "provider_version",
                        "manifest_fingerprint", "registry_digest", "transport",
                    ],
                },
                limitations=(
                    (
                        f"Executes only the fixed, read-only operation {fixed_command!r}."
                        if fixed_command is not None else
                        "Executes the exact command bound into the approved workflow plan."
                    ),
                    "Requires current scope, exact task approval, and operator-managed credentials.",
                    "SSH uses the operator's configured OpenSSH credentials; WMI reads WHAXON_WMI_PASS or WHAXON_SMB_PASS from the process environment.",
                    (
                        "Commands can change remote system state; output and command provenance are retained as evidence."
                        if fixed_command is None else
                        "The fixed operation is observational and does not accept caller-supplied command text."
                    ),
                ),
            )
            registry.register(manifest)
            self._manifests[capability_id] = manifest

    def bindings(self) -> tuple[CapabilityManifest, ...]:
        return tuple(self._manifests[key] for key in sorted(self._manifests))

    def resolve_task(self, task: WorkflowTask, *, require_installed: bool = False):
        if not isinstance(task, WorkflowTask):
            raise TypeError("session command task must be a WorkflowTask")
        expected = self._manifests.get(task.capability_id)
        if expected is None:
            raise CapabilityUnavailable(task.capability_id, ("unsupported command session operation",))
        if _target_type(task.target) not in expected.target_types:
            raise ValueError("session command requires a hostname or IP target")
        if not isinstance(task.inputs, dict):
            raise ValueError("session command inputs must be an object")
        username = task.inputs.get("username")
        fixed_command = self._TOOLS[task.capability_id][3]
        command = task.inputs.get("command") if fixed_command is None else fixed_command
        port = task.inputs.get("port")
        rpc_port_min = task.inputs.get("rpc_port_min")
        rpc_port_max = task.inputs.get("rpc_port_max")
        if not isinstance(username, str) or not _COMMAND_USERNAME_RE.fullmatch(username):
            raise ValueError("session command username is invalid")
        if not isinstance(command, str) or not command.strip() or len(command) > 8192 or "\0" in command:
            raise ValueError("session command must be non-empty text of at most 8192 characters")
        if port is not None and (type(port) is not int or not 1 <= port <= 65535):
            raise ValueError("session command port must be an integer from 1 to 65535")
        if self._TOOLS[task.capability_id][1] == "wmi":
            if (type(rpc_port_min) is not int or type(rpc_port_max) is not int
                    or not 1 <= rpc_port_min <= rpc_port_max <= 65535
                    or rpc_port_max - rpc_port_min + 1 > 16384):
                raise ValueError("WMI requires an explicit RPC port range of at most 16384 ports")
            allowed_inputs = {"username", "port", "rpc_port_min", "rpc_port_max"}
            if fixed_command is None:
                allowed_inputs.add("command")
        else:
            if rpc_port_min is not None or rpc_port_max is not None:
                raise ValueError("RPC port ranges are only valid for WMI")
            allowed_inputs = {"username", "port"}
            if fixed_command is None:
                allowed_inputs.add("command")
        if set(task.inputs) - allowed_inputs:
            raise ValueError("unexpected session command input")
        if task.impact != expected.impact or set(task.permissions) != set(expected.permissions):
            raise CapabilityUnavailable(task.capability_id, ("task permissions/impact differ from session manifest",))
        current = next((
            item for item in self.registry.list(task.capability_id)
            if item.provider_id == expected.provider_id
            and item.provider_version == expected.provider_version
        ), None)
        if current is None or current.fingerprint != expected.fingerprint:
            raise CapabilityUnavailable(task.capability_id, ("session command manifest binding changed",))
        resolution = self.registry.resolve(
            task.capability_id,
            CapabilityRequirements(
                transport=expected.transports[0],
                target_type=_target_type(task.target),
                required_permissions=expected.permissions,
                maximum_impact=expected.impact,
                allowed_providers=(expected.provider_id,),
                allowed_versions=(expected.provider_version,),
                allowed_fingerprints=(expected.fingerprint,),
                allowed_side_effects=expected.side_effects,
            ),
        )
        _tool_id, _transport, binary, _fixed_command = self._TOOLS[task.capability_id]
        if require_installed and shutil.which(binary) is None:
            raise RuntimeError(f"required tool is not installed: {binary}")
        return resolution

    async def dispatch(self, task: WorkflowTask) -> dict[str, Any]:
        resolution = self.resolve_task(task, require_installed=True)
        expected = resolution.manifest
        self.scope.load()
        decision = self.scope.check_for_execution(task.target)
        if not decision.allowed:
            raise PermissionError(f"session command target is out of scope: {decision.reason}")
        host = _canonical_host(task.target)
        username = task.inputs["username"]
        port = task.inputs.get("port")
        transport = expected.transports[0]
        session_id = f"{transport}:{username}@{host}" + (f":{port}" if port is not None else "")
        self.store.upsert_session(
            session_id, host, transport, {
                "username": username, "port": port, "transport": transport,
            }, transport=transport,
        )
        tool_id = self._TOOLS[task.capability_id][0]
        command = self._TOOLS[task.capability_id][3] or task.inputs["command"]
        job_id = provider_execution_job_id(task)
        if self.store.get(job_id) is not None:
            raise RuntimeError("session command evidence job id collision")
        # Establish the durable evidence job before invoking any provider
        # effect. ToolRunner.run_in_session emits JobStarted only after the
        # remote command returns, which left SSH/WMI failures/crashes with
        # only an ownership marker and no terminal job record.
        target_label = f"session:{session_id}"
        self.store.create(job_id)
        if not self.store.set_started(job_id, tool_id, target_label):
            raise RuntimeError("could not start session command evidence job")
        self.store.mark_engine_v2_execution_job(job_id, expected)
        timeout_s = min(float(task.timeout_s), expected.timeout_s)
        if self._suppress_legacy_followup is not None:
            self._suppress_legacy_followup(job_id)
        try:
            returned_id = await _session_call_with_reconnect(
                self.store, session_id,
                lambda: self.runner.execute_session_transport(
                    transport=transport,
                    session_id=session_id,
                    operation=command,
                    timeout_s=timeout_s,
                    tool_id=tool_id,
                    job_id=job_id,
                    task_context=task,
                ),
            )
        except asyncio.CancelledError:
            self.store.set_failed(job_id, "session command task cancelled before completion")
            raise
        except Exception as exc:
            self.store.set_failed(job_id, f"session command failed: {type(exc).__name__}: {exc}")
            raise
        if returned_id != job_id:
            raise RuntimeError("session runner returned a mismatched execution identity")
        await asyncio.sleep(0)
        job = self.store.get(job_id)
        if (
            not isinstance(job, dict) or job.get("id") != job_id
            or job.get("tool") != tool_id or job.get("target") != target_label
        ):
            raise RuntimeError("persisted session command job identity does not match the approved task")
        if job.get("error"):
            raise RuntimeError(f"session command failed: {job['error']}")
        findings = self.store.get_findings(job_id)
        if not isinstance(findings, list):
            raise RuntimeError("session command findings could not be read from durable storage")
        if not self.store.seal_engine_v2_provider_result(job_id):
            raise RuntimeError("session command result could not be sealed")
        return {
            "job_id": job_id,
            "tool_id": tool_id,
            "session_id": session_id,
            "durable_session_identity": self.store.get_session(session_id)["durable_identity"],
            "target": task.target,
            "command": command,
            "exit_code": job.get("exit_code"),
            "exit_code_semantics": "local transport-client process; remote command exit status is not available for SSH/WMI",
            "duration_s": job.get("duration_s"),
            "findings": findings,
            "provider_id": expected.provider_id,
            "provider_version": expected.provider_version,
            "manifest_fingerprint": expected.fingerprint,
            "registry_digest": resolution.registry_digest,
            "transport": transport,
        }

    def inventory(self) -> list[dict[str, Any]]:
        rows = []
        for capability_id, manifest in sorted(self._manifests.items()):
            binary = self._TOOLS[capability_id][2]
            installed = shutil.which(binary) is not None
            rows.append({
                "capability_id": capability_id,
                "provider_id": manifest.provider_id,
                "provider_version": manifest.provider_version,
                "manifest_fingerprint": manifest.fingerprint,
                "transport": manifest.transports[0],
                "target_types": list(manifest.target_types),
                "registry_digest": self.registry.digest,
                "registered": True,
                "installed": installed,
                "executable": installed,
                "readiness": "installed" if installed else "registered",
                "reason": "installed_unverified" if installed else "binary_not_installed",
                "authorization_required": True,
                "smoke_tested": False,
                "lab_validated": False,
                "end_to_end_verified": False,
                "qualification_status": "not_qualified",
            })
        return rows


def propose_session_command_workflow_plan(
    core, *, mission_id: str, plan_id: str, target: str,
    transport: str, username: str, command: str, port: int | None = None,
    rpc_port_min: int | None = None, rpc_port_max: int | None = None,
) -> dict[str, Any]:
    """Prepare a plan-bound SSH/WMI command proposal; never save or execute it."""
    for name, value in (("mission_id", mission_id), ("plan_id", plan_id)):
        if not isinstance(value, str) or not value.strip() or value != value.strip():
            return {"status": "blocked", "reason": f"{name} must be normalized non-empty text"}
    if transport not in {"ssh", "wmi"}:
        return {"status": "blocked", "reason": "transport must be ssh or wmi"}
    try:
        host = _canonical_host(target)
        if _target_type(host) not in {"hostname", "ip"}:
            raise ValueError("target must be a hostname or IP")
        if not isinstance(username, str) or not _COMMAND_USERNAME_RE.fullmatch(username):
            raise ValueError("username is invalid")
        if not isinstance(command, str) or not command.strip() or len(command) > 8192 or "\0" in command:
            raise ValueError("command must be non-empty text of at most 8192 characters")
        if port is not None and (type(port) is not int or not 1 <= port <= 65535):
            raise ValueError("port must be an integer from 1 to 65535")
        if transport == "wmi":
            if (type(rpc_port_min) is not int or type(rpc_port_max) is not int
                    or not 1 <= rpc_port_min <= rpc_port_max <= 65535
                    or rpc_port_max - rpc_port_min + 1 > 16384):
                raise ValueError("WMI requires an explicit RPC port range of at most 16384 ports")
        elif rpc_port_min is not None or rpc_port_max is not None:
            raise ValueError("RPC port ranges are only valid for WMI")
    except (TypeError, ValueError) as exc:
        return {"status": "blocked", "reason": str(exc)}
    if core.store.get_mission(mission_id) is None:
        return {"status": "blocked", "reason": f"unknown mission: {mission_id}"}
    try:
        core.scope.load()
        decision = core.scope.check_for_execution(host)
    except Exception:
        return {"status": "blocked", "reason": "session command scope preflight failed"}
    if not getattr(decision, "allowed", False):
        return {"status": "blocked", "reason": "target is outside current scope"}
    capability_id = (
        CommandSessionCapabilityProvider.SSH if transport == "ssh"
        else CommandSessionCapabilityProvider.WMI
    )
    try:
        manifest = core.providers.manifest_for(capability_id)
        inputs: dict[str, Any] = {"username": username, "command": command}
        if port is not None:
            inputs["port"] = port
        if transport == "wmi":
            inputs["rpc_port_min"] = rpc_port_min
            inputs["rpc_port_max"] = rpc_port_max
        task = WorkflowTask(
            id="task-1", capability_id=capability_id, target=host,
            inputs=inputs, permissions=manifest.permissions, impact=manifest.impact,
            timeout_s=manifest.timeout_s,
            idempotency_key=uuid.uuid5(
                uuid.NAMESPACE_URL,
                f"whaxon:session-command:{mission_id}:{plan_id}",
            ).hex,
        )
        resolution = core.providers.resolve_task(task, require_installed=True)
    except (LookupError, TypeError, ValueError, RuntimeError) as exc:
        return {"status": "blocked", "reason": f"session command provider is not ready: {exc}"}
    plan = WorkflowPlan(
        mission_id=mission_id,
        metadata={"provider_bindings": {"task-1": {
            "provider_id": manifest.provider_id,
            "provider_version": manifest.provider_version,
            "manifest_fingerprint": manifest.fingerprint,
        }}},
        tasks=(task,),
    )
    return {
        "status": "proposed", "plan_id": plan_id, "plan": plan.to_dict(),
        "digest": plan.digest, "capability_id": capability_id,
        "provider_id": manifest.provider_id, "provider_version": manifest.provider_version,
        "manifest_fingerprint": manifest.fingerprint,
        "registry_digest": resolution.registry_digest,
        "execution_submitted": False, "approval_granted": False,
    }


def propose_fixed_session_workflow_plan(
    core, *, mission_id: str, plan_id: str, target: str, operation: str,
    username: str, port: int | None = None,
    rpc_port_min: int | None = None, rpc_port_max: int | None = None,
) -> dict[str, Any]:
    """Prepare a proposal for a fixed read-only SSH/WMI operation.

    This facade intentionally has no command parameter.  It maps a reviewed
    operation identity to its provider manifest and then uses the same saved
    plan, approval, queue, and scheduler path as every other V2 capability.
    """
    if operation not in CommandSessionCapabilityProvider.FIXED_OPERATIONS:
        return {"status": "blocked", "reason": "unsupported fixed session operation"}
    spec = CommandSessionCapabilityProvider._TOOLS[operation]
    transport = spec[1]
    if not isinstance(username, str) or not _COMMAND_USERNAME_RE.fullmatch(username):
        return {"status": "blocked", "reason": "username is invalid"}
    inputs: dict[str, Any] = {"username": username}
    if port is not None:
        inputs["port"] = port
    if transport == "wmi":
        inputs.update({"rpc_port_min": rpc_port_min, "rpc_port_max": rpc_port_max})
    elif rpc_port_min is not None or rpc_port_max is not None:
        return {"status": "blocked", "reason": "RPC port ranges are only valid for WMI"}
    try:
        manifest = core.providers.manifest_for(operation)
        task = WorkflowTask(
            id="task-1", capability_id=operation, target=_canonical_host(target),
            inputs=inputs, permissions=manifest.permissions, impact=manifest.impact,
            timeout_s=manifest.timeout_s,
            idempotency_key=uuid.uuid5(
                uuid.NAMESPACE_URL, f"whaxon:fixed-session:{mission_id}:{plan_id}",
            ).hex,
        )
        if core.store.get_mission(mission_id) is None:
            return {"status": "blocked", "reason": f"unknown mission: {mission_id}"}
        core.scope.load()
        decision = core.scope.check_for_execution(task.target)
        if not decision.allowed:
            return {"status": "blocked", "reason": "target is outside current scope"}
        resolution = core.providers.resolve_task(task, require_installed=True)
    except (LookupError, TypeError, ValueError, RuntimeError) as exc:
        return {"status": "blocked", "reason": f"fixed session provider is not ready: {exc}"}
    plan = WorkflowPlan(
        mission_id=mission_id,
        metadata={"provider_bindings": {"task-1": {
            "provider_id": manifest.provider_id,
            "provider_version": manifest.provider_version,
            "manifest_fingerprint": manifest.fingerprint,
        }}},
        tasks=(task,),
    )
    return {
        "status": "proposed", "plan_id": plan_id, "plan": plan.to_dict(),
        "digest": plan.digest, "capability_id": operation,
        "provider_id": manifest.provider_id,
        "provider_version": manifest.provider_version,
        "manifest_fingerprint": manifest.fingerprint,
        "registry_digest": resolution.registry_digest,
        "execution_submitted": False, "approval_granted": False,
    }
