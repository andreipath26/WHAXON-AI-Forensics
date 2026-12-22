# Engine V2 Batch 9 P8 — Capability onboarding

This slice adds `whaxon.core.capability_onboarding`, a source-backed, descriptive
registry for provider and tool capabilities. Each record keeps two claims
separate:

* `upstream_claim` records what the upstream project says it provides and at
  least one absolute HTTP(S) source reference.
* `implementation` records what WHAXON actually exposes, its provider/capability
  bindings, implementation status, and supporting evidence.

The record also makes verification, authorization requirements, license, version,
maintenance, supported platforms, and risk explicit. The metadata is immutable
and serializes to stable JSON. Source references may include a locator, retrieval
timestamp, and content digest so review can be repeated against the same source.

## Registry and drift

`CapabilityRegistry` sorts records by capability ID and computes a SHA-256 digest
over canonical JSON. `report_drift(candidate)` compares the baseline against a
candidate snapshot and deterministically reports `added`, `removed`, or `changed`
records. Changed records include sorted top-level field names. The report includes
both snapshot digests and can be serialized with `to_dict()`.

```python
registry = CapabilityRegistry([record])
report = registry.report_drift(candidate_records)
if report.has_drift:
    review(report.to_dict())
```

## Safety boundary

Onboarding does not install dependencies, probe tools, activate providers, or
grant authorization. `CapabilityRegistry.install()` and `.activate()` fail
closed if called. Authorization remains a documented requirement in the record
and must be evaluated by the existing execution policy at run time. A registered
capability is therefore inventory/evidence, not readiness or permission to act.

## Verification

The focused contract tests are in
`tests/test_batch9_p8_capability_onboarding.py`. They cover source-backed
round-tripping, deterministic digests and drift, added/removed records,
immutable IDs, validation, and the no-install/no-activation boundary.
