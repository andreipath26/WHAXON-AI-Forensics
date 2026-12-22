# Engine V2 Batch 8 / P7 — bounded fan-out

This slice adds `whaxon.core.fanout.FanoutOrchestrator` for independent,
already-authorized target slices. It is an orchestration layer only: it does
not resolve DNS, open sockets, construct shell commands, invoke adapters, or
bypass the Engine V2 approval, scope, durable-request, or worker-lease gates.

## Contract

The caller supplies `FanoutTarget` objects and an injected worker callback. The
callback receives the target plus a `FanoutAttemptBudget` containing the
remaining per-target and global allowance. It must return
`FanoutExecutionResult` (or an equivalent mapping).

The orchestrator enforces:

- maximum target count and worker concurrency;
- a global start-rate limit;
- global unit and runtime budgets;
- per-target attempt, unit, and timeout budgets;
- isolated target failures, so one failed slice does not cancel siblings;
- cancellation before dispatch as `cancelled` and cancellation during an
  active callback as `uncertain`;
- no automatic retry of `uncertain` records during recovery;
- explicit recovery of failed/cancelled records while preserving successful,
  blocked, and `not_tested` records.

## Aggregation semantics

`FanoutAggregate.to_dict()` reports every target, including targets that were
not tested because they were out of scope or otherwise ineligible. `partial`
is true when coverage is incomplete or any target failed, was cancelled,
blocked, or became uncertain. `complete` only means that every target has a
terminal record; it does not claim that every target succeeded.

An `uncertain` result must be reconciled by the owning workflow/worker layer
before it is retried. The fan-out layer never assumes that cancellation stopped
an external effect.

## Qualification

`tests/test_batch8_p7_fanout.py` uses only synthetic callbacks and RFC 5737
documentation addresses. It verifies bounded concurrency, failure isolation,
per-target retry budgets, cancellation/recovery, non-tested aggregation, rate
limiting, global budgets, and fail-closed input validation. No external target
or network service is contacted.
