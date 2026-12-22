# Engine V2 Batch 5 closeout

## Scope completed

Batch 5 closes the UI-03 Run & Orchestration lifecycle boundary:

- durable mission/plan/provider loading with explicit empty, loading, error
  and retry states;
- immutable plan review with exact approval state and truthful blocked state;
- durable run submission with duplicate-request reporting and no duplicate
  scheduler wakeup;
- persisted request identity/status, cancellation messaging, evidence/report
  inspection and uncertain-attempt recovery controls;
- explicit fencing of legacy direct-run, arbitrary shell and legacy AI
  controls;
- truthful HTTP lifecycle errors for unknown plans and attempts.

## Acceptance evidence

The required `batch5-ui03-run` job runs the exact UI-03 inventory, API and
browser suites and is included in `full-merge-gate`. Local non-browser
qualification passed 87 tests, with Ruff, compilation, CI YAML parsing and
`git diff --check` passing. Browser tests are configured for CI's Chromium
installation; this execution environment could not download Chromium because
the Playwright CDN returned HTTP 403.

## Boundary

This closes UI-03 implementation and automated qualification wiring. It does
not close manual visual review, accessibility review, deployment-host checks,
or the other UI pages and D1–D6 release gates.
