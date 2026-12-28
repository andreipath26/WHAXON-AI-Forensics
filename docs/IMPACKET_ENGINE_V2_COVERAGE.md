# Impacket Engine V2 coverage

This document is the explicit admission boundary for the Impacket adapter and
catalog surface.  Parser support does not grant execution permission.

## Admitted operations

| Operation | Capability | Catalog entry | Typed provider | Evidence/credential boundary |
|---|---|---|---|---|
| Catalog secretsdump alias | `tool.impacket` | `impacket` | `whaxon.session.smb` | encrypted task-bound evidence; environment-only SMB credentials |
| Remote/SAM secretsdump | `session.smb.secretsdump` | `impacket` | `whaxon.session.smb` | encrypted task-bound evidence; terminal partial seal on failure |
| Share enumeration | `session.smb.shares` | `smb_shares` | `whaxon.session.smb` | durable output/findings and sealed provider result |
| Share root listing | `session.smb.list` | `smb_ls` | `whaxon.session.smb` | durable output/findings and sealed provider result |
| WMI command | `session.wmi.command` | `wmi_exec` | `whaxon.session.command` | durable command/output evidence; explicit DCOM RPC range; already-supported free-form command, still approval-gated |
| WMI identity | `session.wmi.identity` | `wmi_exec` | `whaxon.session.command` | fixed `whoami`; durable output evidence; explicit DCOM RPC range |
| WMI system info | `session.wmi.system_info` | `wmi_exec` | `whaxon.session.command` | fixed `systeminfo`; durable output evidence; explicit DCOM RPC range |
| WMI hostname | `session.wmi.hostname` | `wmi_exec` | `whaxon.session.command` | fixed `hostname`; durable output evidence; explicit DCOM RPC range |

All eight operations have a `CapabilityManifest`, exact input schema, provider
binding, scope re-check, approval-bound workflow task, credential isolation,
and evidence-producing dispatch path.  They can be proposed through the
generic capability API or the dedicated `impacket` workflow proposal client.

## Scope boundary

The current repository scope is the eight operations above: those are the only
Impacket operations present in the canonical catalog, registered adapter
dispatch, typed session providers, and client proposal surfaces. The legacy `ssh_cmd` row is separately reconciled to its typed fixed SSH identity, system-information, and hostname capabilities; those operations use OpenSSH, not Impacket, and are not part of this Impacket count. Historical
design references to other upstream Impacket scripts are recorded in
`core/impacket_v2.py` as audit markers, not treated as executable operations.
They cannot enter the system merely because an executable happens to be
installed; adding one requires adding it to the catalog and completing the
same typed manifest/provider/authorization/credential/evidence/proposal
contract.

The legacy adapter remains parse-only. No Impacket subprocess can be reached
through the adapter or an untyped client route.
