# Engine V2 Batch 3 — Slice A: AI execution boundary

## Scope

This slice covers `src/whaxon/ai`, the AI CLI, `/api/ai/run`, the V2 AI
proposal route, and the Core runner bridge. Session transport files are out of
scope.

## Findings

- `POST /api/ai/run` no longer dispatches AI actions. Its default legacy path
  remains an unconditional `410` response after bounded input and scope
  checks.
- `whaxon ai --legacy`, `--resume`, and `--auto` fail closed before Core or
  the executor is constructed.
- `whaxon.ai.Executor` and `core.ai_bridge.build_executor` still contain the
  historical direct `run_tool` callback for internal legacy tests and dormant
  compatibility functions; no public AI route reaches that callback.
- `POST /api/v2/ai/proposals` is the authoritative planner boundary. It
  creates an unapproved, provider-pinned plan and never submits a run.

## Implemented bridge

`POST /api/ai/run` now accepts an explicit `proposal_only: true` compatibility
flag. Such a request is delegated to the same V2 proposal compiler used by
`POST /api/v2/ai/proposals`. It may optionally persist the reviewable plan when
`save: true` is supplied, but it cannot approve, enqueue, or execute it.

Without the explicit flag, the legacy endpoint remains retired. This preserves
the existing fail-closed contract while giving older clients a bounded,
proposal-only migration path.

## Evidence

- `tests/test_server_ai.py::test_ai_run_proposal_only_bridge_never_submits_execution`
- `tests/test_ai_cli_legacy_retired.py`
- `tests/test_ai_bridge.py`
- `tests/test_server_workflow_v2.py`
