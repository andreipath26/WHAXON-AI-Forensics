# Production qualification checklist

This is the operator-facing checklist for an exact WHAXON release candidate. Run
`python scripts/validate_production_qualification.py` against the retained JSON
evidence directory and the candidate `dist/` directory. The validator writes a
reviewable report and exits non-zero unless every required row is `passed`.

## Candidate identity

- [ ] Record the full source commit SHA.
- [ ] Record the package name and version from `pyproject.toml`.
- [ ] Confirm every evidence file, artifact, and CI run refers to that same SHA and version.
- [ ] Retain the validator report and its `.sha256` sidecar with the release record.

## Evidence rows

| Area | Required evidence | Pass condition |
| --- | --- | --- |
| Coverage | Matrix, runtime paths, and limitations | The supported matrix is exercised and residuals are explicit. |
| Package metadata | Metadata, version, entry points | `pyproject.toml` and built-package metadata agree. |
| Install | Wheel, sdist, extras, offline failure, resources | Fresh-environment results are retained, including negative paths. |
| Upgrade | Supported upgrade, reinstall, state preservation | Before/after state and the exact upgrade command are retained. |
| Rollback | Failed upgrade, rollback/rebuild, backup/restore | Recovery is actually performed and post-recovery state is checked. |
| Release artifacts | Inventory, SHA-256, metadata, candidate binding | All wheel/sdist files are hashed and tied to the exact candidate. |

Evidence JSON uses this minimal shape:

```json
{
  "schema_version": "whaxon.production-qualification.evidence.v1",
  "candidate": {"commit_sha": "<full sha>", "version": "1.0.0"},
  "checks": [
    {"id": "install_wheel", "status": "passed", "evidence": ["ci://run/123"]}
  ]
}
```

`status` must be `passed`, `failed`, or `blocked`. A missing row is blocked;
`--allow-missing` is only for producing an inventory report and cannot qualify a
release. Conflicting duplicate rows are reported as failed. Evidence paths are
references to retained logs, reports, CI artifacts, or operator records; they do
not replace those records.

## Release decision

- [ ] Validator result is `QUALIFIED` for the exact candidate.
- [ ] Independent review and any required authorized target/lab evidence are attached.
- [ ] Operator explicitly authorizes publication and rollout.
- [ ] If any row is `failed` or `blocked`, record `HOLD`, the owner, and the recovery plan.

The current repository may contain bounded G07 or CI evidence without being a
production qualification. Do not copy a historical pass into a new candidate.
