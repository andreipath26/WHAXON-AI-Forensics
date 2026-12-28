"""Deterministic helpers for preparing operator-reviewable workflow plans."""
from __future__ import annotations

import uuid

from .providers import SEMANTIC_OPERATION_IDS, FindingVerificationProvider
from .workflow import WorkflowPlan, WorkflowTask

PASSIVE_RECON_CHECKS = (
    "dns", "dns_full", "ssl", "https", "headers", "redirects", "robots",
    "security_txt", "tech", "cookies", "waf",
)


def propose_passive_dns_plan(
    core,
    *,
    mission_id: str,
    plan_id: str,
    target: str,
) -> dict:
    """Prepare a fixed passive-DNS V2 plan without saving or executing it.

    This operation has no catalog-tool alias. Keep its target authorization
    aligned with Core's DNS-query policy and bind the reviewed plan to the
    currently selected provider manifest.
    """
    from .recon_v2 import CAPABILITY_ID

    for name, value in (("mission_id", mission_id), ("plan_id", plan_id),
                        ("target", target)):
        if not isinstance(value, str) or not value.strip() or value != value.strip():
            return {"status": "blocked", "reason": f"{name} must be normalized non-empty text"}

    if core.store.get_mission(mission_id) is None:
        return {"status": "blocked", "reason": f"unknown mission: {mission_id}"}

    try:
        reload_scope = getattr(core.scope, "load", None)
        if callable(reload_scope):
            reload_scope()
        scope = core.scope.check_for_dns_query(target)
    except Exception:
        return {"status": "blocked", "reason": "DNS-query scope evaluation failed; no plan was created"}
    if not getattr(scope, "allowed", False):
        return {
            "status": "blocked",
            "reason": f"target is outside current DNS-query scope: {getattr(scope, 'reason', '')}",
        }

    try:
        manifest = core.providers.manifest_for(CAPABILITY_ID)
    except (LookupError, ValueError, TypeError, RuntimeError):
        return {"status": "blocked", "reason": "no V2 passive-DNS provider is registered"}
    if manifest.capability_id != CAPABILITY_ID:
        return {"status": "blocked", "reason": "provider capability does not match passive DNS"}
    if (
        manifest.impact != "moderate"
        or manifest.target_types != ("hostname",)
        or manifest.input_schema.get("properties") != {}
        or bool(manifest.input_schema.get("required"))
        or manifest.input_schema.get("additionalProperties") is not False
    ):
        return {"status": "blocked", "reason": "passive-DNS provider contract differs from the reviewed fixed operation"}

    readiness = next((
        item for item in core.capability_inventory()
        if isinstance(item, dict)
        and item.get("capability_id") == CAPABILITY_ID
        and item.get("provider_id") == manifest.provider_id
    ), None)
    if not readiness or any(
        readiness.get(key) is not True
        for key in ("selected_for_execution", "installed", "executable")
    ):
        return {"status": "blocked", "reason": "V2 passive-DNS provider is not selected and ready"}

    task_id = "task-1"
    task = WorkflowTask(
        id=task_id,
        capability_id=CAPABILITY_ID,
        target=target,
        inputs={},
        permissions=manifest.permissions,
        impact=manifest.impact,
        timeout_s=manifest.timeout_s,
        idempotency_key=uuid.uuid5(
            uuid.NAMESPACE_URL, f"whaxon:passive-dns-proposal:{mission_id}:{plan_id}",
        ).hex,
    )
    try:
        core.providers.resolve_task(task, require_installed=True)
    except (LookupError, ValueError, TypeError, RuntimeError):
        return {"status": "blocked", "reason": "V2 passive-DNS provider or target compatibility check failed"}

    plan = WorkflowPlan(
        mission_id=mission_id,
        metadata={"provider_bindings": {task_id: {
            "provider_id": manifest.provider_id,
            "provider_version": manifest.provider_version,
            "manifest_fingerprint": manifest.fingerprint,
        }}},
        tasks=(task,),
    )
    return {
        "status": "proposed", "plan_id": plan_id, "plan": plan.to_dict(),
        "digest": plan.digest, "capability_id": CAPABILITY_ID,
        "provider_id": manifest.provider_id,
            "provider_version": manifest.provider_version,
        "manifest_fingerprint": manifest.fingerprint,
        "execution_submitted": False, "approval_granted": False,
    }

def propose_tls_certificate_plan(
    core,
    *,
    mission_id: str,
    plan_id: str,
    target: str,
) -> dict:
    """Prepare one fixed-port pinned TLS certificate observation for approval."""
    from .tls_cert_v2 import CAPABILITY_ID, _valid_hostname

    for name, value in (("mission_id", mission_id), ("plan_id", plan_id), ("target", target)):
        if not isinstance(value, str) or not value.strip() or value != value.strip():
            return {"status": "blocked", "reason": f"{name} must be normalized non-empty text"}
    normalized = target.lower().rstrip(".")
    if not _valid_hostname(target) or target != normalized:
        return {"status": "blocked", "reason": "target must be a normalized hostname"}
    if core.store.get_mission(mission_id) is None:
        return {"status": "blocked", "reason": f"unknown mission: {mission_id}"}
    try:
        reload_scope = getattr(core.scope, "load", None)
        if not callable(reload_scope):
            return {"status": "blocked", "reason": "scope refresh is unavailable; no plan was created"}
        reload_scope()
        pinned_check = getattr(core.scope, "check_for_pinned_execution", None)
        if not callable(pinned_check):
            return {"status": "blocked", "reason": "pinned scope preflight is unavailable"}
        scope = pinned_check(normalized)
    except Exception:
        return {"status": "blocked", "reason": "pinned scope evaluation failed; no plan was created"}
    if not getattr(scope, "allowed", False):
        return {"status": "blocked", "reason": f"target is outside current scope: {getattr(scope, 'reason', '')}"}
    try:
        manifest = core.providers.manifest_for(CAPABILITY_ID)
    except (LookupError, ValueError, TypeError, RuntimeError):
        return {"status": "blocked", "reason": "no V2 TLS certificate provider is registered"}
    if (
        manifest.capability_id != CAPABILITY_ID
        or manifest.scope_mode != "pinned_network"
        or manifest.impact != "moderate"
        or manifest.target_types != ("hostname",)
        or manifest.input_schema.get("properties") != {}
        or bool(manifest.input_schema.get("required"))
        or manifest.input_schema.get("additionalProperties") is not False
    ):
        return {"status": "blocked", "reason": "TLS certificate provider contract differs from the reviewed operation"}
    readiness = next((
        item for item in core.capability_inventory()
        if isinstance(item, dict)
        and item.get("capability_id") == CAPABILITY_ID
        and item.get("provider_id") == manifest.provider_id
    ), None)
    if not readiness or any(
        readiness.get(key) is not True
        for key in ("selected_for_execution", "installed", "executable")
    ):
        return {"status": "blocked", "reason": "V2 TLS certificate provider is not selected and ready"}
    task_id = "task-1"
    task = WorkflowTask(
        id=task_id,
        capability_id=CAPABILITY_ID,
        target=normalized,
        inputs={},
        permissions=manifest.permissions,
        impact=manifest.impact,
        timeout_s=manifest.timeout_s,
        idempotency_key=uuid.uuid5(
            uuid.NAMESPACE_URL,
            f"whaxon:tls-certificate-proposal:{mission_id}:{plan_id}",
        ).hex,
    )
    try:
        core.providers.resolve_task(task, require_installed=True)
    except (LookupError, ValueError, TypeError, RuntimeError):
        return {"status": "blocked", "reason": "TLS certificate provider or target compatibility check failed"}
    plan = WorkflowPlan(
        mission_id=mission_id,
        metadata={"provider_bindings": {task_id: {
            "provider_id": manifest.provider_id,
            "provider_version": manifest.provider_version,
            "manifest_fingerprint": manifest.fingerprint,
        }}},
        tasks=(task,),
    )
    return {
        "status": "proposed", "plan_id": plan_id, "plan": plan.to_dict(),
        "digest": plan.digest, "capability_id": CAPABILITY_ID,
        "provider_id": manifest.provider_id,
            "provider_version": manifest.provider_version,
        "manifest_fingerprint": manifest.fingerprint,
        "execution_submitted": False, "approval_granted": False,
    }


