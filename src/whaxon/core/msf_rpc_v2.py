"""Typed Engine V2 bindings for the non-session Metasploit RPC surface.

The legacy MSF client remains a transport implementation.  This provider is
the only admitted route for module metadata and module execution: every call
is represented by an immutable workflow task and produces durable evidence.
"""
from __future__ import annotations

import asyncio
import json
import re
import time
from typing import Any

from .capabilities import CapabilityManifest, CapabilityRegistry, CapabilityRequirements
from .json_schema import SchemaContractError, validate_instance
from .metasploit_contract import _safe as _safe_msf_value
from .provider_execution import provider_execution_job_id
from .providers import _target_type
from .workflow import WorkflowTask

PROVIDER_ID = "whaxon.session.msf.rpc"
PROVIDER_VERSION = "v2-msf-rpc.1"
TRANSPORT = "msf_rpc_loopback"
VERSION = "session.msf.version"
MODULES = "session.msf.modules"
MODULE_LIST = "session.msf.module.list"
MODULE_INFO = "session.msf.module.info"
OPTIONS = "session.msf.module.options"
EXECUTE = "session.msf.module.execute"
PAYLOADS = "session.msf.payloads"
SESSIONS = "session.msf.sessions"
SESSION_INFO = "session.msf.session.info"
JOBS = "session.msf.jobs"
JOB_INFO = "session.msf.job.info"
JOB_STOP = "session.msf.job.stop"
HANDLER = "session.msf.handler.start"
_MODULE_RE = re.compile(r"^[A-Za-z0-9_.-]+(?:/[A-Za-z0-9_.-]+)*$")


