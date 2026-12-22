# Engine V2 Batch 2 closeout

## Scope

Batch 2 closes the legacy execution authorities that can be retired or
bridged without changing the provider/session contract:

1. historical-job requeue through the API and CLI;
2. event-driven Nmap-to-Nikto Automator execution;
3. the low-level legacy JobStore worker drain;
4. the direct Impacket subprocess adapter hook;
5. passive recon proposal and durable-request entry points.

AI autonomous execution, Metasploit session commands, and other session
transports are deliberately outside this batch because they require separate
typed capability, credential, and lifecycle contracts. They remain explicit
open work for the next batch; they are not silently classified as migrated.

## Implemented boundaries

| Authority | Batch 2 result | Evidence |
|---|---|---|
| History requeue API/CLI | Creates a provider-pinned, unapproved V2 plan; no direct runner call | `tests/test_batch2_requeue_v2.py` |
| Automator | Legacy event-driven execution is inert; V2-origin evidence may produce only a saved reviewable follow-up plan | `tests/test_automation.py` |
| Legacy worker | `drain_async` claims no legacy rows and invokes no runner | `tests/test_legacy_worker_execution_gate.py` |
| Impacket | `run_module` is default-deny; parsing remains available | `tests/test_legacy_adapter_execution_gates.py` |
| Passive recon | `propose_v2` persists a V2 plan and `queue_v2` accepts only passive-recon plans | `tests/test_recon.py` |

The static callsite inventory was updated so retired direct sinks are no
longer counted as supported execution authorities. The dedicated CI job
`batch2-requeue-migration` now runs the complete Batch 2 focused suite.

## Acceptance boundary

Batch 2 is complete when the dedicated CI job passes on the exact candidate
commit. Local compilation and Core-level smoke checks are also required, but
they do not replace hosted pytest qualification. No AI/session migration or
release qualification claim is made by this closeout.
