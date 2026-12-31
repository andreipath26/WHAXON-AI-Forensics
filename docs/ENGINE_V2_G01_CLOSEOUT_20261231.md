# G01 capability and workflow inventory — gate closeout (2026-12-31)

**Gate-specific decision: CLOSED, contingent on passing exact-head full merge verification under AGENTS.md.**

This closes G01 execution-surface inventory and the fixed isolated controlled-lab chain, not production release authorization or the remaining G02-G10/E1-E9/D1-D6 gates.

## Coverage and requirements

- Reconciled the 282-row roadmap baseline; catalog tools, typed first-party and semantic aliases; adapter autoload; session transports; legacy process/network sinks; CLI modes; API routes across all Flask modules; V2 UI templates and control counts; deployment assets and CI workflows.
- Reproducible source audit: `python scripts/g01_capability_census.py`. Machine-readable guard: `docs/ENGINE_V2_G01_CROSSWALK.json` and CSV. Static tool discovery does not grant authorization or claim readiness.
- Fixed G01 lab sequence: scope, recon, enumeration, supported lab-only initial-access fixture, verification, sealed evidence/report and retest.

## Observed controlled-lab evidence

- Candidate SHA: `2d2af607eb81c791abcd8938e8754b535e13dc5a`.
- CI run: https://github.com/andreipath26/WHAXON-AI-Forensics/actions/runs/52971359600
- G01 controlled-lab chain: SUCCESS, on GitHub Actions Ubuntu/Python 3.12 Docker/AppArmor/BPF fixed-isolated topology.
- Worker and pinned-scanner systemd, E5 real systemd host smoke: SUCCESS.
- Retained controlled-lab artifact: ID `18332447227`, SHA-256 `cd0737a201df5c1d7a0de4959149ffc542cdd238f2e5724e6fe8acc32badd2c4`.
- Earlier CI candidate also exposed three failures in generic legacy/test capability reconciliation; the closeout change restores pass-through identity only for well-formed unadmitted evidence while preserving separate provider-admission authorization.

## Final acceptance control

PR #432: https://github.com/andreipath26/WHAXON-AI-Forensics/pull/432. The final head must pass Python tests, G01 lab, systemd host/worker and Full merge verification, without skips or canceled jobs; the merge record identifies the exact accepted SHA. This record cannot override a failing current CI.

## Explicit exclusions from this gate (not from the project)

Provider-by-provider runtime qualification, complete authorization and side-effect recovery, interactive client behavior, external real-target exercises, independent review, accessibility review, and production install/upgrade/rollback remain mandatory under G02-G10 and E/D release qualification. No provider or feature is authorized for exclusion.

**Review/approval:** Owner explicitly requested complete G01 gate closure in the 2026-12-31 work session. Controlled lab used only repository-owned isolated fixtures; no outside target authorization was implied.