def propose_passive_https_recon_plan(
    core,
    *,
    mission_id: str,
    plan_id: str,
    target: str,
) -> dict:
    """Prepare a fixed HTTPS-header reconnaissance plan for operator review.

    The target is a bare hostname or IP literal; scope preflight never resolves
    it. The child resolves once and connects only to addresses returned by the
    scope manager.
    """
    from .http_recon_v2 import CAPABILITY_ID, _valid_target

    for name, value in (("mission_id", mission_id), ("plan_id", plan_id),
                        ("target", target)):
        if not isinstance(value, str) or not value.strip() or value != value.strip():
            return {"status": "blocked", "reason": f"{name} must be normalized non-empty text"}
    if not _valid_target(target):
        return {"status": "blocked", "reason": "target must be a bare hostname or IP literal"}
    if core.store.get_mission(mission_id) is None:
        return {"status": "blocked", "reason": f"unknown mission: {mission_id}"}

    try:
        reload_scope = getattr(core.scope, "load", None)
        if callable(reload_scope):
            reload_scope()
        scope = core.scope.check_for_pinned_execution(target)
    except Exception:
        return {"status": "blocked", "reason": "pinned HTTPS scope evaluation failed; no plan was created"}
    if not getattr(scope, "allowed", False):
        return {
            "status": "blocked",
            "reason": f"target is outside current pinned-network scope: {getattr(scope, 'reason', '')}",
        }

    try:
        manifest = core.providers.manifest_for(CAPABILITY_ID)
    except (LookupError, ValueError, TypeError, RuntimeError):
        return {"status": "blocked", "reason": "no V2 HTTPS-recon provider is registered"}
    target_type = "ip" if _is_ip_literal(target) else "hostname"
    if (
        manifest.capability_id != CAPABILITY_ID
        or manifest.scope_mode != "pinned_network"
        or manifest.impact != "moderate"
        or target_type not in manifest.target_types
        or manifest.input_schema.get("properties") != {}
        or bool(manifest.input_schema.get("required"))
        or manifest.input_schema.get("additionalProperties") is not False
    ):
        return {"status": "blocked", "reason": "HTTPS-recon provider contract differs from the reviewed fixed operation"}

    readiness = next((
        item for item in core.capability_inventory()
        if isinstance(item, dict)
        and item.get("capability_id") == CAPABILITY_ID
        and item.get("provider_id") == manifest.provider_id
    ), None)
    if not readiness or any(
        readiness.get(key) is not True
        for key in ("selected_for_execution", "installed", "executable")
    ):
        return {"status": "blocked", "reason": "V2 HTTPS-recon provider is not selected and ready"}

    task_id = "task-1"
    task = WorkflowTask(
        id=task_id,
        capability_id=CAPABILITY_ID,
        target=target,
        inputs={},
        permissions=manifest.permissions,
        impact=manifest.impact,
        timeout_s=manifest.timeout_s,
        idempotency_key=uuid.uuid5(
            uuid.NAMESPACE_URL, f"whaxon:passive-https-recon:{mission_id}:{plan_id}",
        ).hex,
    )
    try:
        core.providers.resolve_task(task, require_installed=True)
    except (LookupError, ValueError, TypeError, RuntimeError):
        return {"status": "blocked", "reason": "V2 HTTPS provider or target compatibility check failed"}

    plan = WorkflowPlan(
        mission_id=mission_id,
        metadata={"provider_bindings": {task_id: {
            "provider_id": manifest.provider_id,
            "provider_version": manifest.provider_version,
            "manifest_fingerprint": manifest.fingerprint,
        }}},
        tasks=(task,),
    )
    return {
        "status": "proposed", "plan_id": plan_id, "plan": plan.to_dict(),
        "digest": plan.digest, "capability_id": CAPABILITY_ID,
        "provider_id": manifest.provider_id,
            "provider_version": manifest.provider_version,
        "manifest_fingerprint": manifest.fingerprint,
        "execution_submitted": False, "approval_granted": False,
    }


def _is_ip_literal(target: str) -> bool:
    import ipaddress

    try:
        ipaddress.ip_address(target)
        return True
    except ValueError:
        return False

def propose_dns_full_posture_plan(
    core,
    *,
    mission_id: str,
    plan_id: str,
    target: str,
) -> dict:
    """Prepare fixed CAA/DMARC/SPF DNS queries for operator review.

    The DMARC lookup is constructed internally and independently scope-checked.
    An exact host allow does not grant the _dmarc subdomain.
    """
    from .dns_full_v2 import CAPABILITY_ID
    from .recon_v2 import _valid_hostname

    for name, value in (("mission_id", mission_id), ("plan_id", plan_id),
                        ("target", target)):
        if not isinstance(value, str) or not value.strip() or value != value.strip():
            return {"status": "blocked", "reason": f"{name} must be normalized non-empty text"}
    normalized = target.lower().rstrip(".")
    if (
        not _valid_hostname(target) or target != normalized
        or len(normalized) + 7 > 253
    ):
        return {
            "status": "blocked",
            "reason": "target must be a normalized hostname usable for _dmarc lookup",
        }
    if core.store.get_mission(mission_id) is None:
        return {"status": "blocked", "reason": f"unknown mission: {mission_id}"}

    try:
        reload_scope = getattr(core.scope, "load", None)
        if callable(reload_scope):
            reload_scope()
        for query_name in (normalized, f"_dmarc.{normalized}"):
            scope = core.scope.check_for_dns_query(query_name)
            if not getattr(scope, "allowed", False):
                return {
                    "status": "blocked",
                    "reason": (
                        f"required DNS lookup name is outside current scope: {query_name} "
                        f"({getattr(scope, 'reason', '')})"
                    ),
                }
    except Exception:
        return {"status": "blocked", "reason": "DNS-query scope evaluation failed; no plan was created"}

    try:
        manifest = core.providers.manifest_for(CAPABILITY_ID)
    except (LookupError, ValueError, TypeError, RuntimeError):
        return {"status": "blocked", "reason": "no V2 DNS-posture provider is registered"}
    if (
        manifest.capability_id != CAPABILITY_ID
        or manifest.impact != "moderate"
        or manifest.target_types != ("hostname",)
        or manifest.input_schema.get("properties") != {}
        or bool(manifest.input_schema.get("required"))
        or manifest.input_schema.get("additionalProperties") is not False
    ):
        return {
            "status": "blocked",
            "reason": "DNS-posture provider contract differs from the reviewed operation",
        }

    readiness = next((
        item for item in core.capability_inventory()
        if isinstance(item, dict)
        and item.get("capability_id") == CAPABILITY_ID
        and item.get("provider_id") == manifest.provider_id
    ), None)
    if not readiness or any(
        readiness.get(key) is not True
        for key in ("selected_for_execution", "installed", "executable")
    ):
        return {"status": "blocked", "reason": "V2 DNS-posture provider is not selected and ready"}

    task_id = "task-1"
    task = WorkflowTask(
        id=task_id,
        capability_id=CAPABILITY_ID,
        target=normalized,
        inputs={},
        permissions=manifest.permissions,
        impact=manifest.impact,
        timeout_s=manifest.timeout_s,
        idempotency_key=uuid.uuid5(
            uuid.NAMESPACE_URL,
            f"whaxon:dns-full-proposal:{mission_id}:{plan_id}",
        ).hex,
    )
    try:
        core.providers.resolve_task(task, require_installed=True)
    except (LookupError, ValueError, TypeError, RuntimeError):
        return {
            "status": "blocked",
            "reason": "DNS-posture provider or target compatibility check failed",
        }

    plan = WorkflowPlan(
        mission_id=mission_id,
        metadata={"provider_bindings": {task_id: {
            "provider_id": manifest.provider_id,
            "provider_version": manifest.provider_version,
            "manifest_fingerprint": manifest.fingerprint,
        }}},
        tasks=(task,),
    )
    return {
        "status": "proposed", "plan_id": plan_id, "plan": plan.to_dict(),
        "digest": plan.digest, "capability_id": CAPABILITY_ID,
        "provider_id": manifest.provider_id,
            "provider_version": manifest.provider_version,
        "manifest_fingerprint": manifest.fingerprint,
        "execution_submitted": False, "approval_granted": False,
    }


