"""Canonical Engine V2 contract for the repository's Impacket surface.

This module is deliberately small and declarative. It is the single source of
truth for the Impacket operations represented by the current repository
surface: catalog entries, adapters, typed session clients, and proposal APIs.
The legacy adapter may parse output for reporting, but it is never an
execution authority. Every represented operation must have a typed provider
binding and a workflow proposal path.
"""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class ImpacketOperation:
    operation_id: str
    capability_id: str
    catalog_tool_id: str
    provider_id: str
    executable: str
    adapter_id: str
    description: str
    credential_policy: str
    evidence_policy: str


# Keep this list aligned with the actual provider bindings and catalog row.
ADMITTED_IMPACKET_OPERATIONS: tuple[ImpacketOperation, ...] = (
    ImpacketOperation(
        operation_id="catalog.impacket",
        capability_id="tool.impacket",
        catalog_tool_id="impacket",
        provider_id="whaxon.session.smb",
        executable="impacket-secretsdump",
        adapter_id="impacket",
        description="catalog alias for the fixed secretsdump operation",
        credential_policy="WHAXON_SMB_PASS and WHAXON_SMB_DOMAIN environment only; never plan inputs or argv",
        evidence_policy="encrypted task-bound sensitive evidence with terminal partial seal on failure",
    ),
    ImpacketOperation(
        operation_id="secretsdump.default_remote",
        capability_id="session.smb.secretsdump",
        catalog_tool_id="impacket",
        provider_id="whaxon.session.smb",
        executable="impacket-secretsdump",
        adapter_id="impacket",
        description="fixed remote SAM/LSA secretsdump",
        credential_policy="WHAXON_SMB_PASS and WHAXON_SMB_DOMAIN environment only; never plan inputs or argv",
        evidence_policy="encrypted task-bound sensitive evidence with terminal partial seal on failure",
    ),
    ImpacketOperation(
        operation_id="smbclient.shares",
        capability_id="session.smb.shares",
        catalog_tool_id="smb_shares",
        provider_id="whaxon.session.smb",
        executable="impacket-smbclient",
        adapter_id="smb_shares",
        description="bounded SMB share enumeration",
        credential_policy="WHAXON_SMB_PASS and WHAXON_SMB_DOMAIN environment only; never plan inputs or argv",
        evidence_policy="durable stdout, parsed findings and sealed provider result",
    ),
    ImpacketOperation(
        operation_id="smbclient.list",
        capability_id="session.smb.list",
        catalog_tool_id="smb_ls",
        provider_id="whaxon.session.smb",
        executable="impacket-smbclient",
        adapter_id="smb_ls",
        description="bounded root listing of one explicitly named SMB share",
        credential_policy="WHAXON_SMB_PASS and WHAXON_SMB_DOMAIN environment only; never plan inputs or argv",
        evidence_policy="durable stdout, parsed findings and sealed provider result",
    ),
    ImpacketOperation(
        operation_id="wmiexec.command",
        capability_id="session.wmi.command",
        catalog_tool_id="wmi_exec",
        provider_id="whaxon.session.command",
        executable="impacket-wmiexec",
        adapter_id="wmi_exec",
        description="one exact WMI command with an explicit DCOM RPC range",
        credential_policy="WHAXON_WMI_PASS/DOMAIN or SMB fallback environment only; never plan inputs or argv",
        evidence_policy="durable command/output evidence and sealed provider result",
    ),
    ImpacketOperation(
        operation_id="wmiexec.identity",
        capability_id="session.wmi.identity",
        catalog_tool_id="wmi_exec",
        provider_id="whaxon.session.command",
        executable="impacket-wmiexec",
        adapter_id="wmi_exec",
        description="fixed read-only WMI identity inspection",
        credential_policy="WHAXON_WMI_PASS/DOMAIN or SMB fallback environment only; never plan inputs or argv",
        evidence_policy="durable command/output evidence and sealed provider result",
    ),
    ImpacketOperation(
        operation_id="wmiexec.system_info",
        capability_id="session.wmi.system_info",
        catalog_tool_id="wmi_exec",
        provider_id="whaxon.session.command",
        executable="impacket-wmiexec",
        adapter_id="wmi_exec",
        description="fixed read-only WMI system-information inspection",
        credential_policy="WHAXON_WMI_PASS/DOMAIN or SMB fallback environment only; never plan inputs or argv",
        evidence_policy="durable command/output evidence and sealed provider result",
    ),
    ImpacketOperation(
        operation_id="wmiexec.hostname",
        capability_id="session.wmi.hostname",
        catalog_tool_id="wmi_exec",
        provider_id="whaxon.session.command",
        executable="impacket-wmiexec",
        adapter_id="wmi_exec",
        description="fixed read-only WMI hostname inspection",
        credential_policy="WHAXON_WMI_PASS/DOMAIN or SMB fallback environment only; never plan inputs or argv",
        evidence_policy="durable command/output evidence and sealed provider result",
    ),
)

