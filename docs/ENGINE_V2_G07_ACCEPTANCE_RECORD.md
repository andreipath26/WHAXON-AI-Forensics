# Engine V2 G07 installation/deployment acceptance record

Status: **OPEN — qualification evidence is being assembled.**

This record is deliberately fail-closed. It does not claim that WHAXON is production-deployment-ready. G07 closes only when the exact release candidate has reproducible package, upgrade, platform/service, offline-failure, secret-safety and backup/restore evidence.

The machine-readable source of truth is `ENGINE_V2_G07_ACCEPTANCE_MANIFEST.json`. Every required category must be exercised against the same candidate commit and its exact CI run.

## Required evidence

| Category | Required result |
|---|---|
| Clean install | Wheel, sdist, core, extras, catalog and payload resources |
| Upgrade | Supported upgrade, same-version reinstall, state preservation, rollback/no partial state |
| Platform/service | Supported platform detection, systemd, Docker, headless startup and restart |
| Offline/partial failure | Offline behavior, dependency failure audit, no partial publish, actionable doctor output |
| Secrets | File permissions, log/report redaction, TLS or explicit loopback boundary |
| Backup/restore | Full-state backup, external manifest anchor, mutation rejection, interruption cleanup, isolated restore and queue reconciliation |

## Closure rule

Do not change `status` to `ACCEPTED` until `candidate.commit_sha`, `candidate.version`, `candidate.ci_run`, and `candidate.artifact_sha256` are populated and each required evidence category has an exact test/lab result retained for that candidate.

Current limitations and non-claims are recorded in the manifest; this document is an evidence contract, not a deployment approval.
