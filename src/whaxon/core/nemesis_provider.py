"""Engine V2 provider for tightly bounded Nemesis packet probes."""
from __future__ import annotations

import asyncio
import ipaddress
import shutil
import uuid
from typing import Any

from .capabilities import CapabilityManifest, CapabilityRegistry, CapabilityRequirements
from .provider_execution import provider_execution_job_id
from .workflow import WorkflowPlan, WorkflowTask

CAPABILITY_ID = "network.packet.inject"
PROVIDER_ID = "whaxon.nemesis"
_PROVIDER_VERSION = "1.0.0"
_PROTOCOLS = ("tcp", "udp", "icmp", "dns", "dhcp", "igmp", "ip", "ospf", "rip", "arp", "rarp", "ethernet")
_UPSTREAM_PROTOCOLS = (
    "arp", "rarp", "dns", "dhcp", "ethernet", "icmp", "igmp", "ip", "ospf", "rip",
    "tcp", "udp",
)
_MANIFEST_INPUT = {
    "type": "object",
    "properties": {
        "packet_spec": {"type": "object"},
        # Legacy form remains accepted for existing saved plans.
        "protocol": {"type": "string", "enum": list(_PROTOCOLS)},
        "destination_port": {"type": "integer", "minimum": 1, "maximum": 65535},
    },
    "additionalProperties": False,
}

def _validate_inputs(inputs: dict[str, Any], target: str) -> dict[str, Any]:
    from ..adapters.nemesis import normalize_nemesis_packet_spec

    if not isinstance(inputs, dict):
        raise ValueError("Nemesis inputs must be an object")
    if "packet_spec" in inputs:
        if set(inputs) != {"packet_spec"}:
            raise ValueError("packet_spec cannot be combined with legacy Nemesis fields")
        packet_spec = inputs["packet_spec"]
    else:
        if set(inputs) - {"protocol", "destination_port"}:
            raise ValueError("unexpected Nemesis input")
        packet_spec = {key: value for key, value in inputs.items()}
    return normalize_nemesis_packet_spec(packet_spec, target)

def _validate_target(target: str) -> str:
    if not isinstance(target, str) or target != target.strip():
        raise ValueError("target must be normalized text")
    try:
        address = ipaddress.IPv4Address(target)
    except ipaddress.AddressValueError as exc:
        raise ValueError("Nemesis requires a literal IPv4 target") from exc
    if str(address) != target:
        raise ValueError("target must use canonical IPv4 notation")
    return target