def propose_tool_workflow_plan(
    core,
    *,
    mission_id: str,
    plan_id: str,
    tool_id: str,
    target: str,
) -> dict:
    """Prepare a fixed-argument catalog tool plan without saving or executing it.

    Only installed, selected Engine V2 providers with an empty input contract are
    eligible. Admitted catalog tools use stable semantic operation IDs; other
    tools must have an explicitly bound capability. Scope and provider
    readiness are checked before a proposal is returned. Saving, approval and
    execution remain separate operator actions.
    """
    for name, value in (("mission_id", mission_id), ("plan_id", plan_id),
                        ("tool_id", tool_id), ("target", target)):
        if not isinstance(value, str) or not value.strip() or value != value.strip():
            return {"status": "blocked", "reason": f"{name} must be normalized non-empty text"}

    if core.store.get_mission(mission_id) is None:
        return {"status": "blocked", "reason": f"unknown mission: {mission_id}"}
    if core.catalog.get(tool_id) is None:
        return {"status": "blocked", "reason": f"unknown catalog tool: {tool_id}"}

    try:
        reload_scope = getattr(core.scope, "load", None)
        if not callable(reload_scope):
            return {
                "status": "blocked",
                "reason": "scope refresh is unavailable; no plan was created",
            }
        reload_scope()
        execution_check = getattr(core.scope, "check_for_execution", None)
        if not callable(execution_check):
            return {
                "status": "blocked",
                "reason": "execution scope check is unavailable; no plan was created",
            }
        scope = execution_check(target)
    except Exception:
        return {"status": "blocked", "reason": "scope evaluation failed; no plan was created"}
    if not getattr(scope, "allowed", False):
        return {
            "status": "blocked",
            "reason": f"target is outside current scope: {getattr(scope, 'reason', '')}",
        }

    capability_id = SEMANTIC_OPERATION_IDS.get(tool_id, f"tool.{tool_id}")
    try:
        manifest = core.providers.manifest_for(capability_id)
    except (LookupError, ValueError, TypeError, RuntimeError):
        return {"status": "blocked", "reason": "no V2 provider is registered for this tool"}
    if manifest.capability_id != capability_id:
        return {"status": "blocked", "reason": "provider capability does not match the requested tool"}
    if (
        manifest.impact not in {"read_only", "low", "moderate"}
        or manifest.input_schema.get("properties") != {}
        or bool(manifest.input_schema.get("required"))
        or manifest.input_schema.get("additionalProperties") is not False
    ):
        return {
            "status": "blocked",
            "reason": "V2 plan proposals support only fixed-argument read-only, low, or moderate-impact providers",
        }

    readiness = next((
        item for item in core.capability_inventory()
        if isinstance(item, dict)
        and item.get("capability_id") == capability_id
        and item.get("provider_id") == manifest.provider_id
    ), None)
    if not readiness or any(
        readiness.get(key) is not True
        for key in ("selected_for_execution", "installed", "executable")
    ):
        return {"status": "blocked", "reason": "V2 provider is not selected and ready for execution"}

    task_id = "task-1"
    task = WorkflowTask(
        id=task_id,
        capability_id=capability_id,
        target=target,
        inputs={},
        permissions=manifest.permissions,
        impact=manifest.impact,
        timeout_s=manifest.timeout_s,
        idempotency_key=uuid.uuid5(
            uuid.NAMESPACE_URL, f"whaxon:tool-proposal:{mission_id}:{plan_id}",
        ).hex,
    )
    try:
        core.providers.resolve_task(task, require_installed=True)
    except (LookupError, ValueError, TypeError, RuntimeError):
        return {"status": "blocked", "reason": "V2 provider or target compatibility check failed"}

    plan = WorkflowPlan(
        mission_id=mission_id,
        metadata={"provider_bindings": {task_id: {
            "provider_id": manifest.provider_id,
            "provider_version": manifest.provider_version,
            "manifest_fingerprint": manifest.fingerprint,
        }}},
        tasks=(task,),
    )
    return {
        "status": "proposed",
        "plan_id": plan_id,
        "plan": plan.to_dict(),
        "digest": plan.digest,
        "capability_id": capability_id,
        "provider_id": manifest.provider_id,
            "provider_version": manifest.provider_version,
        "manifest_fingerprint": manifest.fingerprint,
        "execution_submitted": False,
        "approval_granted": False,
    }


def propose_msf_network_plan(core, *, mission_id: str, plan_id: str,
                             capability_id: str, target: str,
                             inputs: dict) -> dict:
    """Create a reviewable typed MSF networking/session plan."""
    import uuid

    from .msf_network_v2 import MsfNetworkCapabilityProvider
    from .workflow import WorkflowPlan, WorkflowTask

    if core.store.get_mission(mission_id) is None:
        return {"status": "blocked", "reason": f"unknown mission: {mission_id}"}
    if capability_id not in {
        MsfNetworkCapabilityProvider.LIST, MsfNetworkCapabilityProvider.ADD,
        MsfNetworkCapabilityProvider.REMOVE, MsfNetworkCapabilityProvider.PIVOT,
        MsfNetworkCapabilityProvider.ROUTES, MsfNetworkCapabilityProvider.PIVOTS,
    }:
        return {"status": "blocked", "reason": "unsupported MSF network capability"}
    if not isinstance(inputs, dict):
        return {"status": "blocked", "reason": "typed operation inputs are required"}
    try:
        core.scope.load()
        decision = core.scope.check_for_execution(target)
        manifest = core.providers.manifest_for(capability_id)
        if not decision.allowed:
            return {"status": "blocked", "reason": f"target is outside current scope: {decision.reason}"}
        task = WorkflowTask(
            id="task-1", capability_id=capability_id, target=target,
            inputs=inputs, permissions=manifest.permissions, impact=manifest.impact,
            timeout_s=manifest.timeout_s,
            idempotency_key=uuid.uuid5(uuid.NAMESPACE_URL, f"whaxon:msf-network:{mission_id}:{plan_id}").hex,
        )
        core.providers.resolve_task(task, require_installed=True)
    except Exception as exc:
        return {"status": "blocked", "reason": str(exc)}
    plan = WorkflowPlan(mission_id=mission_id, metadata={"provider_bindings": {"task-1": {
        "provider_id": manifest.provider_id, "provider_version": manifest.provider_version,
        "manifest_fingerprint": manifest.fingerprint,
    }}}, tasks=(task,))
    return {"status": "proposed", "plan_id": plan_id, "plan": plan.to_dict(),
            "digest": plan.digest, "capability_id": capability_id,
            "provider_id": manifest.provider_id, "provider_version": manifest.provider_version,
            "manifest_fingerprint": manifest.fingerprint,
            "execution_submitted": False, "approval_granted": False}


def propose_msf_rpc_plan(core, *, mission_id: str, plan_id: str,
                         capability_id: str, target: str,
                         inputs: dict | None = None) -> dict:
    """Prepare one admitted non-network MSF RPC operation.

    This named facade keeps the MSF proposal boundary explicit while reusing
    the same manifest-pinned generic workflow planner used by other clients.
    """
    from .msf_rpc_v2 import (
        EXECUTE,
        HANDLER,
        JOB_INFO,
        JOB_STOP,
        JOBS,
        MODULE_INFO,
        MODULE_LIST,
        MODULES,
        OPTIONS,
        PAYLOADS,
        SESSION_INFO,
        SESSIONS,
        VERSION,
    )
    admitted = {
        VERSION, MODULES, MODULE_LIST, MODULE_INFO, OPTIONS, EXECUTE,
        PAYLOADS, SESSIONS, SESSION_INFO, JOBS, JOB_INFO, JOB_STOP, HANDLER,
    }
    if capability_id not in admitted:
        return {"status": "blocked", "reason": "unsupported MSF RPC capability"}
    return propose_capability_workflow_plan(
        core, mission_id=mission_id, plan_id=plan_id,
        capability_id=capability_id, target=target, inputs=inputs or {},
    )


