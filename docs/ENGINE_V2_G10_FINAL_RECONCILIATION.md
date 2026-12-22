# G10 — Final documentation and release decision

Status: OPEN

G10 is the final reconciliation gate. It may close only after the same immutable candidate SHA has complete evidence for G07, G08, and G09, and after the remaining roadmap requirements have an explicit disposition.

## Candidate-bound inputs

The final record must identify:

- candidate commit SHA;
- package version and release tag;
- successful general CI run for that SHA;
- successful G07 installation/deployment qualification run for that SHA;
- successful G08 exact-candidate qualification run for that SHA;
- wheel and sdist SHA-256 digests;
- retained artifact and evidence URLs;
- named reviewer and decision timestamp.

A green run from another commit is not transferable.

## Reconciliation checklist

Before closing G10, reconcile the current repository against:

1. docs/ENGINE_V2_MASTER.md;
2. docs/ENGINE_V2_ROADMAP_REQUIREMENTS.csv;
3. WHAXON ROAD MAP - WHATS NEXT - FULL SCOPE.md;
4. the G01–G10 deployment ledger;
5. the G07 and G08 acceptance manifests;
6. release identity and publication records.

Every roadmap requirement must be marked exactly one of:

- implemented and evidenced on the candidate;
- intentionally deferred with an owner-approved reason and next action;
- not applicable with a documented scope decision;
- blocked with the concrete blocker and recovery action.

Unrecorded, historical, skipped, or draft work is not completion evidence.

## Release decision

The final decision must be one of:

- RELEASE_APPROVED: all required evidence is candidate-bound, limitations are accepted by the owner, and rollback/recovery evidence is retained;
- RELEASE_CONDITIONALLY_APPROVED: only explicitly listed non-blocking limitations remain, with an owner and deadline;
- RELEASE_BLOCKED: one or more required gates or evidence categories remain incomplete.

Until all required evidence fields are populated and reviewed, the decision remains RELEASE_BLOCKED.

## Current decision

RELEASE_BLOCKED

Reason: G07/G08/G09 candidate-bound evidence and the full roadmap reconciliation have not yet been populated for one immutable release candidate.
