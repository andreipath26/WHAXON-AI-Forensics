> 2026-12-31 update: Current G01 source-inventory and fixed isolated-lab gate decision is recorded in `docs/ENGINE_V2_G01_CLOSEOUT_20261231.md`; the dated migration limitations below are not waivers of G02-G10.

# Engine V2 G01 capability and dispatch crosswalk

**Status:** implementation inventory for the next G01 batch; **not** gate
acceptance or provider qualification.

This crosswalk records where a capability request is authored, persisted,
approved, dispatched, and reported in the current source tree. A row marked
`open` is intentionally not presented as migrated or release-ready.

| Surface | Current owner | Persistence / authority | Dispatch status | Migration status | Regression guard |
|---|---|---|---|---|---|
| CLI `run`, `recon`, `validate`, `retest` | `interfaces/cli/*_cmd.py` → Core workflow services | V2 plans and approvals in workflow stores | Approved plans queue durable run requests | `run` and `recon` retire direct `--legacy` execution; verification/retest proposal paths remain guarded | `test_engine_v2_cli_mode_inventory.py`, `test_engine_v2_cli_plan_proposal.py`, command-specific tests |
| CLI `workflow` | `interfaces/cli/workflow_cmd.py` | Mission, plan, approval, attempt, evidence stores | V2 durable worker only | `migrated` for supported workflow commands | `test_workflow_cli.py`, `test_workflow_run_requests.py` |
| Web `/ui-v2` | `interfaces/web/server.py` + templates | Shared Core workflow services | Review → approve → queue; no hidden direct dispatch | `partial`: legacy compatibility routes remain separately gated | `test_server_workflow_v2.py`, `test_web_ui_v2_run.py` |
| Web retired tool/AI routes | `interfaces/web/server.py` | No new target-task state | HTTP 410; no dispatch/resume | `retired` | `test_server_ai.py`, `test_server.py` |
| TUI workflow screen | `interfaces/tui/screens/workflows.py` | Shared workflow stores | Uses proposal/approval/request services | `partial`: UI-03 acceptance remains open | `test_tui_workflows.py` |
| GUI entrypoint | `interfaces/gui/app.py` | Embedded `/ui-v2` | Uses web workflow boundary | `migrated` at entrypoint; legacy module remains compatibility-only | `test_gui_entrypoint.py` |
| Legacy Metasploit/session paths | `interfaces/web/server.py`, `core/session_v2.py`, `core/msf_rpc_v2.py`, `core/msf_network_v2.py` | Legacy stores and session state | Supported MSF operations are typed V2 proposals/providers; arbitrary legacy compatibility execution remains retired | `supported surface migrated`; external qualification is separate | source inventory and provider binding checks |
| Historical runner callsites | `core/runner.py` with separately tracked compatibility and external sinks | Runner and service-level V2 authorization policies | Existing direct sinks have a static AST census; this does not prove complete safety or effect recovery | `open`: exhaustive runtime and provider-effect closure is separate from the static inventory | `test_engine_v2_legacy_callsite_inventory.py` |

## Capability admission versus execution

The catalog and provider bridge identify capabilities and target types; they do
not prove that a binary is installed, that a provider passed a lab smoke, or
that a result is suitable for release. Dispatch requires a pinned capability,
provider identity/version, scope approval, and a durable approved plan. The
current inventory therefore keeps these statuses separate:

`registered` → `ready` → `plan-authorable` → `approved` → `dispatched` →
`result-sealed`.

Only the last two states have execution evidence, and neither is a substitute
for provider-specific qualification. The existing provider portfolio and CLI
mode inventories remain the authoritative detailed lists; this file is the
cross-surface migration map. The reproducible `scripts/g01_capability_census.py`
now reconciles catalog rows, semantic aliases, built-in adapters, CLI mode
records and native first-party IDs against source. Its output never asserts
that installation, lab evidence, or target execution occurred.

## Required follow-up before G01 acceptance

- Reconcile every remaining legacy caller with an explicit migrate, retire, or
  approved-out-of-scope decision.
- Run the static inventory guards on the exact candidate tree and review any
  source drift rather than treating a passing count as behavioral proof.
- Qualify each admitted provider independently; a controlled workflow chain is
  not portfolio-wide provider qualification.
- Record exact-head CI and operator review evidence in the gate acceptance
  record. This document does not close G01.
