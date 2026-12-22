# Engine V2 passive recon migration slice

**Status:** bounded implementation slice; provider and release qualification
remain separate requirements.

## Audit result

`src/whaxon/core/recon.py:ReconRunner.run()` is a legacy compatibility path.
It checks scope, executes registered checks immediately, resolves findings, and
publishes synthetic `JobStarted`/`JobFindings` events. It does not create a
mission or immutable V2 plan, bind a provider manifest, require a plan-local
approval, create a durable workflow request, or expose V2 attempt/recovery
state.

The path remains available for existing compatibility callers in this slice;
it is not represented as a migrated lifecycle.

## Implemented boundary

`ReconRunner.propose_v2(core, ...)` now delegates to the existing
`workflow_proposals.propose_passive_recon_plan` service, persists the returned
immutable `WorkflowPlan` through `Core.save_workflow_plan`, and returns the
normal review and approval URLs. It performs no check execution, event-bus
publication, approval, or dispatch.

`ReconRunner.queue_v2(core, plan_id, ...)` accepts only persisted plans marked
`proposal_type=passive_recon` and delegates request creation to
`Core.enqueue_workflow_run`. Provider authorization, approval enforcement,
worker claims, attempt state, cancellation, reconciliation, and evidence stay
owned by the existing shared workflow services.

This is intentionally a bounded seam. It does not migrate recon check
implementations, alter provider contracts, change CLI/API surfaces, or redesign
the legacy event pipeline.

## Acceptance boundary

The focused recon tests prove that:

- V2 proposal creates and persists a plan without invoking a legacy check.
- Out-of-scope targets fail closed before the proposal service is called.
- Only passive-recon plans can enter the durable request boundary.
- Queue creation delegates to the shared Core workflow service.

Approval, supervised execution, provider-specific network qualification, and
deployment-level recovery remain outside this bounded slice.
