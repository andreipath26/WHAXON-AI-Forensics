# Engine V2 Batch 10 / P8 — remediation audit evidence

This slice adds `whaxon.core.remediation_audit`, a frozen, review-only audit
record for the remediation chain. It links a stable finding and provenance to
the proposal ID, validation result, approval decision, externally supplied
application outcome, and rollback/recovery state.

## Contract

`FindingProvenance` requires finding, source, and source identity. A proposal
must be supplied as an existing `RemediationProposal` or as a non-empty
proposal ID; when a proposal object is supplied, its subject must match the
finding. Missing or mismatched identity raises immediately. `create_remediation_audit`
creates the `proposed` record and never applies a change.

The immutable record distinguishes these states:

`proposed` → `validated` → `approved` → `applied` → `verified`

`failed` and `uncertain` preserve negative or indeterminate outcomes, while
`rolled_back` is reached only from an explicit `RecoveryState` reporting
`rolled_back`. Approval requires recorded `valid` validation; an application
outcome requires approved status. Terminal states cannot be advanced.

All `record_*` helpers return a new frozen record. They only record supplied
evidence. The module contains no application, shell, filesystem, or network
operation and serializes `read_only: true` and `network_accessed: false`.

Qualification is synthetic-only in
`tests/test_batch10_p8_REMEDIATION_AUDIT.py`; it uses no network, application,
or real finding data.
