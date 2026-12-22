# Engine V2 Batch 8 P7 — bounded canonical target sets

This slice implements the canonical multi-target-set contract required by
P7-01. It is intentionally limited to explicit operator or manifest inputs;
it is not a discovery or expansion service.

## Contract

`whaxon.core.target_set.build_target_set()` accepts domain names, IP literals,
HTTP(S) URLs, CIDRs, and mixtures of those forms. Each input must carry an
explicit `source` and `authorization`, either on the entry itself or through
the call-level defaults. Inputs are canonicalized using the existing
`target_identity` rules, then deterministically deduplicated by `(kind,
identity)` while preserving all raw spellings and provenance records.

CIDRs remain one canonical `cidr` asset. The contract never enumerates a CIDR,
performs DNS, consults a scanner, or expands a wildcard/domain into discovered
assets. Any newly discovered asset must be submitted as a new explicitly
authorized input.

Exclusions are explicit, canonical, retained audit records. They remove only
the exact matching `(kind, identity)` from the asset list; they do not silently
remove related domains, URLs, addresses, or networks.

`max_assets` is a mandatory boundedness control with a default of 256. The
immutable result serializes deterministically and records
`discovery_expanded: false` as an invariant.

## Scope and workflow boundary

The target set is an authorization/input contract. Existing `ScopeManager`
remains responsible for engagement policy checks and pinned execution
resolution. Existing workflow services remain responsible for scheduling,
per-target budgets, cancellation, recovery, and partial outcomes. This slice
does not dispatch network work or alter scope policy.

## Acceptance evidence

`tests/test_batch8_p7_target_set.py` covers mixed canonicalization, URL and IP
deduplication, CIDR non-expansion, exact exclusions, provenance retention,
deterministic serialization, bounded cardinality, and fail-closed malformed
inputs.
