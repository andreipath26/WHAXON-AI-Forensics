# Batch 1 — authoritative baseline reconciliation

Status: **complete for the Batch 1 baseline scope**.

This record covers source inventory, roadmap-ledger reconciliation, dependency
disposition, package identity and current-status documentation. It does not
accept product capabilities or close G01–G10/D1–D6; those remain downstream
engineering and qualification work.

## Reconciled artifacts

- `docs/roadmap/implementation-ledger.json` is the canonical A001–A282 ledger.
- `docs/roadmap/implementation-ledger.csv` is generated from that JSON.
- `docs/BASELINE_INVENTORY_CURRENT.json` and `.md` are generated from the
  current source tree.
- `docs/BASELINE_DEPENDENCY_MAP_CURRENT.json` records all 282 workstream
  dependency dispositions.
- Current-status documents distinguish active operating status from historical
  qualification snapshots.

## Reconciliation rules

1. The source revision and review date are recorded in the ledger.
2. Package name, version and repository are read from `pyproject.toml`; the
   current identity is `whaxon` `1.0.0` at `WHAXON-AI-Forensics`.
3. Every roadmap row has explicit acceptance criteria and a dependency
   disposition. `phase:S1` through `phase:S17` are sequencing prerequisites;
   they are not fabricated direct A-item import claims.
4. Historical documents remain available for audit traceability, but dated
   historical release/hold statements are not current status.
5. Implementation presence never changes acceptance to `accepted` without
   explicit candidate, run, assertion, limitation and reviewer evidence.
6. Row-level verification dates are preserved; refreshing the ledger review
   date does not falsely claim that every row was individually re-audited.

## Verification commands

```sh
python -m scripts.reconcile_p0_baseline
python scripts/generate_p0_inventory.py
python -m scripts.roadmap_ledger
python -m pytest -q tests/test_roadmap_ledger.py tests/test_p0_baseline_inventory.py
python -m ruff check src tests scripts
python -m compileall -q src tests scripts
```

The focused Batch 1 checks are the acceptance evidence for this baseline
reconciliation. They do not represent full product or release qualification.