def propose_msf_readonly_plan(core, *, mission_id: str, plan_id: str,
                              capability_id: str, target: str,
                              inputs: dict | None = None) -> dict:
    """Prepare one read-only MSF RPC inspection plan.

    The write-capable module/handler/job controls intentionally remain behind
    their separate typed proposal surface; this facade exposes only the
    existing inventory and metadata operations to catalog-facing clients.
    """
    from .msf_rpc_v2 import (
        JOB_INFO,
        JOBS,
        MODULE_INFO,
        MODULE_LIST,
        MODULES,
        OPTIONS,
        PAYLOADS,
        SESSION_INFO,
        SESSIONS,
        VERSION,
    )

    readonly = {
        VERSION, MODULES, MODULE_LIST, MODULE_INFO, OPTIONS,
        PAYLOADS, SESSIONS, SESSION_INFO, JOBS, JOB_INFO,
    }
    if capability_id not in readonly:
        return {"status": "blocked", "reason": "unsupported read-only MSF RPC capability"}
    return propose_capability_workflow_plan(
        core, mission_id=mission_id, plan_id=plan_id,
        capability_id=capability_id, target=target, inputs=inputs or {},
    )


def propose_msf_session_plan(core, *, mission_id: str, plan_id: str,
                             capability_id: str, target: str,
                             inputs: dict | None = None) -> dict:
    """Prepare one fixed MSF session operation through the common planner."""
    from .session_v2 import MsfSessionCapabilityProvider

    if capability_id not in {
        MsfSessionCapabilityProvider.SYSINFO,
        MsfSessionCapabilityProvider.GETUID,
        MsfSessionCapabilityProvider.HASHDUMP,
    }:
        return {"status": "blocked", "reason": "unsupported MSF session capability"}
    return propose_capability_workflow_plan(
        core, mission_id=mission_id, plan_id=plan_id,
        capability_id=capability_id, target=target, inputs=inputs or {},
    )


def propose_smb_session_plan(core, *, mission_id: str, plan_id: str,
                             capability_id: str, target: str,
                             inputs: dict | None = None) -> dict:
    """Prepare one typed SMB operation through the common planner."""
    from .session_v2 import SmbSessionCapabilityProvider

    if capability_id not in {
        SmbSessionCapabilityProvider.SHARES,
        SmbSessionCapabilityProvider.LIST,
        SmbSessionCapabilityProvider.SECRETS_DUMP,
        SmbSessionCapabilityProvider.IMPACKET_ALIAS,
    }:
        return {"status": "blocked", "reason": "unsupported SMB session capability"}
    return propose_capability_workflow_plan(
        core, mission_id=mission_id, plan_id=plan_id,
        capability_id=capability_id, target=target, inputs=inputs or {},
    )


def propose_smb_readonly_plan(core, *, mission_id: str, plan_id: str,
                              capability_id: str, target: str,
                              inputs: dict | None = None) -> dict:
    """Prepare only bounded read-only SMB adapter parity operations."""
    from .session_v2 import SmbSessionCapabilityProvider

    readonly = {SmbSessionCapabilityProvider.SHARES, SmbSessionCapabilityProvider.LIST}
    if capability_id not in readonly:
        return {"status": "blocked", "reason": "unsupported read-only SMB capability"}
    return propose_capability_workflow_plan(
        core, mission_id=mission_id, plan_id=plan_id,
        capability_id=capability_id, target=target, inputs=inputs or {},
    )


def propose_finding_verification_plan(
    core,
    *,
    mission_id: str,
    plan_id: str,
    source_job_id: str,
    finding_seq: int,
    mode: str,
) -> dict:
    """Prepare a plan for the bounded V2 verifier or vulnerability retester.

    The source job and finding must already be persisted. Provider resolution
    verifies the V2 evidence seal and exact finding-kind contract; this helper
    never contacts the target, saves the plan, grants approval, or executes it.
    """
    for name, value in (("mission_id", mission_id), ("plan_id", plan_id),
                        ("source_job_id", source_job_id)):
        if not isinstance(value, str) or not value.strip() or value != value.strip():
            return {"status": "blocked", "reason": f"{name} must be normalized non-empty text"}
    if isinstance(finding_seq, bool) or not isinstance(finding_seq, int) or finding_seq < 0:
        return {"status": "blocked", "reason": "finding_seq must be a non-negative integer"}
    if mode not in {"verify", "retest"}:
        return {"status": "blocked", "reason": "mode must be verify or retest"}
    if core.store.get_mission(mission_id) is None:
        return {"status": "blocked", "reason": f"unknown mission: {mission_id}"}

    source_job = core.store.get(source_job_id)
    selected = next((
        row for row in (core.store.get_findings(source_job_id) or [])
        if isinstance(row, dict) and row.get("seq") == finding_seq
    ), None)
    if source_job is None or selected is None:
        return {"status": "blocked", "reason": "source job or finding sequence was not found"}
    kind = selected.get("kind")
    if not isinstance(kind, str):
        return {"status": "blocked", "reason": "finding kind is missing or invalid"}
    capability_id = FindingVerificationProvider.capability_for_finding(mode, kind)
    if capability_id is None:
        return {"status": "blocked", "reason": "finding kind is unsupported by the V2 verifier"}
    target = source_job.get("target")
    if not isinstance(target, str) or not target:
        return {"status": "blocked", "reason": "source job has no exact target"}
    try:
        scope = core.scope.check(target)
    except Exception:
        return {"status": "blocked", "reason": "scope evaluation failed; no plan was created"}
    if not getattr(scope, "allowed", False):
        return {
            "status": "blocked",
            "reason": f"target is outside current scope: {getattr(scope, 'reason', '')}",
        }

    try:
        manifest = core.providers.manifest_for(capability_id)
    except (LookupError, ValueError, TypeError, RuntimeError):
        return {"status": "blocked", "reason": "V2 verification provider is unavailable"}
    task_id = "verification-1"
    task = WorkflowTask(
        id=task_id,
        capability_id=capability_id,
        target=target,
        inputs={"source_job_id": source_job_id, "finding_seq": finding_seq},
        permissions=manifest.permissions,
        impact=manifest.impact,
        timeout_s=manifest.timeout_s,
        idempotency_key=uuid.uuid5(
            uuid.NAMESPACE_URL,
            f"whaxon:verification-proposal:{mission_id}:{plan_id}",
        ).hex,
    )
    try:
        core.providers.resolve_task(task, require_installed=True)
    except (LookupError, ValueError, TypeError, RuntimeError):
        return {
            "status": "blocked",
            "reason": "source evidence, provider, target, or verification contract is not valid",
        }

    plan = WorkflowPlan(
        mission_id=mission_id,
        metadata={"provider_bindings": {task_id: {
            "provider_id": manifest.provider_id,
            "provider_version": manifest.provider_version,
            "manifest_fingerprint": manifest.fingerprint,
        }}},
        tasks=(task,),
    )
    return {
        "status": "proposed",
        "plan_id": plan_id,
        "plan": plan.to_dict(),
        "digest": plan.digest,
        "capability_id": capability_id,
        "provider_id": manifest.provider_id,
            "provider_version": manifest.provider_version,
        "manifest_fingerprint": manifest.fingerprint,
        "execution_submitted": False,
        "approval_granted": False,
    }