class NemesisProvider:
    """A brokered Engine V2 capability; manifests never grant execution."""

    def __init__(self, *, runner, store, registry: CapabilityRegistry, scope, suppress_legacy_followup=None) -> None:
        self.runner = runner
        self.store = store
        self.registry = registry
        self.scope = scope
        self._suppress_legacy_followup = suppress_legacy_followup
        self.manifest = CapabilityManifest(
            capability_id=CAPABILITY_ID, provider_id=PROVIDER_ID,
            provider_version=_PROVIDER_VERSION, transports=("local_process",),
            target_types=("ip",),
            protocols=("ipv4/tcp", "ipv4/udp", "ipv4/icmp-echo"),
            permissions=("network.packet_inject",),
            side_effects=("network_traffic", "target_service_logs"),
            impact="high", readiness="registered", timeout_s=20.0,
            input_schema=_MANIFEST_INPUT, output_schema={"type": "object"},
            limitations=(
                "Typed IPv4 L3 packet fields are accepted for DNS, DHCP, ICMP, IGMP, IP, OSPF, RIP, TCP, and UDP under exact task scope and systemd IPv4 egress confinement.",
                "ARP/RARP/Ethernet L2 modes remain active implementation gaps because a kernel-level per-task link-layer egress boundary is not yet available; these modes fail closed.",
                "Repeated sends are unavailable for DNS, ICMP, RIP, and OSPF because Nemesis reuses count/interval option letters for protocol fields.",
                "Requires systemd-run with a destination-IP egress boundary and CAP_NET_RAW.",
                "Does not capture packets or verify target receipt/response.",
            ),
        )
        self.registry.register(self.manifest)

    def bindings(self) -> tuple[CapabilityManifest, ...]:
        return (self.manifest,)

    def resolve_task(self, task: WorkflowTask, *, require_installed: bool = False):
        if not isinstance(task, WorkflowTask) or task.capability_id != CAPABILITY_ID:
            raise ValueError("task does not select the Nemesis packet capability")
        _validate_target(task.target)
        _validate_inputs(task.inputs, task.target)
        if self.scope is None or getattr(self.scope, "enabled", False) is not True:
            raise ValueError("Nemesis requires enabled scope enforcement")
        reload_scope = getattr(self.scope, "load", None)
        if not callable(reload_scope):
            raise ValueError("Nemesis requires refreshable scope policy")
        reload_scope()
        checker = getattr(self.scope, "check_for_pinned_execution", None)
        if not callable(checker):
            raise ValueError("Nemesis requires pinned execution scope")
        decision = checker(task.target)
        if not getattr(decision, "allowed", False):
            raise ValueError("Nemesis target is outside current pinned scope")
        if require_installed and shutil.which("nemesis") is None:
            raise RuntimeError("Nemesis binary is not installed")
        if task.impact != self.manifest.impact or set(task.permissions) != set(self.manifest.permissions):
            raise ValueError("Nemesis task impact or permissions differ from its provider contract")
        if task.timeout_s > self.manifest.timeout_s:
            raise ValueError("Nemesis task timeout exceeds the provider limit")
        return self.registry.resolve(
            CAPABILITY_ID,
            CapabilityRequirements(
                transport="local_process", target_type="ip",
                required_permissions=self.manifest.permissions,
                maximum_impact="high", allowed_providers=(PROVIDER_ID,),
                allowed_versions=(self.manifest.provider_version,),
                allowed_fingerprints=(self.manifest.fingerprint,),
                allowed_side_effects=self.manifest.side_effects,
            ),
        )

    async def dispatch(self, task: WorkflowTask) -> dict:
        resolution = self.resolve_task(task, require_installed=True)
        packet_spec = _validate_inputs(task.inputs, task.target)
        protocol, port = packet_spec["protocol"], packet_spec.get("destination_port")
        job_id = provider_execution_job_id(task)
        if self._suppress_legacy_followup is not None:
            self._suppress_legacy_followup(job_id)
        self.store.mark_engine_v2_execution_job(job_id, self.manifest)
        await self.runner.run_nemesis(
            target=task.target, packet_spec=packet_spec,
            job_id=job_id,
            timeout_s=min(float(task.timeout_s), self.manifest.timeout_s),
            phase="workflow",
        )
        await asyncio.sleep(0)
        job = self.store.get(job_id)
        if not isinstance(job, dict) or job.get("id") != job_id or job.get("tool") != "nemesis":
            raise RuntimeError("Nemesis execution job identity could not be verified")
        if job.get("error") == "timeout":
            raise TimeoutError("Nemesis exceeded its fixed execution timeout")
        if job.get("status") != "finished" or job.get("exit_code") != 0:
            raise RuntimeError("Nemesis packet probe did not finish successfully")
        findings = self.store.get_findings(job_id)
        if not isinstance(findings, list):
            raise RuntimeError("Nemesis findings could not be read from durable storage")
        if not self.store.seal_engine_v2_provider_result(job_id):
            raise RuntimeError("Nemesis result could not be sealed")
        return {
            "job_id": job_id, "tool_id": "nemesis", "target": task.target,
            "protocol": protocol, "destination_port": port, "packet_count": packet_spec["packet_count"], "layer": packet_spec["layer"],
            "target_receipt_verified": False, "exit_code": job["exit_code"],
            "duration_s": job.get("duration_s"), "findings": findings,
            "provider_id": resolution.manifest.provider_id,
            "provider_version": resolution.manifest.provider_version,
            "manifest_fingerprint": resolution.manifest.fingerprint,
            "registry_digest": resolution.registry_digest, "transport": "local_process",
        }

    def inventory(self) -> list[dict]:
        installed = shutil.which("nemesis") is not None
        return [{
            "capability_id": CAPABILITY_ID, "provider_id": PROVIDER_ID,
            "provider_version": self.manifest.provider_version,
            "manifest_fingerprint": self.manifest.fingerprint,
            "transport": "local_process", "target_types": ["ip"],
            "protocols": list(self.manifest.protocols),
            "upstream_protocols": list(_UPSTREAM_PROTOCOLS),
            "implemented_l3_modes": [
                "dns", "dhcp", "icmp", "igmp", "ip", "ospf", "rip", "tcp", "udp",
            ],
            "active_protocol_gaps": [
                "arp_l2_egress_confinement", "rarp_l2_egress_confinement",
                "ethernet_l2_egress_confinement",
                "repeated_sends_for_dns_icmp_rip_ospf",
            ],
            "registry_digest": self.registry.digest,
            "registered": True, "installed": installed, "executable": installed,
            "readiness": "installed" if installed else "registered",
            "reason": "installed_unverified" if installed else "binary_not_installed",
            "authorization_required": True, "smoke_tested": False,
            "lab_validated": False, "end_to_end_verified": False,
            "qualification_status": "not_qualified",
            "readiness_basis": "typed_provider_binding_and_binary_presence_only",
        }]


