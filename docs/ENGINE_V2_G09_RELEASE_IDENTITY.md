# G09 — Release identity and artifact verification

This checklist is the release-identity record for one candidate. It must remain OPEN until every field is populated from the same immutable candidate.

## Candidate identity

- Commit SHA: 
- Version: 
- Tag: 
- Tag points exactly to candidate SHA: 
- Candidate CI run: 
- G08 qualification record: docs/ENGINE_V2_G08_QUALIFICATION_MANIFEST.json

## Artifact set

For each published artifact, record the exact filename, byte size, SHA-256, producing workflow run, and download location.

| Artifact | Filename | Size | SHA-256 | Workflow run | Verified |
|---|---|---:|---|---|---|
| Wheel |  |  |  |  |  |
| Source distribution |  |  |  |  |  |
| Checksums file |  |  |  |  |  |

## Required checks

- [ ] Version metadata matches the intended release version.
- [ ] Tag resolves to the exact candidate commit.
- [ ] Candidate CI and G08 qualification are green for that exact SHA.
- [ ] Wheel and sdist are reproducible inputs for the recorded checksums.
- [ ] Checksums were independently recomputed from downloaded artifacts.
- [ ] Release notes identify limitations and unsupported environments honestly.
- [ ] Publication destination and publication result are recorded.
- [ ] Rollback or release-withdrawal procedure is identified.

## Decision

- Status: OPEN
- Reviewer:
- Decision timestamp:
- Notes:

A release is not accepted while any required check is blank, stale, skipped without an explicit decision, or attached to a different commit.