def propose_passive_robots_recon_plan(
    core,
    *,
    mission_id: str,
    plan_id: str,
    target: str,
) -> dict:
    """Prepare the two fixed robots/sitemap HTTPS requests for operator review."""
    from .robots_recon_v2 import CAPABILITY_ID, _valid_target

    for name, value in (("mission_id", mission_id), ("plan_id", plan_id),
                        ("target", target)):
        if not isinstance(value, str) or not value.strip() or value != value.strip():
            return {"status": "blocked", "reason": f"{name} must be normalized non-empty text"}
    if not _valid_target(target):
        return {"status": "blocked", "reason": "target must be a bare hostname or IP literal"}
    if core.store.get_mission(mission_id) is None:
        return {"status": "blocked", "reason": f"unknown mission: {mission_id}"}

    try:
        reload_scope = getattr(core.scope, "load", None)
        if callable(reload_scope):
            reload_scope()
        scope = core.scope.check_for_pinned_execution(target)
    except Exception:
        return {"status": "blocked", "reason": "pinned robots scope evaluation failed; no plan was created"}
    if not getattr(scope, "allowed", False):
        return {
            "status": "blocked",
            "reason": f"target is outside current pinned-network scope: {getattr(scope, 'reason', '')}",
        }

    try:
        manifest = core.providers.manifest_for(CAPABILITY_ID)
    except (LookupError, ValueError, TypeError, RuntimeError):
        return {"status": "blocked", "reason": "no V2 robots provider is registered"}
    target_type = "ip" if _is_ip_literal(target) else "hostname"
    if (
        manifest.capability_id != CAPABILITY_ID
        or manifest.scope_mode != "pinned_network"
        or "https" not in manifest.protocols
        or manifest.impact != "moderate"
        or target_type not in manifest.target_types
        or manifest.input_schema.get("properties") != {}
        or bool(manifest.input_schema.get("required"))
        or manifest.input_schema.get("additionalProperties") is not False
    ):
        return {"status": "blocked", "reason": "robots provider contract differs from the fixed HTTPS operation"}

    readiness = next((
        item for item in core.capability_inventory()
        if isinstance(item, dict)
        and item.get("capability_id") == CAPABILITY_ID
        and item.get("provider_id") == manifest.provider_id
    ), None)
    if not readiness or any(
        readiness.get(key) is not True
        for key in ("selected_for_execution", "installed", "executable")
    ):
        return {"status": "blocked", "reason": "V2 robots provider is not selected and ready"}

    task_id = "robots-1"
    task = WorkflowTask(
        id=task_id,
        capability_id=CAPABILITY_ID,
        target=target,
        inputs={},
        permissions=manifest.permissions,
        impact=manifest.impact,
        timeout_s=manifest.timeout_s,
        idempotency_key=uuid.uuid5(
            uuid.NAMESPACE_URL, f"whaxon:passive-robots-recon:{mission_id}:{plan_id}",
        ).hex,
    )
    try:
        core.providers.resolve_task(task, require_installed=True)
    except (LookupError, ValueError, TypeError, RuntimeError):
        return {"status": "blocked", "reason": "V2 robots provider or target compatibility check failed"}

    plan = WorkflowPlan(
        mission_id=mission_id,
        metadata={"provider_bindings": {task_id: {
            "provider_id": manifest.provider_id,
            "provider_version": manifest.provider_version,
            "manifest_fingerprint": manifest.fingerprint,
        }}},
        tasks=(task,),
    )
    return {
        "status": "proposed",
        "plan_id": plan_id,
        "plan": plan.to_dict(),
        "digest": plan.digest,
        "capability_id": CAPABILITY_ID,
        "provider_id": manifest.provider_id,
            "provider_version": manifest.provider_version,
        "manifest_fingerprint": manifest.fingerprint,
        "execution_submitted": False,
        "approval_granted": False,
    }


def propose_passive_redirect_observation_plan(
    core,
    *,
    mission_id: str,
    plan_id: str,
    target: str,
) -> dict:
    """Prepare one fixed HTTPS first-hop observation for operator review."""
    from .redirect_recon_v2 import CAPABILITY_ID, _valid_target

    for name, value in (("mission_id", mission_id), ("plan_id", plan_id),
                        ("target", target)):
        if not isinstance(value, str) or not value.strip() or value != value.strip():
            return {"status": "blocked", "reason": f"{name} must be normalized non-empty text"}
    if not _valid_target(target):
        return {"status": "blocked", "reason": "target must be a bare hostname or IP literal"}
    if core.store.get_mission(mission_id) is None:
        return {"status": "blocked", "reason": f"unknown mission: {mission_id}"}

    try:
        reload_scope = getattr(core.scope, "load", None)
        if callable(reload_scope):
            reload_scope()
        scope = core.scope.check_for_pinned_execution(target)
    except Exception:
        return {"status": "blocked", "reason": "pinned redirect scope evaluation failed; no plan was created"}
    if not getattr(scope, "allowed", False):
        return {
            "status": "blocked",
            "reason": f"target is outside current pinned-network scope: {getattr(scope, 'reason', '')}",
        }

    try:
        manifest = core.providers.manifest_for(CAPABILITY_ID)
    except (LookupError, ValueError, TypeError, RuntimeError):
        return {"status": "blocked", "reason": "no V2 redirect observation provider is registered"}
    target_type = "ip" if _is_ip_literal(target) else "hostname"
    if (
        manifest.capability_id != CAPABILITY_ID
        or manifest.scope_mode != "pinned_network"
        or "https" not in manifest.protocols
        or manifest.impact != "moderate"
        or target_type not in manifest.target_types
        or manifest.input_schema.get("properties") != {}
        or bool(manifest.input_schema.get("required"))
        or manifest.input_schema.get("additionalProperties") is not False
    ):
        return {"status": "blocked", "reason": "redirect provider contract differs from the fixed HTTPS operation"}
    readiness = next((
        item for item in core.capability_inventory()
        if isinstance(item, dict)
        and item.get("capability_id") == CAPABILITY_ID
        and item.get("provider_id") == manifest.provider_id
    ), None)
    if not readiness or any(
        readiness.get(key) is not True
        for key in ("selected_for_execution", "installed", "executable")
    ):
        return {"status": "blocked", "reason": "V2 redirect provider is not selected and ready"}

    task_id = "redirect-1"
    task = WorkflowTask(
        id=task_id,
        capability_id=CAPABILITY_ID,
        target=target,
        inputs={},
        permissions=manifest.permissions,
        impact=manifest.impact,
        timeout_s=manifest.timeout_s,
        idempotency_key=uuid.uuid5(
            uuid.NAMESPACE_URL,
            f"whaxon:passive-redirect-observation:{mission_id}:{plan_id}",
        ).hex,
    )
    try:
        core.providers.resolve_task(task, require_installed=True)
    except (LookupError, ValueError, TypeError, RuntimeError):
        return {"status": "blocked", "reason": "V2 redirect provider or target compatibility check failed"}

    plan = WorkflowPlan(
        mission_id=mission_id,
        metadata={"provider_bindings": {task_id: {
            "provider_id": manifest.provider_id,
            "provider_version": manifest.provider_version,
            "manifest_fingerprint": manifest.fingerprint,
        }}},
        tasks=(task,),
    )
    return {
        "status": "proposed",
        "plan_id": plan_id,
        "plan": plan.to_dict(),
        "digest": plan.digest,
        "capability_id": CAPABILITY_ID,
        "provider_id": manifest.provider_id,
            "provider_version": manifest.provider_version,
        "manifest_fingerprint": manifest.fingerprint,
        "execution_submitted": False,
        "approval_granted": False,
    }