# These names occur only in historical design prose; they are not current
# catalog entries, adapter operations, or client capabilities. They remain an
# audit marker so a future catalog addition must receive a typed contract.
HISTORICAL_IMPACKET_REFERENCES: tuple[str, ...] = (
    "smbexec",
    "psexec",
    "atexec",
    "dcomexec",
    "ntlmrelayx",
    "rpcdump",
    "samrdump",
    "lookupsid",
    "regsecrets",
    "GetUserSPNs",
    "GetNPUsers",
    "secretsdump.pass_the_hash",
    "secretsdump.cachedump",
    "secretsdump.nogsecrets",
    "mssqlclient",
    "ldapdomaindump",
    "ticket_converter",
    "ticketer",
    "goldenPac",
)

ADMITTED_IMPACKET_CAPABILITY_IDS = frozenset(
    operation.capability_id for operation in ADMITTED_IMPACKET_OPERATIONS
)
ADMITTED_IMPACKET_CATALOG_IDS = frozenset(
    operation.catalog_tool_id for operation in ADMITTED_IMPACKET_OPERATIONS
)


def operation_for_capability(capability_id: str) -> ImpacketOperation:
    for operation in ADMITTED_IMPACKET_OPERATIONS:
        if operation.capability_id == capability_id:
            return operation
    raise LookupError(f"unsupported Impacket capability: {capability_id}")


def operation_for_catalog_tool(tool_id: str) -> ImpacketOperation:
    for operation in ADMITTED_IMPACKET_OPERATIONS:
        if operation.catalog_tool_id == tool_id:
            return operation
    raise LookupError(f"unsupported Impacket catalog tool: {tool_id}")


def operation_for_name(name: str) -> ImpacketOperation:
    """Resolve a stable operation, capability, or catalog identity exactly."""
    if not isinstance(name, str) or not name.strip():
        raise LookupError("Impacket operation name is required")
    normalized = name.strip()
    for operation in ADMITTED_IMPACKET_OPERATIONS:
        if normalized in {
            operation.operation_id,
            operation.capability_id,
            operation.catalog_tool_id,
        }:
            return operation
    raise LookupError(f"unsupported Impacket operation: {normalized}")


def assert_provider_bindings(manifests) -> None:
    """Fail closed if an admitted operation loses its typed provider binding."""
    by_capability = {manifest.capability_id: manifest for manifest in manifests}
    missing = ADMITTED_IMPACKET_CAPABILITY_IDS - set(by_capability)
    if missing:
        raise RuntimeError(
            "admitted Impacket capabilities lack typed providers: "
            + ", ".join(sorted(missing))
        )
    for operation in ADMITTED_IMPACKET_OPERATIONS:
        manifest = by_capability[operation.capability_id]
        if manifest.provider_id != operation.provider_id:
            raise RuntimeError(
                f"Impacket capability {operation.capability_id} is bound to "
                f"{manifest.provider_id}, expected {operation.provider_id}"
            )

    # The catalog row is a public contract. Keep it synchronized with the
    # typed provider set so a capability cannot be provider-only or catalog-only.
    import json
    from pathlib import Path
    catalog_path = Path(__file__).resolve().parents[1] / "data" / "tools.json"
    try:
        document = json.loads(catalog_path.read_text(encoding="utf-8"))
        rows = {
            item["id"]: item for item in document["tools"]
            if item.get("id") in {"impacket", "wmi_exec"}
        }
    except (OSError, UnicodeError, ValueError, StopIteration, KeyError) as exc:
        raise RuntimeError("could not load the canonical Impacket/WMI catalog rows") from exc
    expected_by_catalog: dict[str, set[str]] = {}
    for operation in ADMITTED_IMPACKET_OPERATIONS:
        expected_by_catalog.setdefault(operation.catalog_tool_id, set()).add(
            operation.capability_id
        )
    for catalog_tool_id, expected in expected_by_catalog.items():
        row = rows.get(catalog_tool_id)
        if row is None:
            raise RuntimeError(f"missing canonical catalog row: {catalog_tool_id}")
        declared = set(row.get("v2_capability_ids") or ())
        if declared != expected:
            raise RuntimeError(
                f"{catalog_tool_id} catalog/provider capability drift: "
                f"catalog_only={sorted(declared - expected)}, "
                f"provider_only={sorted(expected - declared)}"
            )
