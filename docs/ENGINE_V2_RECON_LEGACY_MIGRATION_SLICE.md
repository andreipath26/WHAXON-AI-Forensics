# Engine V2 passive recon migration slice

**Status:** direct-dispatch migration complete; provider and release
qualification remain separate requirements.

## Current boundary

The historical `ReconRunner.run()` implementation executed registered checks
immediately, resolved findings, and published legacy `JobStarted`/
`JobFindings` events. That implementation has been removed. The current
`ReconRunner` is a proposal/queue facade only:

- `propose_v2(core, ...)` creates and persists a reviewable, provider-bound
  `WorkflowPlan` without executing checks, granting approval, or publishing
  legacy job events.
- `queue_v2(core, plan_id, ...)` accepts only persisted passive-recon plans and
  delegates request creation to `Core.enqueue_workflow_run`.
- `run(...)` fails closed with `LegacyExecutionRetired`.

Core no longer registers the historical `recon_checks` table with
`ReconRunner`. Passive recon execution belongs to typed V2 providers and the
supervised workflow worker. Provider-specific checks may still reuse bounded
check helpers internally; that is provider implementation, not a legacy
dispatcher.

The historical Nmap-to-Nikto auto-chain is also permanently retired.
`Automator._queue_nikto()` fails closed with `LegacyExecutionRetired` and cannot
create a legacy pending job. V2 follow-ups are compiled from sealed workflow
evidence through `Core.propose_workflow_followups`.

## Acceptance evidence

The migration tests prove that:

- V2 proposal creates and persists a plan without invoking a legacy check.
- Out-of-scope targets fail closed before the proposal service is called.
- Only passive-recon plans can enter the durable request boundary.
- Queue creation delegates to the shared Core workflow service.
- The removed recon dispatcher and Nmap-to-Nikto queue both fail closed.

This closes the direct-dispatch migration. It does not claim complete recon
capability parity, real-target qualification, provider readiness, supervised
execution qualification, or deployment-level recovery. Those remain tracked
under the Engine V2 provider and release gates.