def propose_passive_security_txt_recon_plan(
    core,
    *,
    mission_id: str,
    plan_id: str,
    target: str,
) -> dict:
    """Prepare one fixed security.txt HTTPS request for operator review."""
    from .security_txt_v2 import CAPABILITY_ID, _valid_target

    for name, value in (("mission_id", mission_id), ("plan_id", plan_id),
                        ("target", target)):
        if not isinstance(value, str) or not value.strip() or value != value.strip():
            return {"status": "blocked", "reason": f"{name} must be normalized non-empty text"}
    if not _valid_target(target):
        return {"status": "blocked", "reason": "target must be a bare hostname or IP literal"}
    if core.store.get_mission(mission_id) is None:
        return {"status": "blocked", "reason": f"unknown mission: {mission_id}"}
    try:
        reload_scope = getattr(core.scope, "load", None)
        if callable(reload_scope):
            reload_scope()
        scope = core.scope.check_for_pinned_execution(target)
    except Exception:
        return {"status": "blocked", "reason": "pinned security.txt scope evaluation failed; no plan was created"}
    if not getattr(scope, "allowed", False):
        return {"status": "blocked", "reason": f"target is outside current pinned-network scope: {getattr(scope, 'reason', '')}"}
    try:
        manifest = core.providers.manifest_for(CAPABILITY_ID)
    except (LookupError, ValueError, TypeError, RuntimeError):
        return {"status": "blocked", "reason": "no V2 security.txt provider is registered"}
    target_type = "ip" if _is_ip_literal(target) else "hostname"
    if (manifest.capability_id != CAPABILITY_ID or manifest.scope_mode != "pinned_network"
            or "https" not in manifest.protocols or manifest.impact != "moderate"
            or target_type not in manifest.target_types
            or manifest.input_schema.get("properties") != {}
            or bool(manifest.input_schema.get("required"))
            or manifest.input_schema.get("additionalProperties") is not False):
        return {"status": "blocked", "reason": "security.txt provider contract differs from the fixed HTTPS operation"}
    readiness = next((item for item in core.capability_inventory()
        if isinstance(item, dict) and item.get("capability_id") == CAPABILITY_ID
        and item.get("provider_id") == manifest.provider_id), None)
    if not readiness or any(readiness.get(key) is not True
            for key in ("selected_for_execution", "installed", "executable")):
        return {"status": "blocked", "reason": "V2 security.txt provider is not selected and ready"}
    task_id = "security-txt-1"
    task = WorkflowTask(id=task_id, capability_id=CAPABILITY_ID, target=target, inputs={},
        permissions=manifest.permissions, impact=manifest.impact, timeout_s=manifest.timeout_s,
        idempotency_key=uuid.uuid5(uuid.NAMESPACE_URL,
            f"whaxon:passive-security-txt-recon:{mission_id}:{plan_id}").hex)
    try:
        core.providers.resolve_task(task, require_installed=True)
    except (LookupError, ValueError, TypeError, RuntimeError):
        return {"status": "blocked", "reason": "V2 security.txt provider or target compatibility check failed"}
    plan = WorkflowPlan(mission_id=mission_id, metadata={"provider_bindings": {task_id: {
        "provider_id": manifest.provider_id,
            "provider_version": manifest.provider_version,
            "manifest_fingerprint": manifest.fingerprint,
    }}}, tasks=(task,))
    return {"status": "proposed", "plan_id": plan_id, "plan": plan.to_dict(),
        "digest": plan.digest, "capability_id": CAPABILITY_ID,
        "provider_id": manifest.provider_id,
            "provider_version": manifest.provider_version, "manifest_fingerprint": manifest.fingerprint,
        "execution_submitted": False, "approval_granted": False}


def propose_passive_headers_recon_plan(
    core,
    *,
    mission_id: str,
    plan_id: str,
    target: str,
) -> dict:
    """Prepare one fixed root-response security-header request for review."""
    from .headers_v2 import CAPABILITY_ID, _valid_target

    for name, value in (("mission_id", mission_id), ("plan_id", plan_id),
                        ("target", target)):
        if not isinstance(value, str) or not value.strip() or value != value.strip():
            return {"status": "blocked", "reason": f"{name} must be normalized non-empty text"}
    if not _valid_target(target):
        return {"status": "blocked", "reason": "target must be a bare hostname or IP literal"}
    if core.store.get_mission(mission_id) is None:
        return {"status": "blocked", "reason": f"unknown mission: {mission_id}"}
    try:
        reload_scope = getattr(core.scope, "load", None)
        if callable(reload_scope):
            reload_scope()
        scope = core.scope.check_for_pinned_execution(target)
    except Exception:
        return {"status": "blocked", "reason": "pinned headers scope evaluation failed; no plan was created"}
    if not getattr(scope, "allowed", False):
        return {"status": "blocked", "reason": f"target is outside current pinned-network scope: {getattr(scope, 'reason', '')}"}
    try:
        manifest = core.providers.manifest_for(CAPABILITY_ID)
    except (LookupError, ValueError, TypeError, RuntimeError):
        return {"status": "blocked", "reason": "no V2 headers provider is registered"}
    target_type = "ip" if _is_ip_literal(target) else "hostname"
    if (manifest.capability_id != CAPABILITY_ID or manifest.scope_mode != "pinned_network"
            or "https" not in manifest.protocols or manifest.impact != "moderate"
            or target_type not in manifest.target_types
            or manifest.input_schema.get("properties") != {}
            or bool(manifest.input_schema.get("required"))
            or manifest.input_schema.get("additionalProperties") is not False):
        return {"status": "blocked", "reason": "headers provider contract differs from the fixed HTTPS operation"}
    readiness = next((item for item in core.capability_inventory()
        if isinstance(item, dict) and item.get("capability_id") == CAPABILITY_ID
        and item.get("provider_id") == manifest.provider_id), None)
    if not readiness or any(readiness.get(key) is not True
            for key in ("selected_for_execution", "installed", "executable")):
        return {"status": "blocked", "reason": "V2 headers provider is not selected and ready"}
    task_id = "headers-1"
    task = WorkflowTask(id=task_id, capability_id=CAPABILITY_ID, target=target, inputs={},
        permissions=manifest.permissions, impact=manifest.impact, timeout_s=manifest.timeout_s,
        idempotency_key=uuid.uuid5(uuid.NAMESPACE_URL,
            f"whaxon:passive-headers-recon:{mission_id}:{plan_id}").hex)
    try:
        core.providers.resolve_task(task, require_installed=True)
    except (LookupError, ValueError, TypeError, RuntimeError):
        return {"status": "blocked", "reason": "V2 headers provider or target compatibility check failed"}
    plan = WorkflowPlan(mission_id=mission_id, metadata={"provider_bindings": {task_id: {
        "provider_id": manifest.provider_id,
            "provider_version": manifest.provider_version, "manifest_fingerprint": manifest.fingerprint,
    }}}, tasks=(task,))
    return {"status": "proposed", "plan_id": plan_id, "plan": plan.to_dict(),
        "digest": plan.digest, "capability_id": CAPABILITY_ID,
        "provider_id": manifest.provider_id,
            "provider_version": manifest.provider_version, "manifest_fingerprint": manifest.fingerprint,
        "execution_submitted": False, "approval_granted": False}


