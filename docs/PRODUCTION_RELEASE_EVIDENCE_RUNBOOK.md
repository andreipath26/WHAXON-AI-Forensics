# WHAXON exact-candidate production-release evidence

This is the operator procedure for a future release. It does **not** certify the
current candidate or authorize a publication.

## Two different qualification modes

The `Production qualification evidence` workflow on a pull request or normal
main push runs with `--allow-missing`. That mode preserves a HOLD inventory,
even if the GitHub Actions job itself finishes successfully. A green inventory
job must never authorize publication.

The same workflow can be run manually, on **main**, with
`evidence_run_id` set to the numeric Actions run ID containing a retained
artifact named `whaxon-external-evidence-<exact 40-character candidate SHA>`.
It downloads that artifact and invokes
`scripts/validate_production_qualification.py` **without**
`--allow-missing`. A missing artifact, malformed evidence or any blocked/failed
check fails this run.

## External evidence contract

The artifact must contain JSON evidence records (files may be in nested
directories) that the independent reviewer or authorized test operator has
actually generated. Every record must contain:

```json
{
  "candidate": {
    "commit_sha": "<exact full main candidate SHA>",
    "version": "1.0.0"
  },
  "checks": [
    {
      "id": "engine_E1",
      "status": "passed",
      "reviewed_by": "<independent reviewer identifier>",
      "proof": "<immutable review/evidence reference>",
      "reviewed_at": "<ISO 8601 review timestamp>"
    }
  ]
}
```

The canonical list of all required checks comes from
`docs/PRODUCTION_QUALIFICATION_MANIFEST.json`. This includes the actual
installation, upgrade, rollback, coverage and artifact checks, every
`engine_E1` through `engine_E9`, every `ui_D1` through `ui_D6`, and
`operator_release_authorization`. The latter requires
`approved_by`, `approval_reference` and `approved_at`.

These fields are evidence references, **not** evidence substitutes. Do not mark
a check `passed` without executing or independently reviewing its real
qualification. A `failed` or `blocked` check remains HOLD; never infer pass
from an installed package or successful CI.

## Publication sequence

1. Complete Engine V2, all UI controls and internal unit, integration, static
   and browser tests. Retain the complete full matrix result against the final
   exact commit.
2. Run explicitly authorized real-target, accessibility, independent security,
   systemd/Docker, install, upgrade, rollback and recovery qualification.
   Collect evidence without adding self-referential candidate SHA fields to
   committed source files.
3. Reconcile `docs/RELEASE_ACCEPTANCE_STATUS.json`: only explicitly reviewed
   gates may be `ACCEPTED` and must record `reviewed_by` and `proof` in
   `external_evidence`. Other gates remain `OPEN`. Commit that reconciliation,
   then verify the resulting **new** candidate SHA.
4. Retain independent exact-SHA JSON records via the separate evidence-
   collection GitHub Actions run. Its artifact name must match the new SHA.
   Do not reuse evidence for an earlier source candidate.
5. On the exact candidate's main branch, manually dispatch
   `Production qualification evidence` with that run's
   `evidence_run_id`. Inspect the resulting report; require
   `decision: QUALIFIED`, zero blocked/failed checks, the correct digest and
   all reviewer/operator proof rows.
6. Only then create the version tag. The release workflow checks main ancestry,
   exact-main CI and G08, source gate reconciliation, plus the unexpired exact-
   main `QUALIFIED` report artifact. The tag is not permission to bypass
   required protected environments or owner/independent reviewer approval.

No current WHAXON gate is promoted by writing this runbook.
