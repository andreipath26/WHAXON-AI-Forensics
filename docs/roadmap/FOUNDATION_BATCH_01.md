# Foundation batch 01 — correctness and evidence preservation

Base: `c76aea01b3ef58d84e63c1d4a43bf664483cd0d3` (2026-12-20). This is a bounded implementation batch; it does not close G01–G10, D1–D6, or any external qualification gate.

## Implementation

- Workflow reports distinguish known coverage, omissions, unknown records and completed execution; verification outcomes are bound to immutable task inputs and sealed evidence.
- Offline snapshots use standalone SQLite copies, escaped paths and strict manifest validation; a supplied manifest cannot legitimize SQLite journal sidecars.
- CLI evidence imports preserve separate attachments and reject unsafe filesystem paths and nonregular inputs. Provenance JSON rejects ambiguous duplicate keys and invalid values.
- Capture imports minimize sensitive data, enforce program scope for each record, revalidate saved records, and avoid promoting ambiguous observations to findings. CLI report generation refuses invalid captures and mismatched programs. Historical raw captures are not automatically deleted or migrated.
- Provider inventory distinguishes registered adapters, missing adapters and unwired evidence contracts. New operational capability is not claimed or added. Wapiti documentation and catalog descriptions now disclose the existing limitations.
- Desktop lifecycle tracks only its own foreground process, refuses unrelated listeners and uses writable data paths. Existing authentication and launch restrictions remain in place.
- One canonical JSON roadmap inventory generates the CSV projection, with automated consistency tests. Historical evidence and unknown acceptance remain explicitly recorded. Package links now refer to this repository.

## Local verification

- Python 3.12 consolidated regression selection: 241 passed, 9 subtests passed (22 test modules, including report, snapshot, provenance, capture, desktop, ledger, assessment and inventory tests).
- Ruff `check src tests scripts`: passed.
- Mypy `src`: passed (206 source files).
- Wheel build and Twine metadata check: passed.
- Actual owned desktop foreground service local HTTP read/start/stop: passed; native Qt, Windows, hardened launch scope and production lifecycle remain unqualified.
- Browser workflow test: not executed successfully. The system Chromium launcher lacks its browser binary; Playwright's own Chromium is not installed. No browser assertion or external qualification is claimed.
- No live external security assessments were performed. Independent trust anchoring, complete migration of old capture data, provider integration gaps and final qualification remain open.

Review and run the complete exact-candidate CI matrix before merging. Existing full-scope gates remain open.
