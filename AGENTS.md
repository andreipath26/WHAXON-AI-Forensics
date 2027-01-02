# WHAXON repository instructions

Before changing V2 UI routes, templates, designs, browser tests, or UI-facing API contracts, read and apply [the UI crosswalk](docs/V2_UI_MANDATORY_CROSSWALK.md). Preserve supplied design inputs and the product's supported desktop scope.

## Agent execution standard

Agents must execute the complete requested batch at the agreed scope before reporting progress. Prefer parallel agents for independent work, then integrate their results and resolve conflicts in one coherent pass. Do not stop after a plan, a partial implementation, a fixture-only change, or a status update when implementation was requested.

Work in large, outcome-oriented batches. Keep going through implementation, integration, tests, qualification, and merge readiness in the same run. Report only after verifying the resulting tree and current checks. If a genuine external blocker remains, state it precisely and continue all non-blocked work; never describe partial work as complete.

## Strict serial delivery phase lock

Before doing any implementation work, run `python scripts/phase_guard.py status`
and `python scripts/phase_guard.py check --phase <active-phase>`. The active
delivery phase is authoritative in `docs/PHASE_CONTROL.json`. Do not create,
modify or review work for another delivery phase while the current phase is
open. Runtime AI phases are not delivery phases. Every phase-specific task must
have a manifest under `docs/phase-work/<active-phase>/`, and every changed path
must be owned by that active phase. A phase cannot be closed by code presence,
passing isolated tests, or a status edit; it requires the complete closeout
packet and deployment-readiness evidence described in `docs/PHASE_LOCK.md`.
Only `python scripts/phase_guard.py advance` may activate the next phase.

## Delivery order

Complete the agreed V2 engine, V2 UI, and remaining v1.0 implementation scope before starting final external validation. Run unit, integration, static, and browser tests continuously during implementation; these are internal development checks and must not be postponed.

After implementation and internal checks, complete the required release qualification: controlled real-target testing with explicit authorization, independent review, manual accessibility review, and production-like install, upgrade, rollback, and recovery exercises. These are required completion steps, not scope deferrals. Do not begin a new production rollout or publish a release candidate as qualified until it passes the required qualification. This requirement does not override an owner-confirmed active deployment.

Do not represent historical repository text as an operator decision without a verifiable approval record. Track evidence, limitations, and current status in the canonical roadmap and subject masters.

## CI tiers (development, merge, release)

- Keep incremental work in draft PRs. Documentation/UI-only drafts use the primary Python suite and focused security regressions; protected README/dashboard checks still run. Core, authorization, deployment, packaging, workflow, unknown or incomplete change sets run the entire matrix even in drafts. A skipped job is not acceptance evidence.
- Mark the final candidate ready for review to trigger the complete existing CI matrix. Require the **Full merge verification** check and protected-file workflows, all on the current candidate; do not merge a draft or a failed/cancelled/partial run. Pushes to main always run the complete matrix. Manual CI dispatch is full but does not qualify publication.
- Preserve the release workflow and exact-main-push-SHA CI preflight. Final external qualification and operator approval remain separate requirements; green CI does not close qualification gates or override the current owner-confirmed operating status.
- Repository administrator must configure main ruleset/required checks and require current base before merge. Until configured, enforce the same checks explicitly before merging. Do not use branch protection bypasses.
- Reuse compatible artifacts/caches only after measured correctness and retention checks; do not remove a test to shorten CI. Keep commits consolidated and avoid triggering repeated runs for trivial edits.
