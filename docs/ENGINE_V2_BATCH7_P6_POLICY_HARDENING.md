# Engine V2 Batch 7 P6 — Programme policy hardening

This slice makes programme policy activation fail closed while preserving the
existing policy JSON shape and human-in-the-loop boundary.

## Contract

- Every parsed or ingested policy carries a `policy_version`, pending review
  state, and an incomplete audit record.
- `review_policy()` approves the exact current policy fingerprint, records the
  reviewer, review time, source digest, and required audit coverage, and only
  then activates the policy.
- Any semantic policy change increments `policy_version` and invalidates the
  previous approval. A review older than 30 days is stale by default.
- `resolve_for_host()` refuses policies that are inactive, pending review,
  changed since approval, stale, missing source provenance, or missing any
  required audit coverage.
- `suspend_policy_if_stale()` persists an explicit
  `suspended_requires_review` marker without enabling execution.

The fingerprint excludes only non-semantic review timestamps, policy version,
activation state, and suspension metadata. Scope, restrictions, reward rules,
source digest, and audit coverage remain covered by the approval fingerprint.

## Verification

`tests/test_batch7_p6_policy_hardening.py` covers approved activation, version
increments, changed-policy suspension, stale review suspension, source digest
binding, and fail-closed audit coverage.