class MsfRpcCapabilityProvider:
    def __init__(self, *, store, registry: CapabilityRegistry, scope, msf) -> None:
        self.store, self.registry, self.scope, self.msf = store, registry, scope, msf
        self._manifests: dict[str, CapabilityManifest] = {}
        common = {"type": "object", "properties": {}, "additionalProperties": False}
        session_id = {"type": "string", "pattern": "^[0-9]{1,10}$"}
        job_id = {"type": "string", "pattern": "^[0-9]{1,10}$"}
        family = {"type": "string", "enum": ["exploit", "auxiliary", "post", "payload", "encoder", "nop", "evasion"]}
        module_name = {"type": "string", "pattern": _MODULE_RE.pattern}
        module_identity = {"type": "object", "properties": {"module_type": family, "module_name": module_name}, "required": ["module_type", "module_name"], "additionalProperties": False}
        session_identity = {"type": "object", "properties": {"session_id": session_id}, "required": ["session_id"], "additionalProperties": False}
        job_identity = {"type": "object", "properties": {"job_id": job_id}, "required": ["job_id"], "additionalProperties": False}
        specs = {
            VERSION: ("Metasploit RPC version", "low", ("session.inspect",), common),
            MODULES: ("Metasploit module inventory", "low", ("session.inspect",), common),
            MODULE_LIST: ("Metasploit module family inventory", "low", ("session.inspect",), {"type": "object", "properties": {"family": family}, "required": ["family"], "additionalProperties": False}),
            MODULE_INFO: ("Metasploit module metadata", "moderate", ("session.inspect",), module_identity),
            OPTIONS: (
                "typed Metasploit module option discovery", "moderate", ("session.inspect",),
                module_identity,
            ),
            PAYLOADS: ("Metasploit payload inventory", "low", ("session.inspect",), common),
            SESSIONS: ("Metasploit live session inventory", "low", ("session.inspect",), common),
            SESSION_INFO: ("Metasploit live session metadata", "moderate", ("session.inspect",), session_identity),
            JOBS: ("Metasploit live job inventory", "low", ("session.inspect",), common),
            JOB_INFO: ("Metasploit job metadata", "moderate", ("session.inspect",), job_identity),
            JOB_STOP: ("Stop a Metasploit job", "high", ("session.job_control",), job_identity),
            EXECUTE: (
                "typed Metasploit module execution", "critical", ("session.module_execute",),
                {"type": "object", "properties": {
                    "module_type": {"type": "string", "enum": ["exploit", "auxiliary", "post"]},
                    "module_name": {"type": "string", "pattern": _MODULE_RE.pattern},
                    "options": {"type": "object"},
                    "payload": {"type": "string", "minLength": 1, "maxLength": 512},
                }, "required": ["module_type", "module_name", "options"], "additionalProperties": False},
            ),
            HANDLER: (
                "typed Metasploit payload handler", "high", ("session.handler_control",),
                {"type": "object", "properties": {
                    "payload": {"type": "string", "pattern": _MODULE_RE.pattern},
                    "options": {"type": "object"},
                }, "required": ["payload", "options"], "additionalProperties": False},
            ),
        }
        for capability, (_description, impact, permissions, schema) in specs.items():
            manifest = CapabilityManifest(
                capability_id=capability, provider_id=PROVIDER_ID,
                provider_version=PROVIDER_VERSION, transports=(TRANSPORT,),
                target_types=("hostname", "ip"), permissions=permissions,
                side_effects=("remote_session_query",) if capability in {VERSION, MODULES, MODULE_LIST, MODULE_INFO, OPTIONS, PAYLOADS, SESSIONS, SESSION_INFO, JOBS, JOB_INFO} else
                    ("remote_job_control",) if capability == JOB_STOP else
                    ("remote_handler_start", "network_traffic") if capability == HANDLER else
                    ("remote_module_execution", "target_service_logs", "network_traffic"),
                impact=impact, readiness="registered", timeout_s=180.0,
                input_schema=schema, output_schema={"type": "object", "required": ["job_id", "operation"]},
                limitations=(
                    "Requires loopback Metasploit RPC, current scope and exact plan approval.",
                    "Module execution accepts only structured RPC options; command-console injection is not supported.",
                    "Module effects are recorded as provider outcomes; uncertain remote effects require operator reconciliation.",
                ),
            )
            registry.register(manifest)
            self._manifests[capability] = manifest

    def bindings(self):
        return tuple(self._manifests[key] for key in sorted(self._manifests))

    def _resolve(self, task: WorkflowTask):
        manifest = self._manifests.get(task.capability_id)
        if manifest is None:
            raise ValueError("unsupported Metasploit RPC capability")
        if _target_type(task.target) not in manifest.target_types:
            raise ValueError("Metasploit RPC capability requires a hostname or IP target")
        try:
            validate_instance(manifest.input_schema, task.inputs, path="task.inputs")
        except SchemaContractError as exc:
            raise ValueError(str(exc)) from exc
        if task.impact != manifest.impact or set(task.permissions) != set(manifest.permissions):
            raise ValueError("task authorization metadata differs from the MSF manifest")
        if not self._loopback():
            raise ValueError("Metasploit RPC must bind to loopback")
        return self.registry.resolve(task.capability_id, CapabilityRequirements(
            transport=TRANSPORT, target_type=_target_type(task.target),
            required_permissions=manifest.permissions, maximum_impact=manifest.impact,
            allowed_providers=(PROVIDER_ID,), allowed_versions=(PROVIDER_VERSION,),
            allowed_fingerprints=(manifest.fingerprint,), allowed_side_effects=manifest.side_effects,
        ))

    def resolve_task(self, task: WorkflowTask, *, require_installed: bool = False):
        """Resolve an approved MSF RPC task through the typed V2 registry."""
        # MSF RPC is a configured service transport, not a local catalog
        # binary.  CapabilityManifest deliberately has no ``installed`` field;
        # readiness is rechecked at dispatch by the loopback/up gate.
        return self._resolve(task)

    def _loopback(self):
        import ipaddress
        host = str(getattr(getattr(self.msf, "config", None), "host", "127.0.0.1")).strip("[]").lower()
        if host in {"localhost", "127.0.0.1", "::1"}:
            return True
        try:
            return ipaddress.ip_address(host).is_loopback
        except ValueError:
            return False

    async def dispatch(self, task: WorkflowTask) -> dict[str, Any]:
        resolution = self.resolve_task(task, require_installed=True)
        if not await asyncio.to_thread(self.msf.is_up):
            raise RuntimeError("Metasploit RPC is not reachable")
        self.scope.load()
        decision = self.scope.check_for_execution(task.target)
        if not decision.allowed:
            raise PermissionError(f"MSF target is out of scope: {decision.reason}")
        job_id = provider_execution_job_id(task)
        self.store.create(job_id)
        self.store.set_started(job_id, task.capability_id, task.target)
        self.store.mark_engine_v2_execution_job(job_id, resolution.manifest)
        started = time.monotonic()
        op = task.capability_id.rsplit(".", 1)[-1]
        try:
            inputs = task.inputs
            if task.capability_id == VERSION:
                payload = {"version": await asyncio.to_thread(self.msf.version)}
            elif task.capability_id == MODULES:
                payload = await asyncio.to_thread(self.msf.module_counts)
            elif task.capability_id == MODULE_LIST:
                payload = {"family": inputs["family"], "modules": await asyncio.to_thread(self.msf.module_list, inputs["family"])}
            elif task.capability_id == MODULE_INFO:
                payload = await asyncio.to_thread(self.msf.module_info, inputs["module_type"], inputs["module_name"])
            elif task.capability_id == OPTIONS:
                payload = await asyncio.to_thread(self.msf.module_options, inputs["module_type"], inputs["module_name"])
            elif task.capability_id == PAYLOADS:
                payload = {"family": "payload", "modules": await asyncio.to_thread(self.msf.payload_list)}
            elif task.capability_id == SESSIONS:
                payload = await asyncio.to_thread(self.msf.sessions, strict=True)
            elif task.capability_id == SESSION_INFO:
                payload = await asyncio.to_thread(self.msf.session_info, inputs["session_id"])
            elif task.capability_id == JOBS:
                payload = await asyncio.to_thread(self.msf.jobs, strict=True)
            elif task.capability_id == JOB_INFO:
                payload = await asyncio.to_thread(self.msf.job_info, inputs["job_id"])
            elif task.capability_id == JOB_STOP:
                payload = {"job_id": inputs["job_id"], "stopped": await asyncio.to_thread(self.msf.stop_job, inputs["job_id"])}
            elif task.capability_id == HANDLER:
                handler_options = inputs["options"]
                if not isinstance(handler_options, dict):
                    raise ValueError("handler options must be a JSON object")
                target_values = [handler_options.get(key) for key in ("RHOST", "RHOSTS", "CHOST") if key in handler_options]
                if target_values and any(str(value).strip() != str(task.target).strip() for value in target_values):
                    raise PermissionError("handler target option does not match the approved target")
                payload = await asyncio.to_thread(self.msf.handler_start, inputs["payload"], inputs["options"], min(float(task.timeout_s), 180.0))
            else:
                options = inputs["options"]
                if not isinstance(options, dict) or any(not isinstance(k, str) for k in options):
                    raise ValueError("MSF module options must be a JSON object with string keys")
                target_values = [options.get(key) for key in ("RHOST", "RHOSTS", "CHOST") if key in options]
                if target_values and any(str(value).strip() != str(task.target).strip() for value in target_values):
                    raise PermissionError("MSF module target option does not match the approved target")
                payload = await asyncio.to_thread(
                    self.msf.execute_rpc, inputs["module_type"], inputs["module_name"],
                    options, inputs.get("payload"), min(float(task.timeout_s), 180.0),
                )
            safe_payload = _safe_msf_value(payload)
            self.store.append_line(job_id, "stdout", json.dumps(safe_payload, sort_keys=True, default=str))
            self.store.append_finding(job_id, {"kind": "msf_rpc_result", "operation": op, "data": safe_payload}, 0)
            self.store.set_finished(job_id, 0, time.monotonic() - started)
            self.store.seal_engine_v2_provider_result(job_id)
        except asyncio.CancelledError:
            self.store.set_failed(job_id, "MSF RPC task cancelled before completion")
            raise
        except Exception as exc:
            self.store.set_failed(job_id, f"MSF RPC task failed: {type(exc).__name__}: {exc}")
            raise
        return {"job_id": job_id, "operation": op, "findings": self.store.get_findings(job_id) or [],
                "provider_id": resolution.manifest.provider_id, "provider_version": resolution.manifest.provider_version,
                "manifest_fingerprint": resolution.manifest.fingerprint, "registry_digest": resolution.registry_digest,
                "transport": TRANSPORT}

    def inventory(self):
        return [{"capability_id": m.capability_id, "provider_id": m.provider_id,
                 "provider_version": m.provider_version, "manifest_fingerprint": m.fingerprint,
                 "transport": TRANSPORT, "registered": True, "installed": True,
                 "executable": True, "readiness": "registered", "authorization_required": True,
                 "smoke_tested": False, "lab_validated": False, "end_to_end_verified": False}
                for m in self.bindings()]
