# Batch 6 — G07 backup/restore controlled-lab qualification

This batch closes the highest-value missing automated slice identified in the
G01–G10 evidence audit: deployment-shaped backup/restore qualification. It is
bounded to local synthetic state and does not contact a target, provider,
package index, or network service.

## Automated acceptance

`tests/test_batch6_g07_backup_restore_controlled_lab.py` exercises
`scripts/qualify_g07_backup_restore_lab.py`, which creates a temporary Engine
V2 SQLite state containing two synthetic durable requests and one synthetic
evidence file. The report checks:

- an independently retained snapshot-manifest digest;
- a standalone SQLite snapshot with no WAL/SHM sidecars;
- interruption cleanup with no partially published restore;
- stale-worker reconciliation after restore, while a separate queued request
  remains claimable;
- preservation of the request identity, plan digest, and evidence bytes; and
- operator-private permissions on restored files and directories.

The fixture target is documentation-only `192.0.2.10`; no socket or provider
call is made. The script emits a machine-readable report with schema
`whaxon.g07.backup-restore-controlled-lab.v1` and exits non-zero on any failed
check:

```sh
PYTHONPATH=src python scripts/qualify_g07_backup_restore_lab.py \
  --report artifacts/g07-backup-restore/report.json
```

This is bounded internal evidence. It does not close G07 by itself: exact
candidate identity, supported deployment-host recovery, external manifest
retention, and operator sign-off remain required by
`docs/ENGINE_V2_G07_ACCEPTANCE_MANIFEST.json`.
