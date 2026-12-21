# Foundation batch 02 — evidence lifecycle hardening

This is an implementation-batch record for the evidence lifecycle work after
Foundation batch 01. It is an evidence map, not a release or qualification
claim. In particular, it does not close G01–G10, D1–D6, or any external,
production, browser, or disaster-recovery gate.

## Scope

The batch is limited to the durable evidence path shared by the CLI and web
interfaces:

- one validated attachment-storage policy;
- upload/import cleanup when metadata persistence fails;
- traversal and symlink escape rejection on read and delete;
- typed web request/response validation for evidence operations; and
- snapshot/backup handling that preserves evidence files and refuses unsafe
  restore inputs.

## Regression evidence

The following tests are the current bounded regression evidence for this batch:

- `tests/test_evidence_cmd.py` covers distinct attachment names, unsafe job
  identifiers, symlinked destination directories, copy failures, source
  mutation, metadata-write cleanup, and non-regular inputs.
- `tests/test_evidence_http_lifecycle.py` covers upload/download/delete,
  cleanup after a failed metadata write, and rejection of a persisted symlink
  escape.
- `tests/test_web_evidence_contracts.py` covers the typed web evidence request
  and response contract.
- `tests/test_engine_v2_e5_state_snapshot.py` covers evidence attachment
  preservation and unsafe snapshot/restore inputs.
- `tests/test_engine_v2_e5_backup_restore.py` remains the backup/restore
  recovery regression suite.

These are source-level and isolated test-suite checks. They do not prove a
running production deployment, a browser-enabled acceptance run, an external
security assessment, or recovery on independent infrastructure.

## Status and open acceptance work

The batch is **in progress**. The regressions above provide bounded evidence
for the listed behaviors, but no item in this document is marked accepted.
Before a future acceptance decision, run the exact CI matrix and review the
implementation and test diffs together. Confirm in particular that both CLI
and HTTP callers use the same storage policy, that a failed store write cannot
leave an attachment, and that backup/restore is tested with the same data
layout used in deployment. Browser coverage, operational permissions,
independent restore, and external qualification remain open unless separately
recorded with current evidence.

