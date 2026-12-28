# Engine V2 SSH parity audit

Status: bounded typed parity implemented; external SSH lab qualification remains
open.

## Legacy capability and typed owner

| Legacy surface | Legacy behavior | Typed Engine V2 owner | Client exposure |
| --- | --- | --- | --- |
| `ssh_cmd` / `ToolRunner._run_ssh_session` | Runs the caller-supplied command over OpenSSH, defaults to TCP 22, accepts `ssh:user@host[:port]`, uses `BatchMode`, `ConnectTimeout=5`, `StrictHostKeyChecking=accept-new`, disables agent forwarding and clear-forwardings, preserves only the operator SSH agent socket, and returns transport exit/error output. | `CommandSessionCapabilityProvider` / `session.ssh.command` | CLI `plan propose-session-command`, `POST /api/v2/workflow-proposals` (`kind=session_command`), Textual V2 workflow screen, and Qt typed plan controls |
| Fixed read-only SSH inspection needed by reviewed clients | No separate legacy catalog IDs; these are bounded commands implemented on the same legacy SSH transport. | `session.ssh.identity` (`id`), `session.ssh.system_info` (`uname -a`), `session.ssh.hostname` (`hostname`) | CLI `plan propose-session-operation`, API `kind=session_operation`, Textual typed-capability workflow, and Qt typed capability controls |

All typed operations use the normal immutable-plan, exact approval, durable queue,
scheduler-owned attempt, scope recheck, process confinement, cancellation,
reconnect, output persistence, and evidence-sealing lifecycle. Credentials are
operator-managed OpenSSH configuration/agent state; key material and passwords
are not workflow inputs.

## Deliberate limits

- Interactive SSH shells, tunnels, port forwarding, arbitrary SSH options,
  password fields, and direct legacy runner calls are not admitted by the typed
  provider.
- `ssh_cmd` remains arbitrary-command execution because that is the legacy
  capability contract; it is critical-impact and requires exact approval.
- Fixed inspection operations are moderate-impact and do not accept a command
  input. Unknown capability IDs and unsupported operation names fail closed in
  the CLI, API, TUI and Qt inventory/proposal paths.
- A successful local SSH client exit is not represented as a remote command exit
  status; provider evidence records that limitation truthfully.

The focused regression is `tests/test_ssh_typed_client_parity.py`. It checks
that the CLI, API and TUI all create the same typed SSH task shape, that the API
rejects unsupported operations, and that Qt/TUI expose only the lifecycle and
capability boundaries described above.