def propose_nemesis_workflow_plan(
    core, *, mission_id: str, plan_id: str, target: str,
    protocol: str | None = None, destination_port: int | None = None,
    packet_spec: dict[str, Any] | None = None,
) -> dict:
    """Prepare a reviewable plan; never save, approve, or execute it."""
    for name, value in (("mission_id", mission_id), ("plan_id", plan_id)):
        if not isinstance(value, str) or not value.strip() or value != value.strip():
            return {"status": "blocked", "reason": f"{name} must be normalized non-empty text"}
    try:
        target = _validate_target(target)
        if packet_spec is not None:
            inputs: dict[str, Any] = {"packet_spec": packet_spec}
        else:
            inputs = {"protocol": protocol}
            if destination_port is not None:
                inputs["destination_port"] = destination_port
        _validate_inputs(inputs, target)
    except (TypeError, ValueError) as exc:
        return {"status": "blocked", "reason": str(exc)}
    if core.store.get_mission(mission_id) is None:
        return {"status": "blocked", "reason": f"unknown mission: {mission_id}"}
    try:
        core.scope.load()
        decision = core.scope.check_for_pinned_execution(target)
    except Exception:
        return {"status": "blocked", "reason": "Nemesis scope preflight failed"}
    if not getattr(decision, "allowed", False):
        return {"status": "blocked", "reason": "target is outside current pinned scope"}
    try:
        manifest = core.providers.manifest_for(CAPABILITY_ID)
        if manifest.provider_id != PROVIDER_ID:
            raise ValueError("unexpected Nemesis provider binding")
        task = WorkflowTask(
            id="task-1", capability_id=CAPABILITY_ID, target=target,
            inputs=inputs, permissions=manifest.permissions, impact=manifest.impact,
            timeout_s=manifest.timeout_s,
            idempotency_key=uuid.uuid5(
                uuid.NAMESPACE_URL, f"whaxon:nemesis:{mission_id}:{plan_id}",
            ).hex,
        )
        core.providers.resolve_task(task, require_installed=True)
    except (LookupError, TypeError, ValueError, RuntimeError) as exc:
        return {"status": "blocked", "reason": f"Nemesis provider is not ready: {exc}"}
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
        "digest": plan.digest, "capability_id": CAPABILITY_ID,
        "provider_id": manifest.provider_id, "provider_version": manifest.provider_version,
        "manifest_fingerprint": manifest.fingerprint,
        "execution_submitted": False, "approval_granted": False,
    }

def _validate_target(target: str) -> str:
    if not isinstance(target, str) or target != target.strip():
        raise ValueError("target must be normalized text")
    try:
        address = ipaddress.IPv4Address(target)
    except ipaddress.AddressValueError as exc:
        raise ValueError("Nemesis requires a literal IPv4 target") from exc
    if str(address) != target:
        raise ValueError("target must use canonical IPv4 notation")
    return target


