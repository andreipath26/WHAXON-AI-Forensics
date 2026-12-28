# Engine V2 Session Transport Contract

Status: Engine V2 session transport boundary implemented.

## Admission rule

`ToolRunner.run_in_session()` is not a legacy execution API. It accepts a
session dispatch only when the caller provides a scheduler-owned `WorkflowTask`
with `_plan_id` and `_attempt_id` set by the approved workflow claim. A bare
call, or a task without an active attempt identity, is rejected before any
remote transport is reached.

The task capability must match the transport:

| Transport | Required capability family |
| --- | --- |
| Metasploit RPC session | `session.msf.*` |
| SSH | `session.ssh.command` |
| SMB | `session.smb.*` |
| WMI | `session.wmi.command` or one of the fixed `session.wmi.identity`, `session.wmi.system_info`, `session.wmi.hostname` operations |

This boundary does not create a new provider or expand command scope. Existing
typed providers remain responsible for input validation, current scope,
manifest pinning, approval, credential handling, network confinement,
cancellation, and evidence sealing.

## Transport ownership

- Metasploit fixed operations are owned by `MsfSessionCapabilityProvider`.
- SMB shares/listing/secretsdump are owned by `SmbSessionCapabilityProvider`.
- SSH and WMI commands are owned by `CommandSessionCapabilityProvider` and
  `propose_session_command_workflow_plan`. Fixed WMI inspection operations are
  also exposed through `propose_fixed_session_workflow_plan`; they carry no
  caller-supplied command field and use the same DCOM range, scope, approval,
  credential, and evidence controls.
- Legacy web Metasploit command and session-command routes remain default-deny
  (`410`) and do not call their transport clients.
- Port-forward creation/inspection/cleanup and pivot discovery are admitted only
  through the typed `MsfNetworkCapabilityProvider` capabilities
  (`session.msf.portfwd.*`, `session.msf.pivot.detect`,
  `session.msf.routes.list`, and `session.msf.pivots.detect`). Their HTTP
  handlers create plan-bound proposals; they do not execute RPC or grant
  approval. The provider performs the live-session identity, scope, approval,
  durable-attempt, cancellation, and evidence-sealing checks at dispatch.

Private transport primitives may still be exercised by their owning typed
provider. They are not public admission surfaces.

## Regression evidence

`tests/test_runner_session_admission.py` proves that all four public session
transport families reject bare legacy calls, reject missing scheduler attempt
identity, and reject capability/transport mismatches. The MSF network-provider
and route tests prove port-forward/pivot operations are proposal-only at the
HTTP boundary and execute only through the typed provider after approval.