def _propose_single_pinned_https_recon_plan(
    core,
    *,
    mission_id: str,
    plan_id: str,
    target: str,
    capability_id: str,
    label: str,
    task_id: str,
) -> dict:
    from .http_recon_v2 import _valid_target

    for name, value in (("mission_id", mission_id), ("plan_id", plan_id),
                        ("target", target)):
        if not isinstance(value, str) or not value.strip() or value != value.strip():
            return {"status": "blocked", "reason": f"{name} must be normalized non-empty text"}
    if not _valid_target(target):
        return {"status": "blocked", "reason": "target must be a bare hostname or IP literal"}
    if core.store.get_mission(mission_id) is None:
        return {"status": "blocked", "reason": f"unknown mission: {mission_id}"}
    try:
        reload_scope = getattr(core.scope, "load", None)
        if callable(reload_scope):
            reload_scope()
        scope = core.scope.check_for_pinned_execution(target)
    except Exception:
        return {"status": "blocked", "reason": f"pinned {label} scope evaluation failed; no plan was created"}
    if not getattr(scope, "allowed", False):
        return {"status": "blocked", "reason": f"target is outside current pinned-network scope: {getattr(scope, 'reason', '')}"}
    try:
        manifest = core.providers.manifest_for(capability_id)
    except (LookupError, ValueError, TypeError, RuntimeError):
        return {"status": "blocked", "reason": f"no V2 {label} provider is registered"}
    target_type = "ip" if _is_ip_literal(target) else "hostname"
    if (manifest.capability_id != capability_id or manifest.scope_mode != "pinned_network"
            or "https" not in manifest.protocols or manifest.impact != "moderate"
            or target_type not in manifest.target_types
            or manifest.input_schema.get("properties") != {}
            or bool(manifest.input_schema.get("required"))
            or manifest.input_schema.get("additionalProperties") is not False):
        return {"status": "blocked", "reason": f"{label} provider contract differs from the fixed HTTPS operation"}
    readiness = next((item for item in core.capability_inventory()
        if isinstance(item, dict) and item.get("capability_id") == capability_id
        and item.get("provider_id") == manifest.provider_id), None)
    if not readiness or any(readiness.get(key) is not True
            for key in ("selected_for_execution", "installed", "executable")):
        return {"status": "blocked", "reason": f"V2 {label} provider is not selected and ready"}
    task = WorkflowTask(id=task_id, capability_id=capability_id, target=target, inputs={},
        permissions=manifest.permissions, impact=manifest.impact, timeout_s=manifest.timeout_s,
        idempotency_key=uuid.uuid5(uuid.NAMESPACE_URL,
            f"whaxon:passive-{label}-recon:{mission_id}:{plan_id}").hex)
    try:
        core.providers.resolve_task(task, require_installed=True)
    except (LookupError, ValueError, TypeError, RuntimeError):
        return {"status": "blocked", "reason": f"V2 {label} provider or target compatibility check failed"}
    plan = WorkflowPlan(mission_id=mission_id, metadata={"provider_bindings": {task_id: {
        "provider_id": manifest.provider_id,
        "provider_version": manifest.provider_version,
        "manifest_fingerprint": manifest.fingerprint,
    }}}, tasks=(task,))
    return {"status": "proposed", "plan_id": plan_id, "plan": plan.to_dict(),
        "digest": plan.digest, "capability_id": capability_id,
        "provider_id": manifest.provider_id,
        "provider_version": manifest.provider_version,
        "manifest_fingerprint": manifest.fingerprint,
        "execution_submitted": False, "approval_granted": False}


def propose_passive_tech_recon_plan(
    core, *, mission_id: str, plan_id: str, target: str,
) -> dict:
    """Prepare one fixed root-response technology fingerprinting request for review."""
    from .web_recon_checks_v2 import TECH_CAPABILITY_ID

    return _propose_single_pinned_https_recon_plan(
        core, mission_id=mission_id, plan_id=plan_id, target=target,
        capability_id=TECH_CAPABILITY_ID, label="tech", task_id="tech-1",
    )


def propose_passive_cookies_recon_plan(
    core, *, mission_id: str, plan_id: str, target: str,
) -> dict:
    """Prepare one fixed root-response Set-Cookie flag audit request for review."""
    from .web_recon_checks_v2 import COOKIES_CAPABILITY_ID

    return _propose_single_pinned_https_recon_plan(
        core, mission_id=mission_id, plan_id=plan_id, target=target,
        capability_id=COOKIES_CAPABILITY_ID, label="cookies", task_id="cookies-1",
    )


def propose_passive_waf_recon_plan(
    core, *, mission_id: str, plan_id: str, target: str,
) -> dict:
    """Prepare one fixed root-response WAF/CDN fingerprinting request for review."""
    from .web_recon_checks_v2 import WAF_CAPABILITY_ID

    return _propose_single_pinned_https_recon_plan(
        core, mission_id=mission_id, plan_id=plan_id, target=target,
        capability_id=WAF_CAPABILITY_ID, label="waf", task_id="waf-1",
    )


def propose_passive_recon_plan(
    core,
    *,
    mission_id: str,
    plan_id: str,
    target: str,
    checks: list[str] | None = None,
) -> dict:
    """Build one reviewable plan from the fixed V2 recon providers available.

    No provider is dispatched. If checks are omitted, unimplemented or
    unavailable checks are reported as omissions. If checks are explicit, any
    unsupported or unavailable check blocks the whole proposal.
    """
    from .workflow import WorkflowPlan, WorkflowTask

    builders = {
        "dns": propose_passive_dns_plan,
        "dns_full": propose_dns_full_posture_plan,
        "ssl": propose_tls_certificate_plan,
        "https": propose_passive_https_recon_plan,
        "redirects": propose_passive_redirect_observation_plan,
        "robots": propose_passive_robots_recon_plan,
        "security_txt": propose_passive_security_txt_recon_plan,
    }
    # The fixed HTTPS profile performs one GET and emits header, technology,
    # cookie, and WAF observations together. These aliases select that one
    # admitted task; they must not be reported as unsupported or dispatched as
    # duplicate requests when more than one bundled check is requested.
    bundled_checks = {
        "headers": "https", "tech": "https", "cookies": "https", "waf": "https",
    }
    for name, value in (("mission_id", mission_id), ("plan_id", plan_id), ("target", target)):
        if not isinstance(value, str) or not value.strip() or value != value.strip():
            return {"status": "blocked", "reason": f"{name} must be normalized non-empty text"}
    if checks is not None and (
        not isinstance(checks, list)
        or any(not isinstance(name, str) or not name or name != name.strip() for name in checks)
    ):
        return {"status": "blocked", "reason": "recon checks must be normalized strings"}
    requested = tuple(checks) if checks is not None else PASSIVE_RECON_CHECKS
    explicit = checks is not None
    if not requested or len(set(requested)) != len(requested):
        return {"status": "blocked", "reason": "recon checks must be a non-empty unique list"}
    unsupported = [name for name in requested if name not in builders and name not in bundled_checks]
    if unsupported:
        return {
            "status": "blocked",
            "reason": f"no V2 recon provider is admitted for checks: {', '.join(unsupported)}",
            "execution_submitted": False,
            "approval_granted": False,
        }
    if core.store.get_mission(mission_id) is None:
        return {"status": "blocked", "reason": f"unknown mission: {mission_id}"}

    tasks: list[WorkflowTask] = []
    provider_bindings: dict[str, dict[str, str]] = {}
    included: list[str] = []
    omitted: list[dict[str, str]] = []
    processed: dict[str, tuple[bool, str | None]] = {}
    provider_outputs_by_check = {
        "https": [
            "http_header_missing", "tech_detected", "open_port",
            "cookie_insecure", "waf_detected",
        ],
    }
    provider_outputs: dict[str, list[str]] = {}
    for check in requested:
        provider_check = bundled_checks.get(check, check)
        if provider_check in processed:
            ready, reason = processed[provider_check]
            if ready:
                included.append(check)
            elif not explicit:
                omitted.append({
                    "check": check,
                    "reason": str(reason or "provider proposal unavailable")[:512],
                    "disposition": "provider_unavailable",
                })
            continue
        builder = builders[provider_check]
        proposal = builder(
            core, mission_id=mission_id,
            plan_id=f"{plan_id}-{provider_check}", target=target,
        )
        if not isinstance(proposal, dict) or proposal.get("status") != "proposed":
            reason = (
                proposal.get("reason", "provider proposal was malformed")
                if isinstance(proposal, dict) else "provider proposal was malformed"
            )
            if explicit:
                return {
                    "status": "blocked",
                    "reason": f"requested {check} check is unavailable: {reason}",
                    "execution_submitted": False,
                    "approval_granted": False,
                }
            processed[provider_check] = (False, str(reason))
            omitted.append({
                "check": check,
                "reason": str(reason)[:512],
                "disposition": "provider_unavailable",
            })
            continue
        child_plan = proposal.get("plan")
        child_tasks = child_plan.get("tasks") if isinstance(child_plan, dict) else None
        metadata = child_plan.get("metadata") if isinstance(child_plan, dict) else None
        bindings = metadata.get("provider_bindings") if isinstance(metadata, dict) else None
        if not isinstance(child_tasks, list) or len(child_tasks) != 1 or not isinstance(bindings, dict):
            return {
                "status": "blocked",
                "reason": f"{check} provider returned a malformed fixed plan",
                "execution_submitted": False,
                "approval_granted": False,
            }
        source_task = child_tasks[0]
        source_id = source_task.get("id") if isinstance(source_task, dict) else None
        binding = bindings.get(source_id) if isinstance(source_id, str) else None
        if (
            not isinstance(binding, dict)
            or not isinstance(binding.get("provider_id"), str)
            or not isinstance(binding.get("provider_version"), str)
            or not binding.get("provider_version")
            or not isinstance(binding.get("manifest_fingerprint"), str)
        ):
            return {
                "status": "blocked",
                "reason": f"{check} provider returned an incomplete manifest binding",
                "execution_submitted": False,
                "approval_granted": False,
            }
        task_id = f"task-{provider_check}"
        try:
            task = WorkflowTask.from_dict({**source_task, "id": task_id})
        except (TypeError, ValueError, KeyError) as exc:
            return {
                "status": "blocked",
                "reason": f"{check} provider returned an invalid task: {exc}",
                "execution_submitted": False,
                "approval_granted": False,
            }
        tasks.append(task)
        provider_bindings[task_id] = {
            "provider_id": binding["provider_id"],
            "provider_version": binding["provider_version"],
            "manifest_fingerprint": binding["manifest_fingerprint"],
        }
        provider_outputs[task_id] = provider_outputs_by_check.get(provider_check, [])
        processed[provider_check] = (True, None)
        included.append(check)

    included = [
        check for check in requested
        if processed.get(bundled_checks.get(check, check), (False, None))[0]
    ]

    if not tasks:
        return {
            "status": "blocked",
            "reason": "no requested recon checks have a ready V2 provider",
            "included_checks": [],
            "omitted_checks": omitted,
            "execution_submitted": False,
            "approval_granted": False,
        }
    coverage_contract = {
        "schema_version": 1,
        "checklist": list(PASSIVE_RECON_CHECKS),
        "requested": list(requested),
        "included": list(included),
        "dispositions": [
            {"check_id": item["check"], "disposition": item["disposition"]}
            for item in omitted
            if item.get("disposition") in {
                "unsupported", "provider_unavailable", "inaccessible",
            }
        ],
    }
    plan = WorkflowPlan(
        mission_id=mission_id,
        tasks=tuple(tasks),
        metadata={
            "proposal_type": "passive_recon",
            "coverage_contract": coverage_contract,
            "provider_bindings": provider_bindings,
            "requested_checks": list(requested),
            "included_checks": included,
            "omitted_checks": omitted,
            "provider_outputs": provider_outputs,
        },
    )
    return {
        "status": "proposed",
        "plan_id": plan_id,
        "plan": plan.to_dict(),
        "digest": plan.digest,
        "included_checks": included,
        "omitted_checks": omitted,
        "execution_submitted": False,
        "approval_granted": False,
    }



