# Engine V2 Batch 9 / P8 — selective expansion closeout

This batch adds bounded, descriptive P8 contracts without creating a second
dispatcher, bypassing authorization, installing providers, or applying
remediation automatically.

## Delivered slices

- `remediation.py`: normalized finding-linked remediation requests, reviewable
  diffs, rollback metadata, validation outcomes, and explicit approval states.
  Unsupported and uncertain validation outcomes block approval.
- `capability_onboarding.py`: source-backed upstream claims separated from
  WHAXON implementation, verification, authorization, license, version,
  maintenance, platform, and risk metadata. Registry drift is deterministic;
  registration never installs or activates a provider.
- `metasploit_contract.py`: bounded read-only normalization for modules,
  options, payloads, jobs, sessions, routes, and pivots. Readiness is separate
  from authorization and metadata is depth/size bounded and redacted.

## Qualification

The dedicated `batch9-p8-selective-expansion` CI job runs the three focused
contract suites, Ruff, compilation, and whitespace checks, and is required by
`full-merge-gate` on full CI runs.

The local qualification suite must remain synthetic and offline. This batch
does not claim Metasploit connectivity, live target testing, provider
installation, patch application, or production verification.

## Explicit limits

This is the safe P8 contract foundation. It does not complete the entire P8
roadmap: broader provider admission, isolated validation/application adapters,
UI integration, enterprise connectors, and production qualification remain
separate work requiring their own evidence.
