# G08 exact-candidate qualification

This gate qualifies one exact release candidate, not a historical branch state.

## Execution

1. Merge the candidate to `main`.
2. Record the resulting full commit SHA.
3. Run **G08 exact-candidate qualification** with `candidate_sha` set to that SHA.
4. Require every job to pass:
   - exact candidate identity and ancestry;
   - Python 3.11, 3.12 and 3.13 static/test matrix;
   - wheel and sdist build, metadata validation, clean-wheel smoke and SHA-256 output;
   - web/browser smoke;
   - Ubuntu and Windows installation/CLI smoke.
5. Retain the workflow URL and uploaded artifacts in `ENGINE_V2_G08_ACCEPTANCE_MANIFEST.json`.

A green run for another commit does not qualify the current candidate. The workflow refuses a checked-out SHA that differs from the requested SHA.

## Skips and limitations

A required environment may be unavailable, but it may not be silently skipped. Any exception must be recorded in the manifest with the environment, reason, impact, and compensating evidence. A limitation is not a pass and does not authorize deployment.

G08 evidence also does not replace G07 installation/deployment evidence or G09 release identity verification.


## Service-boundary evidence

G08 does not silently treat absent service checks as passed. The systemd and Docker service checks are authoritative in the G07 installation/deployment qualification workflow and must be run successfully for the same candidate SHA. A G08 record must link the exact G07 run and retain its artifacts; if either check is unavailable, the candidate remains OPEN and the limitation must name the environment, affected capability, mitigation, and owner decision.
