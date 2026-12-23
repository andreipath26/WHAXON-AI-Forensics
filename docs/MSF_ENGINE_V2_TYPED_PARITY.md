# Metasploit Engine V2 typed parity

This document records the admitted Metasploit client surface. Each capability
is a `WorkflowTask` with an immutable provider binding, current scope check,
approval grant, durable execution job, redacted evidence, and sealed provider
result. The generic proposal API is:

```text
POST /api/v2/workflow-proposals
{
  "kind": "capability",
  "mission_id": "…",
  "id": "…",
  "target": "…",
  "capability_id": "…",
  "inputs": {}
}
```

The CLI equivalent is `whaxon plan propose-capability` with the same capability
ID and JSON inputs. Proposals never approve, queue, or execute work.

| Surface | Typed capabilities |
|---|---|
| Framework | `session.msf.version`, `session.msf.modules` |
| Modules | `session.msf.module.list`, `session.msf.module.info`, `session.msf.module.options`, `session.msf.module.execute` |
| Payloads and handlers | `session.msf.payloads`, `session.msf.handler.start` |
| Sessions | `session.msf.sessions`, `session.msf.session.info`, plus fixed typed session operations `sysinfo`, `getuid`, and `hashdump` |
| Jobs | `session.msf.jobs`, `session.msf.job.info`, `session.msf.job.stop` |
| Network routes and pivots | `session.msf.portfwd.list`, `session.msf.portfwd.add`, `session.msf.portfwd.remove`, `session.msf.routes.list`, `session.msf.pivot.detect`, `session.msf.pivots.detect` |

Module execution and handler creation accept structured RPC options only. The
console command path is not admitted. Target-bearing `RHOST`, `RHOSTS`, and
`CHOST` values must equal the approved task target. Session operations require
a live, loopback RPC session whose peer matches the approved target and whose
durable identity is unchanged. Job stop and forwarding changes are explicitly
high-impact operations and remain approval-gated.

The catalog row `msf_engine_v2` enumerates the same capability set. Unsupported
RPC methods are not dynamically dispatchable: no raw method name or arbitrary
console command can be supplied through a plan.
