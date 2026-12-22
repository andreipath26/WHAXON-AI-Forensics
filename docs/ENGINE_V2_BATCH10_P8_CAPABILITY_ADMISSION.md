# Engine V2 Batch 10 P8 — provider capability admission

This slice adds `whaxon.core.capability_admission`, a pure compatibility gate
between the existing `CapabilityManifest` and the source-backed onboarding
`CapabilityRecord`.

`evaluate_capability_admission(manifest, onboarding, policy)` returns an
immutable `CapabilityAdmission` with `admitted` and deterministic reason codes.
The checks require explicit operator review, a known/compatible license,
platform and provider-version agreement, acceptable onboarding risk, minimum
manifest readiness, reviewed metadata, and a verified implementation binding.
All failed checks are reported in a fixed order; unknown license, version,
platform, and risk data fail closed.

The evaluator is deliberately not a registry or execution API. It does not
install packages, activate providers, register or mutate manifests, or grant
execution authorization. An admitted result only means that the supplied
metadata satisfies this review policy; normal task scope and runtime
authorization remain required.

Focused synthetic coverage is in
`tests/test_batch10_p8_capability_admission.py` and covers review gating,
license/platform/version/risk/readiness incompatibility, deterministic
reasons, binding checks, and the no-mutation boundary.
