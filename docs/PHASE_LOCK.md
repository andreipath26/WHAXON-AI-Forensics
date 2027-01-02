# WHAXON strict serial phase lock

This document is the operating rule for all future implementation work. The
machine-readable authority is [`PHASE_CONTROL.json`](PHASE_CONTROL.json), and
the validator is [`scripts/phase_guard.py`](../scripts/phase_guard.py).

## Non-negotiable rule

Exactly one delivery phase may be `ACTIVE`. Work in every other phase is
blocked. A phase is not complete when code exists, a feature demo works, or a
subtask has passed. It is complete only when every requirement assigned to the
phase is accepted, the integrated candidate passes its full test and security
checks, the candidate installs/upgrades/rolls back/restarts successfully, the
required independent and manual reviews are recorded, and the phase evidence
record names the exact commit and retained results.

Runtime AI phases such as `recon` and `enumeration` are execution-state values;
they do not authorize a delivery-phase transition.

## How the lock works

1. The repository has one `active_phase`; the current value is `P1`; P0 is closed with exact-candidate evidence.
2. A change must declare exactly one delivery phase in its branch/PR name, for
   example `phase/P1-authorization` and `[P1] ...`.
3. `python scripts/phase_guard.py check --phase P1` rejects changes for a
   different phase, unknown paths, multiple phase declarations, or future
   phases.
4. Phase-specific work must be listed in a manifest under
   `docs/phase-work/<phase>/`. Each manifest names the roadmap requirement IDs,
   owned paths, tests, and expected evidence. A manifest for a future phase is
   invalid while that phase is blocked.
5. Closing a phase requires a JSON evidence record under
   `docs/phase-evidence/` with an exact commit SHA, all required checks, a
   deployment-readiness result, limitations, and reviewer signoff.
6. Only `python scripts/phase_guard.py advance --from P1 --to P2 ...` may
   advance the control file. It refuses to advance unless the evidence record
   passes validation and the previous phase is marked deployable.
7. The GitHub phase-guard workflow runs this validation on pull requests and
   pushes. A failed phase guard is a merge blocker.

## Current phase

`P0 — Baseline reconciliation and phase-control installation` is closed. `P1 — Authorization, scope, execution correctness and evidence boundaries` is now active. No P2–P8 implementation work may be started until P1 has its complete evidence record, passes its checks, and is advanced by the guarded transition command.

## What “100% complete” means

“100%” is an evidence state, not a progress estimate. A phase remains active if
any assigned row is partial, open, unknown, skipped, stale, manually unreviewed,
or only tested in isolation. No phase may be closed by changing a status field
alone. External qualification and operator signoff are completion requirements,
not optional follow-up work.
