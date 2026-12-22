# Machine-readable implementation inventory

Current implementation-batch notes are recorded in
[FOUNDATION_BATCH_01.md](FOUNDATION_BATCH_01.md) and
[FOUNDATION_BATCH_02.md](FOUNDATION_BATCH_02.md). Batch notes describe bounded
evidence and explicitly do not replace item-level acceptance or release gates.

`implementation-ledger.json` is the authoritative A001–A282 inventory. The
current reconciliation is dated 2026-12-22 and is bound to the source revision
recorded in its `baseline` object. Package identity is read from `pyproject.toml`
by `scripts/reconcile_p0_baseline.py`; the ledger must not retain an older
version claim after packaging changes.
`implementation-ledger.csv` is a deterministic projection for spreadsheet
users; do not edit the CSV independently.

After updating the JSON rows and summary counts, run from the repository root:

```sh
python -m scripts.roadmap_ledger --write
python -m scripts.roadmap_ledger
python -m pytest tests/test_roadmap_ledger.py
```

The check validates unique ordered IDs, counts, known statuses, repository-relative
current evidence, and explicit acceptance evidence. Historical crosswalk references
are retained separately and are not current source/test proof. The CSV is checked
byte-for-byte in the regression suite.

The 22 December reconciliation incorporates the later assessment and lesson
persistence/source evidence and corrects specific stale status descriptions.
It preserves the original inventory baseline and historical review dates where
not independently revisited. For the conflicting historical exports, the JSON
contains later source-backed inventory entries for the persisted lesson model,
organization/assessment membership, asset inventory and snapshots, migration
runner, template instantiation and outcome tracking (see
`core/lesson_records.py`, `core/assessment_store.py`,
`core/schema_migrations.py` and their corresponding tests under `src/whaxon`
and `tests`). Those are bounded or partial implementations, not release claims.

Specific reconciliation findings:
- A108: bounded HAR ingestion and migration redaction is implemented; wider
  evidence redaction remains partial.
- A121: structured SARIF import is implemented but API/UI and deduplication
  remain open.
- A229: targeted database indexes exist; measured workload performance remains
  partial and unqualified.
- A231: lifecycle delivery is not a user-facing notification outbox.
- A234: snapshot and restore implementation plus exact historical CI-runner
  smokes justify bounded presence (previous JSON classification was partial);
  production-like disaster recovery remains open.

The six validation regressions are collected by the existing full
`python -m pytest tests/` CI suite. No workflow acceptance requirement was
changed.

A passing adjacent CI job or source file is not
proof that a roadmap capability or release gate is accepted. Dependency
mapping is explicit at the ordered workstream level for every row. A phase
prerequisite is not an invented direct A-item dependency. Missing owners remain
governance work. Every row has an explicit baseline acceptance-criteria
contract; those criteria do not themselves accept the requirement.

The scope decision from 14 December retires wireless/SDR/hardware analysis,
digital forensics and mobile-app testing as native implementation requirements.
Static binary triage is narrowly scoped and generic authorized evidence import
remains supported; see [tool decisions](../TOOL_SELECTION_AND_SCOPE_DECISIONS.md).
Existing cross-cutting A-items remain in the inventory; do not use their raw count
as a percentage complete for product scope.