class NemesisProvider:
    """A brokered Engine V2 capability; manifests never grant execution."""

    def __init__(self, *, runner, store, registry: CapabilityRegistry, scope, suppress_legacy_followup=None) -> None:
        self.runner = runner
        self.store = store
        self.registry = registry
        self.scope = scope
        self._suppress_legacy_followup = suppress_legacy_followup
        self.manifest = CapabilityManifest(
            capability_id=CAPABILITY_ID, provider_id=PROVIDER_ID,
            provider_version=_PROVIDER_VERSION, transports=("local_process",),
            target_types=("ip",),
            protocols=("ipv4/tcp", "ipv4/udp", "ipv4/icmp", "ipv4/dns", "ipv4/dhcp", "ipv4/igmp", "ipv4/ip", "ipv4/ospf", "ipv4/rip", "ipv4/arp", "ipv4/rarp", "ethernet"),
            permissions=("network.packet_inject",),
            side_effects=("network_traffic", "target_service_logs"),
            impact="high", readiness="registered", timeout_s=20.0,
            input_schema=_MANIFEST_INPUT, output_schema={"type": "object"},
            limitations=(
                "Typed packet specifications expose Nemesis upstream protocol fields; execution is limited to the supported IPv4 systemd confinement path.",
                "Requires systemd-run with a destination-IP egress boundary and CAP_NET_RAW.",
                "Does not capture packets or verify target receipt/response.",
                "L2 ARP/RARP and Ethernet packet execution remains an active gap until a per-task kernel egress boundary exists; unsupported combinations are refused explicitly.",
            ),
        )
        self.registry.register(self.manifest)

    def bindings(self) -> tuple[CapabilityManifest, ...]:
        return (self.manifest,)

    def resolve_task(self, task: WorkflowTask, *, require_installed: bool = False):
        if not isinstance(task, WorkflowTask) or task.capability_id != CAPABILITY_ID:
            raise ValueError("task does not select the Nemesis packet capability")
        _validate_target(task.target)
        _validate_inputs(task.inputs, task.target)
        if self.scope is None or getattr(self.scope, "enabled", False) is not True:
            raise ValueError("Nemesis requires enabled scope enforcement")
        reload_scope = getattr(self.scope, "load", None)
        if not callable(reload_scope):
            raise ValueError("Nemesis requires refreshable scope policy")
        reload_scope()
        checker = getattr(self.scope, "check_for_pinned_execution", None)
        if not callable(checker):
            raise ValueError("Nemesis requires pinned execution scope")
        decision = checker(task.target)
        if not getattr(decision, "allowed", False):
            raise ValueError("Nemesis target is outside current pinned scope")
        if require_installed and shutil.which("nemesis") is None:
            raise RuntimeError("Nemesis binary is not installed")
        if task.impact != self.manifest.impact or set(task.permissions) != set(self.manifest.permissions):
            raise ValueError("Nemesis task impact or permissions differ from its provider contract")
        if task.timeout_s > self.manifest.timeout_s:
            raise ValueError("Nemesis task timeout exceeds the provider limit")
        return self.registry.resolve(
            CAPABILITY_ID,
            CapabilityRequirements(
                transport="local_process", target_type="ip",
                required_permissions=self.manifest.permissions,
                maximum_impact="high", allowed_providers=(PROVIDER_ID,),
                allowed_versions=(self.manifest.provider_version,),
                allowed_fingerprints=(self.manifest.fingerprint,),
                allowed_side_effects=self.manifest.side_effects,
            ),
        )

    async def dispatch(self, task: WorkflowTask) -> dict:
        resolution = self.resolve_task(task, require_installed=True)
        packet_spec = _validate_inputs(task.inputs, task.target)
        protocol, port = packet_spec["protocol"], packet_spec.get("destination_port")
        job_id = provider_execution_job_id(task)
        if self._suppress_legacy_followup is not None:
            self._suppress_legacy_followup(job_id)
        self.store.mark_engine_v2_execution_job(job_id, self.manifest)
        await self.runner.run_nemesis(
            target=task.target, packet_spec=packet_spec,
            job_id=job_id,
            timeout_s=min(float(task.timeout_s), self.manifest.timeout_s),
            phase="workflow",
        )
        await asyncio.sleep(0)
        job = self.store.get(job_id)
        if not isinstance(job, dict) or job.get("id") != job_id or job.get("tool") != "nemesis":
            raise RuntimeError("Nemesis execution job identity could not be verified")
        if job.get("error") == "timeout":
            raise TimeoutError("Nemesis exceeded its fixed execution timeout")
        if job.get("status") != "finished" or job.get("exit_code") != 0:
            raise RuntimeError("Nemesis packet probe did not finish successfully")
        findings = self.store.get_findings(job_id)
        if not isinstance(findings, list):
            raise RuntimeError("Nemesis findings could not be read from durable storage")
        if not self.store.seal_engine_v2_provider_result(job_id):
            raise RuntimeError("Nemesis result could not be sealed")
        return {
            "job_id": job_id, "tool_id": "nemesis", "target": task.target,
            "protocol": protocol, "destination_port": port, "packet_count": packet_spec["packet_count"], "layer": packet_spec["layer"],
            "target_receipt_verified": False, "exit_code": job["exit_code"],
            "duration_s": job.get("duration_s"), "findings": findings,
            "provider_id": resolution.manifest.provider_id,
            "provider_version": resolution.manifest.provider_version,
            "manifest_fingerprint": resolution.manifest.fingerprint,
            "registry_digest": resolution.registry_digest, "transport": "local_process",
        }

    def inventory(self) -> list[dict]:
        installed = shutil.which("nemesis") is not None
        return [{
            "capability_id": CAPABILITY_ID, "provider_id": PROVIDER_ID,
            "provider_version": self.manifest.provider_version,
            "manifest_fingerprint": self.manifest.fingerprint,
            "transport": "local_process", "target_types": ["ip"],
            "protocols": list(self.manifest.protocols),
            "upstream_protocols": list(_UPSTREAM_PROTOCOLS),
            "active_protocol_gaps": [
                protocol for protocol in _UPSTREAM_PROTOCOLS
                if protocol not in _PROTOCOLS
            ] + [
                "tcp_flags_and_options", "udp_payloads", "packet_payloads",
                "ip_options_and_fragmentation", "ethernet_link_layer",
                "bounded_repeated_sends", "bounded_packet_field_controls",
            ],
            "registry_digest": self.registry.digest,
            "registered": True, "installed": installed, "executable": installed,
            "readiness": "installed" if installed else "registered",
            "reason": "installed_unverified" if installed else "binary_not_installed",
            "authorization_required": True, "smoke_tested": False,
            "lab_validated": False, "end_to_end_verified": False,
            "qualification_status": "not_qualified",
            "readiness_basis": "typed_provider_binding_and_binary_presence_only",
        }]