def propose_capability_workflow_plan(
    core,
    *,
    mission_id: str,
    plan_id: str,
    capability_id: str,
    target: str,
    inputs: dict | None = None,
) -> dict:
    """Prepare one typed V2 capability plan from its registered input contract.

    The provider's own resolver revalidates exact target, schema, installation,
    authorization mode, and manifest binding. This helper does not save,
    approve, queue, or execute the plan.
    """
    for name, value in (
        ("mission_id", mission_id), ("plan_id", plan_id),
        ("capability_id", capability_id), ("target", target),
    ):
        if not isinstance(value, str) or not value.strip() or value != value.strip():
            return {"status": "blocked", "reason": f"{name} must be normalized non-empty text"}
    if len(target) > 2048:
        return {"status": "blocked", "reason": "target exceeds allowed limits"}
    if inputs is None:
        inputs = {}
    if not isinstance(inputs, dict):
        return {"status": "blocked", "reason": "inputs must be a JSON object"}
    if core.store.get_mission(mission_id) is None:
        return {"status": "blocked", "reason": f"unknown mission: {mission_id}"}

    try:
        reload_scope = getattr(core.scope, "load", None)
        if not callable(reload_scope):
            return {"status": "blocked", "reason": "scope refresh is unavailable"}
        reload_scope()
        check_scope = getattr(core.scope, "check_for_execution", None)
        if not callable(check_scope):
            return {"status": "blocked", "reason": "execution scope check is unavailable"}
        decision = check_scope(target)
    except Exception:
        return {"status": "blocked", "reason": "scope evaluation failed; no plan was created"}
    if not getattr(decision, "allowed", False):
        return {
            "status": "blocked",
            "reason": f"target is outside current scope: {getattr(decision, 'reason', '')}",
        }

    try:
        manifest = core.providers.manifest_for(capability_id)
        if manifest.capability_id != capability_id:
            raise ValueError("provider capability does not match the request")
        from .providers import pin_hydra_credential_sources
        inputs = pin_hydra_credential_sources(capability_id, inputs)
        task_id = "task-1"
        task = WorkflowTask(
            id=task_id,
            capability_id=capability_id,
            target=target,
            inputs=inputs,
            permissions=manifest.permissions,
            impact=manifest.impact,
            timeout_s=manifest.timeout_s,
            idempotency_key=uuid.uuid5(
                uuid.NAMESPACE_URL,
                f"whaxon:capability-proposal:{mission_id}:{plan_id}",
            ).hex,
        )
        resolution = core.providers.resolve_task(task, require_installed=True)
        if capability_id == "tool.hydra":
            authorize_secondary = getattr(core, "_authorize_hydra_secondary_targets", None)
            if not callable(authorize_secondary) or authorize_secondary(task) is not True:
                raise ValueError("Hydra proxy URL effects are outside current exact scope or cannot be pinned")
        if resolution.manifest.fingerprint != manifest.fingerprint:
            raise ValueError("provider manifest binding changed during proposal")
    except (LookupError, ValueError, TypeError, RuntimeError) as exc:
        return {"status": "blocked", "reason": f"capability is not ready for this task: {str(exc)[:512]}"}

    plan = WorkflowPlan(
        mission_id=mission_id,
        metadata={
            "proposal_type": "capability",
            "coverage_contract": {
                "schema_version": 1,
                "checklist": [capability_id],
                "requested": [capability_id],
                "included": [capability_id],
                "dispositions": [],
            },
            "provider_bindings": {task_id: {
                "provider_id": manifest.provider_id,
                "provider_version": manifest.provider_version,
                "manifest_fingerprint": manifest.fingerprint,
            }},
        },
        tasks=(task,),
    )
    return {
        "status": "proposed",
        "plan_id": plan_id,
        "plan": plan.to_dict(),
        "digest": plan.digest,
        "capability_id": capability_id,
        "provider_id": manifest.provider_id,
        "provider_version": manifest.provider_version,
        "manifest_fingerprint": manifest.fingerprint,
        "registry_digest": resolution.registry_digest,
        "execution_submitted": False,
        "approval_granted": False,
    }


def propose_impacket_workflow_plan(
    core, *, mission_id: str, plan_id: str, operation: str,
    target: str, inputs: dict | None = None,
) -> dict:
    """Prepare a plan for one canonical, typed Impacket operation."""
    from .impacket_v2 import operation_for_name
    try:
        selected = operation_for_name(operation)
    except LookupError as exc:
        return {"status": "blocked", "reason": str(exc)}
    if inputs is not None and not isinstance(inputs, dict):
        return {"status": "blocked", "reason": "inputs must be a JSON object"}
    proposal = propose_capability_workflow_plan(
        core, mission_id=mission_id, plan_id=plan_id,
        capability_id=selected.capability_id, target=target, inputs=inputs or {},
    )
    if proposal.get("status") == "proposed":
        proposal = dict(proposal)
        proposal["impacket_operation"] = selected.operation_id
        proposal["catalog_tool_id"] = selected.catalog_tool_id
        proposal["credential_policy"] = selected.credential_policy
        proposal["evidence_policy"] = selected.evidence_policy
    return proposal
