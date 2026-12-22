# Engine V2 Batch 9 / P8 — bounded remediation lifecycle

This slice adds a small, review-only lifecycle to `whaxon.core.remediation`.
The existing dependency diagnostic planner remains unchanged and continues to
serve its existing installer and CLI consumers.

## Contract

`normalize_remediation_request()` accepts a request mapping or a
`RemediationRequest` and requires stable request/subject identity, an explicit
remediation kind, requester, and provenance. Provenance contains a source
identity, optional digest, observation time, and evidence references. Values in
this contract are identifiers; secret values and executable command strings are
not accepted as a lifecycle field.

`build_remediation_proposal()` creates a deterministic proposal ID from the
normalized request, bounded `RemediationDiff` objects, and `RollbackMetadata`.
The proposal serializes as `review_only: true` and
`execution_authorized: false`. A diff describes only `add`, `remove`, or
`replace` at a path; it is not an instruction to apply the change.

`validate_remediation_proposal()` performs structural checks and can receive an
injected policy validator. It returns one of `valid`, `invalid`, `unsupported`,
or `uncertain`. Missing rollback snapshot/restore metadata is `unsupported`.
Validator exceptions and non-definitive responses are `uncertain`.

`decide_remediation()` records a separate explicit approval decision. Approval
is possible only for a `valid` result. Unsupported, uncertain, and invalid
results become `blocked`, and are never converted into approval. The module has
no apply, execute, shell, network, or automatic rollback operation. Rollback
metadata is a recovery reference for the owning, separately authorized system.

## Boundaries and limitations

- Proposal creation and validation are read-only.
- Approval is a record, not an execution grant to an arbitrary adapter.
- Unsupported and uncertain outcomes are fail-closed and require reconciliation
  or a new reviewed proposal.
- The lifecycle does not claim that a real target changed or that rollback was
  performed; those effects require a future, independently authorized service.

Qualification is synthetic-only in
`tests/test_batch9_p8_remediation.py`; it uses no network, shell, filesystem
mutation, or real finding data.
