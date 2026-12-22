# Engine V2 Batch 5 — UI-03 Run & Orchestration

## Scope

Batch 5 closes the canonical Run & Orchestration page's client lifecycle
boundary: creating a reviewable plan, inspecting its exact tasks and provider
binding, granting/revoking exact approval, submitting a durable run request,
observing status, requesting cancellation, inspecting evidence/report state,
and reconciling uncertain attempts.

The page must use shared V2 services and must never create a legacy job or call
the retired `/api/run` or `/api/ai/run` execution authorities. Disabled design
reference controls remain explicitly inert.

## Acceptance

The required `batch5-ui03-run` CI job runs the static contract guard and the
browser regression suite `tests/test_web_ui_v2_run.py` on the exact candidate.
It is included in `full-merge-gate`. Empty, blocked, malformed-provider,
single-flight, approval, cancellation, recovery and no-legacy-dispatch cases
must remain covered.

## Boundary

This batch covers UI-03 only. The other UI pages and the D1–D6 visual,
accessibility, manual review and deployment gates remain separate work.
