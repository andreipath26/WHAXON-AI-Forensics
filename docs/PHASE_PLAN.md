# WHAXON ordered completion plan

This is the reconciled execution plan for the current repository. It replaces
the previous practice of treating every open gate or feature as an independent
workstream. The phase controller enforces the order.

## Reconciled baseline

- The repository baseline contains 282 roadmap rows, 281 marked
  `present_bounded` and 1 marked `needs_proof`.
- Acceptance is still open for all 282 rows: 53 are `in_progress` and 229 are
  `open`.
- The repository has eight broad product phases (P0–P8), ten G release gates,
  nine E engineering gates and six D UI/deployment gates. Those labels overlap;
  they are not 25 independent development projects.
- Existing documentation allowed parallel work across phases. That policy is
  superseded by `PHASE_LOCK.md` and `PHASE_CONTROL.json`.
- The refreshed source inventory records eight marker locations that require
  explicit disposition during the ordered work: strict-only scope expansion,
  unsupported v1 reward-model types, an abstract `JSONRecord.to_dict()` method,
  and the repository's TODO/FIXME scanner. These are findings to reconcile, not
  automatic proof that the corresponding subsystem is broken.
- The release auditor currently reports 12 local checks passing, 6 external or
  manual checks blocked, and a HOLD decision. The only local failure in this
  dirty candidate is the expected clean-worktree check; external live-target,
  artifact, CI, manual UI/security, deployment-host and independent witness
  checks remain unexecuted.

## Current transition state

P0 is closed on the exact merged candidate `aa7b129df632552efba89e46f54ee9b75eea8db9`. Its ledger, phase guard, CI, E1, production qualification, G01 and systemd evidence passed. P1 is now the sole active delivery phase; no P2–P8 work may begin.

## Ordered phases

| Phase | Scope | Main exit condition |
|---|---|---|
| P0 | Reconcile source, roadmap, evidence and dependencies; install the lock | Baseline and lock are merged and independently verified |
| P1 | Authorization, scope, execution correctness, verification and evidence boundaries | All P1 rows/gates pass on one deployable candidate |
| P2 | Durable lifecycle, persistence, recovery and client parity | All P2 rows/gates pass on one deployable candidate |
| P3 | Installation, deployment, services, backup/restore and rollback | Supported deployment qualification is complete |
| P4 | Every approved UI route/control and browser/accessibility behavior | UI acceptance and rollback qualification are complete |
| P5 | Solo end-to-end integration and v1.0 release qualification | Exact candidate passes full CI, lab, review and release decision |
| P6 | Supervised autonomy, knowledge and bug bounty | Human approval, scope and evidence boundaries pass end to end |
| P7 | Multi-target orchestration and measurement | Per-target policy, isolation, budgets and benchmarks pass |
| P8 | Remaining selective expansion | Each expansion slice is individually deployable and accepted |

## Phase discipline

Within the active phase, work may be split into bounded tasks, but every task
must belong to the same phase and be integrated before the phase can close. No
agent may start a later phase “in parallel”, create a future-phase branch, or
mark a phase complete based on source presence. The active phase is changed only
after the previous phase's evidence passes the guard.

## Required closeout packet for every phase

1. Requirement matrix: every assigned roadmap ID is `accepted` with current
   source/test paths and explicit limitations.
2. Integrated test report: unit, integration, static, security, browser or E2E,
   packaging and compatibility checks relevant to the phase.
3. Deployment report: clean install, upgrade, restart, rollback and recovery
   results for the supported phase candidate.
4. Review record: independent security/reliability/UI review where applicable,
   plus operator signoff for external or production-like actions.
5. Evidence manifest: exact commit SHA, command lines, CI/lab links, retained
   artifacts, failures, skips and limitations.
6. Transition: the guarded `phase_guard.py advance` command updates exactly one
   phase from `ACTIVE` to `CLOSED` and exactly one next phase to `ACTIVE`.