def propose_nemesis_workflow_plan(
    core, *, mission_id: str, plan_id: str, target: str,
    protocol: str | None = None, destination_port: int | None = None,
    packet_spec: dict[str, Any] | None = None,
) -> dict:
    """Prepare a reviewable plan; never save, approve, or execute it."""
    for name, value in (("mission_id", mission_id), ("plan_id", plan_id)):
        if not isinstance(value, str) or not value.strip() or value != value.strip():
            return {"status": "blocked", "reason": f"{name} must be normalized non-empty text"}
    try:
        target = _validate_target(target)
        if packet_spec is not None:
            inputs: dict[str, Any] = {"packet_spec": packet_spec}
        else:
            inputs = {"protocol": protocol}
            if destination_port is not None:
                inputs["destination_port"] = destination_port
        _validate_inputs(inputs, target)
    except (TypeError, ValueError) as exc:
        return {"status": "blocked", "reason": str(exc)}
    if core.store.get_mission(mission_id) is None:
        return {"status": "blocked", "reason": f"unknown mission: {mission_id}"}
    try:
        core.scope.load()
        decision = core.scope.check_for_pinned_execution(target)
    except Exception:
        return {"status": "blocked", "reason": "Nemesis scope preflight failed"}
    if not getattr(decision, "allowed", False):
        return {"status": "blocked", "reason": "target is outside current pinned scope"}
    try:
        manifest = core.providers.manifest_for(CAPABILITY_ID)
        if manifest.provider_id != PROVIDER_ID:
            raise ValueError("unexpected Nemesis provider binding")
        task = WorkflowTask(
            id="task-1", capability_id=CAPABILITY_ID, target=target,
            inputs=inputs, permissions=manifest.permissions, impact=manifest.impact,
            timeout_s=manifest.timeout_s,
            idempotency_key=uuid.uuid5(
                uuid.NAMESPACE_URL, f"whaxon:nemesis:{mission_id}:{plan_id}",
            ).hex,
        )
        core.providers.resolve_task(task, require_installed=True)
    except (LookupError, TypeError, ValueError, RuntimeError) as exc:
        return {"status": "blocked", "reason": f"Nemesis provider is not ready: {exc}"}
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
        "digest": plan.digest, "capability_id": CAPABILITY_ID,
        "provider_id": manifest.provider_id, "provider_version": manifest.provider_version,
        "manifest_fingerprint": manifest.fingerprint,
        "execution_submitted": False, "approval_granted": False,
    }
