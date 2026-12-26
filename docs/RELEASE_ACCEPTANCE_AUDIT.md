# Release and acceptance audit

The active classification for Engine V2 E1–E9 and UI D1–D6 is maintained in
[`RELEASE_ACCEPTANCE_STATUS.json`](RELEASE_ACCEPTANCE_STATUS.json). Dated phase
records and old CI snapshots remain in the repository for traceability, but
they are not current acceptance decisions.

Run the local, non-invasive evidence collector with:

```sh
python scripts/release_acceptance_audit.py \
  --output artifacts/release-acceptance/release-acceptance.json
```

The collector checks the active manifest shape, canonical UI route/template
parity, preserved reference assets, release/deployment descriptor inventory,
and syntax of release scripts. It does not contact GitHub, PyPI, browsers,
systemd, Docker, providers, targets, or external evidence stores.

The report always keeps the release decision at `HOLD` unless a separate exact
candidate process supplies the required evidence. Missing or unexecuted
external/manual work is recorded as `blocked`, never `passed`:

- authorized live-target/provider qualification;
- independent evidence custody and audit-anchor review;
- visual, accessibility and security review;
- exact-candidate CI and release artifact identity;
- supported-host deployment, upgrade, rollback and backup/restore.

This boundary is intentional: source presence, a local route check, or a
historical green CI run cannot certify release acceptance.
