"""Typed Engine V2 operations for Metasploit session networking.

Port-forward and pivot discovery are session operations, not web-server
privileges.  This provider makes their inputs, scope, approval, durable job
identity and evidence lifecycle explicit.
"""
from __future__ import annotations

import asyncio
import json
from typing import Any

from .autopivot import detect
from .capabilities import (
    CapabilityManifest,
    CapabilityRegistry,
    CapabilityRequirements,
    CapabilityResolution,
    CapabilityUnavailable,
)
from .json_schema import SchemaContractError, validate_instance
from .portfwd import Forward, add_forward, list_live, remove_forward
from .provider_execution import provider_execution_job_id
from .providers import _target_type
from .session_v2 import _canonical_host, _session_call_with_reconnect
from .workflow import WorkflowTask


class MsfNetworkCapabilityProvider:
    PROVIDER_ID = "whaxon.session.msf.network"
    PROVIDER_VERSION = "v2-msf-network.1"
    TRANSPORT = "msf_rpc_loopback"
    LIST = "session.msf.portfwd.list"
    ADD = "session.msf.portfwd.add"
    REMOVE = "session.msf.portfwd.remove"
    PIVOT = "session.msf.pivot.detect"
    ROUTES = "session.msf.routes.list"
    PIVOTS = "session.msf.pivots.detect"

    _SPECS = {
        LIST: ("list", "read_only", ("session.inspect",), ("remote_session_query",)),
        ADD: ("add", "high", ("session.network_pivot",), ("remote_command", "network_traffic")),
        REMOVE: ("remove", "high", ("session.network_pivot",), ("remote_command",)),
        PIVOT: ("pivot", "moderate", ("session.inspect",), ("remote_session_query",)),
        ROUTES: ("routes", "read_only", ("session.inspect",), ("remote_session_query",)),
        PIVOTS: ("pivot", "moderate", ("session.inspect",), ("remote_session_query",)),
    }

    def __init__(self, *, store, registry: CapabilityRegistry, scope, msf) -> None:
        self.store, self.registry, self.scope, self.msf = store, registry, scope, msf
        self._manifests = {}
        schemas = {
            self.LIST: {"type": "object", "properties": {"session_id": {"type": "string", "pattern": "^[0-9]{1,10}$"}}, "required": ["session_id"], "additionalProperties": False},
            self.ADD: {"type": "object", "properties": {"session_id": {"type": "string", "pattern": "^[0-9]{1,10}$"}, "lport": {"type": "integer", "minimum": 1, "maximum": 65535}, "rhost": {"type": "string", "minLength": 1, "maxLength": 253}, "rport": {"type": "integer", "minimum": 1, "maximum": 65535}, "label": {"type": "string", "maxLength": 200}}, "required": ["session_id", "lport", "rhost", "rport"], "additionalProperties": False},
            self.REMOVE: {"type": "object", "properties": {"session_id": {"type": "string", "pattern": "^[0-9]{1,10}$"}, "lport": {"type": "integer", "minimum": 1, "maximum": 65535}}, "required": ["session_id", "lport"], "additionalProperties": False},
            self.PIVOT: {"type": "object", "properties": {"session_id": {"type": "string", "pattern": "^[0-9]{1,10}$"}}, "required": ["session_id"], "additionalProperties": False},
            self.ROUTES: {"type": "object", "properties": {"session_id": {"type": "string", "pattern": "^[0-9]{1,10}$"}}, "required": ["session_id"], "additionalProperties": False},
            self.PIVOTS: {"type": "object", "properties": {"session_id": {"type": "string", "pattern": "^[0-9]{1,10}$"}}, "required": ["session_id"], "additionalProperties": False},
        }
        for capability, (_operation, impact, permissions, effects) in self._SPECS.items():
            manifest = CapabilityManifest(
                capability_id=capability, provider_id=self.PROVIDER_ID,
                provider_version=self.PROVIDER_VERSION, transports=(self.TRANSPORT,),
                target_types=("hostname", "ip"), permissions=permissions,
                side_effects=effects, impact=impact, readiness="registered",
                timeout_s=60.0, input_schema=schemas[capability],
                output_schema={"type": "object", "required": ["job_id", "operation", "session_id"]},
                limitations=("Requires loopback Metasploit RPC and a live, scope-matching session.", "Port-forward add/remove and pivot discovery require plan approval."),
            )
            registry.register(manifest)
            self._manifests[capability] = manifest

    def bindings(self):
        return tuple(self._manifests.values())

    def resolve_task(self, task: WorkflowTask, *, require_installed: bool = False) -> CapabilityResolution:
        if not isinstance(task, WorkflowTask):
            raise TypeError("MSF network task must be a WorkflowTask")
        expected = self._manifests.get(task.capability_id)
        if expected is None:
            raise CapabilityUnavailable(task.capability_id, ("unsupported MSF network operation",))
        if _target_type(task.target) not in expected.target_types:
            raise ValueError("MSF network capability requires a hostname or IP target")
        try:
            validate_instance(expected.input_schema, task.inputs, path="task.inputs")
        except SchemaContractError as exc:
            raise CapabilityUnavailable(task.capability_id, (str(exc),)) from exc
        if str(task.inputs.get("session_id")) != str(task.inputs.get("session_id", "")).strip():
            raise ValueError("session_id must be normalized text")
        if task.impact != expected.impact or set(task.permissions) != set(expected.permissions):
            raise CapabilityUnavailable(task.capability_id, ("task permissions/impact differ from manifest",))
        return self.registry.resolve(task.capability_id, CapabilityRequirements(
            transport=self.TRANSPORT, target_type=_target_type(task.target),
            required_permissions=tuple(task.permissions), maximum_impact=task.impact,
            allowed_providers=(expected.provider_id,), allowed_versions=(expected.provider_version,),
            allowed_fingerprints=(expected.fingerprint,), allowed_side_effects=expected.side_effects,
        ))

    async def dispatch(self, task: WorkflowTask) -> dict[str, Any]:
        resolution = self.resolve_task(task, require_installed=True)
        session_id = str(task.inputs["session_id"])
        self.scope.load()
        decision = self.scope.check_for_execution(task.target)
        if not decision.allowed:
            raise PermissionError(f"MSF session target is out of scope: {decision.reason}")
        if not await asyncio.to_thread(self.msf.is_up):
            raise RuntimeError("Metasploit RPC is not reachable")
        sessions = await asyncio.to_thread(self.msf.sessions)
        if session_id not in sessions:
            raise ValueError(f"Metasploit session {session_id} not found")
        info = sessions[session_id] or {}
        live_host = info.get("target_host") or info.get("session_host") or info.get("tunnel_peer") or info.get("peer_host")
        if not live_host or _canonical_host(str(live_host)) != _canonical_host(task.target):
            raise PermissionError("Metasploit session peer does not match the approved target")
        stored = self.store.get_session(session_id)
        if not isinstance(stored, dict) or stored.get("status") != "open":
            raise PermissionError("Metasploit session has no active durable identity")
        if _canonical_host(str(stored.get("host", ""))) != _canonical_host(str(live_host)):
            raise PermissionError("Metasploit session identity changed since approval")
        job_id = provider_execution_job_id(task)
        self.store.create(job_id)
        if not self.store.set_started(job_id, task.capability_id, task.target):
            raise RuntimeError("could not start MSF network evidence job")
        self.store.mark_engine_v2_execution_job(job_id, resolution.manifest)
        operation = self._SPECS[task.capability_id][0]
        try:
            if operation == "list":
                payload = await _session_call_with_reconnect(
                    self.store, session_id,
                    lambda: asyncio.to_thread(list_live, self.msf, session_id),
                )
            elif operation == "add":
                target = str(task.inputs["rhost"])
                remote = self.scope.check_for_execution(target)
                if not remote.allowed:
                    raise PermissionError(f"port-forward destination is out of scope: {remote.reason}")
                forward = await _session_call_with_reconnect(
                    self.store, session_id,
                    lambda: asyncio.to_thread(
                        add_forward, self.msf, session_id, int(task.inputs["lport"]),
                        target, int(task.inputs["rport"]), str(task.inputs.get("label", "")),
                    ),
                )
                payload = forward.to_dict()
            elif operation == "remove":
                payload = await _session_call_with_reconnect(
                    self.store, session_id,
                    lambda: asyncio.to_thread(
                        remove_forward, self.msf,
                        Forward(session_id=session_id, lport=int(task.inputs["lport"]), rhost="", rport=0),
                    ),
                )
            elif operation == "routes":
                payload = await _session_call_with_reconnect(
                    self.store, session_id,
                    lambda: asyncio.to_thread(list_live, self.msf, session_id),
                )
            else:
                payload = await _session_call_with_reconnect(
                    self.store, session_id,
                    lambda: asyncio.to_thread(detect, self.msf, session_id),
                )
            self.store.append_line(job_id, "stdout", json.dumps(payload, sort_keys=True))
            self.store.append_finding(job_id, {"kind": "msf_network_operation", "operation": operation, "session_id": session_id, "result": payload}, 0)
            if not self.store.set_finished(job_id, 0, 0.0):
                raise RuntimeError("could not finish MSF network evidence job")
            if not self.store.seal_engine_v2_provider_result(job_id):
                raise RuntimeError("could not seal MSF network provider result")
        except asyncio.CancelledError:
            self.store.set_failed(job_id, "MSF network task cancelled before sealing evidence")
            raise
        except Exception as exc:
            self.store.set_failed(job_id, f"MSF network task failed: {type(exc).__name__}: {exc}")
            raise
        return {"job_id": job_id, "operation": operation, "session_id": session_id, "findings": self.store.get_findings(job_id) or [], "provider_id": resolution.manifest.provider_id, "provider_version": resolution.manifest.provider_version, "manifest_fingerprint": resolution.manifest.fingerprint, "registry_digest": resolution.registry_digest, "transport": self.TRANSPORT}

    def inventory(self):
        return [{"capability_id": m.capability_id, "provider_id": m.provider_id, "provider_version": m.provider_version, "manifest_fingerprint": m.fingerprint, "transport": self.TRANSPORT, "registered": True, "installed": True, "executable": True, "readiness": "registered", "authorization_required": True, "smoke_tested": False, "lab_validated": False, "end_to_end_verified": False} for m in self.bindings()]
