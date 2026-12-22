# Engine V2 Batch 10 / P8 — bounded remediation validation

This slice adds `whaxon.core.remediation_validation`, a review-only validator
for comparing a `RemediationProposal` with one operator-supplied immutable
snapshot. It is an offline comparison boundary, not a patch engine.

## Contract

`ImmutableRemediationSnapshot` copies JSON-like `values` and `context` into
immutable mappings/tuples and computes a deterministic SHA-256 content digest.
The optional caller-provided digest must match. A mapping may be supplied to
`validate_remediation_against_snapshot()` and is copied before inspection.

The validator checks proposal subject identity, explicitly requested context
(`required_context` and the supported target/asset/environment/resource
constraint keys), and each bounded JSON-pointer diff. `replace` and `remove`
require an existing path and an exact `before` value; `add` requires the path
to be absent. It does not apply the `after` value.

Results are explicit and fail closed:

- `valid`: all supplied context and `before` values match exactly.
- `invalid`: subject/context or an existing `before` value contradicts the
  snapshot.
- `unsupported`: the kind is not admitted, the diff budget is exceeded, or a
  path cannot be interpreted by this bounded validator.
- `uncertain`: snapshot/context is missing or ambiguous, or a required path is
  absent; the validator cannot safely claim a match.

The implementation imports no filesystem, subprocess, socket, HTTP, or network
facilities. It never writes files, runs shell commands, contacts a target,
mutates a proposal, or changes the supplied snapshot. Approval and application
remain separate concerns governed by the existing remediation lifecycle.

Qualification is synthetic-only in
`tests/test_batch10_p8_remediation_validation.py`.
