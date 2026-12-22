# Engine V2 Batch 6 — Release Evidence and Exact-Candidate CI

**Scope:** P5 release evidence/CI contracts. **Status:** implemented in this
batch; final release qualification remains open until retained evidence passes
and an operator approves the exact candidate.

## Exact-candidate CI boundary

The tag workflow requires completed successful `push` runs for the same SHA on
`main` for `CI`, `Production qualification evidence`, `Offline installation
qualification`, and `Upgrade and rollback qualification`. A missing,
in-progress, failed, differently sourced, or differently branched run blocks
publication.

## Artifact evidence contract

`scripts/verify_release_artifacts.py` validates exactly one wheel and one
source archive. It checks distribution `Name`/`Version`, expected filenames,
wheel `METADATA`, `WHEEL`, and `RECORD` membership, sizes and SHA-256 hashes,
and source archive `PKG-INFO`, `pyproject.toml`, and packaged source contents.

It writes `whaxon.release-artifact-manifest.v1`, containing the candidate
commit SHA, package/version identity, artifact filenames, sizes, SHA-256
digests, and inspected metadata. An existing manifest must match as structured
JSON and cannot be silently replaced by a later build.

Both production qualification and release workflows run this verifier. The
release workflow retains the manifest for 90 days alongside coverage evidence;
production qualification passes it into the fail-closed validator.

## Evidence boundary

These checks prove that the named CI workflows and built artifacts are bound to
one candidate at the release boundary. They do not prove that every P5
implementation requirement, controlled-target test, independent security or
accessibility review, production deployment, or operator release decision has
passed. Missing retained evidence remains `HOLD`; workflow success is not
production authorization.

## Local checks

```bash
python -m pytest -q tests/test_release_preflight.py tests/test_release_artifacts.py
```
