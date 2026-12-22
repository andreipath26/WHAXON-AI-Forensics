# Engine V2 Session Transport Contract

Status: Batch 3 Slice B boundary implemented.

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
| WMI | `session.wmi.command` |

This boundary does not create a new provider or expand command scope. Existing
typed providers remain responsible for input validation, current scope,
manifest pinning, approval, credential handling, network confinement,
cancellation, and evidence sealing.

## Transport ownership

- Metasploit fixed operations are owned by `MsfSessionCapabilityProvider`.
- SMB shares/listing/secretsdump are owned by `SmbSessionCapabilityProvider`.
- SSH and WMI commands are owned by `CommandSessionCapabilityProvider` and
  `propose_session_command_workflow_plan`.
- Legacy web Metasploit command, session-command, and port-forward routes remain
  default-deny (`410`) and do not call their transport clients.
- Port-forward creation/inspection/cleanup has no admitted V2 capability yet;
  it remains closed pending a typed plan-bound pivot provider.

Private transport primitives may still be exercised by their owning typed
provider. They are not public admission surfaces.

## Regression evidence

`tests/test_runner_session_admission.py` proves that all four public session
transport families reject bare legacy calls, reject missing scheduler attempt
identity, and reject capability/transport mismatches. Existing Metasploit
route and port-forward tests prove the legacy HTTP authorities remain closed.
