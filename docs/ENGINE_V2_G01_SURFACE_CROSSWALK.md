# Engine V2 G01 surface crosswalk — bounded inventory

This document is the current static crosswalk for the advertised workflow
surface. It is an inventory guard, not a production approval or a claim that
every provider is installed, reachable, or independently qualified.

## Surfaces and authoritative owners

| Surface | Authoritative source | Persistence/boundary | Guard or acceptance evidence |
| --- | --- | --- | --- |
| CLI modes | `docs/ENGINE_V2_G01_CLI_MODE_INVENTORY.csv` and `src/whaxon/cli.py` | Rows classify V2 workflow, supporting, import, report, or explicit legacy boundaries. | `tests/test_engine_v2_cli_mode_inventory.py`, `tests/test_engine_v2_cli_surface.py`, and this crosswalk guard. |
| HTTP/API routes | `src/whaxon/interfaces/web/server.py`, `v2_services_api.py`, and `bounty_campaign_api.py` | V2 plans, approvals, run requests, attempts, events, and evidence are persisted through Core stores; legacy routes are separately identified. | `tests/test_engine_v2_legacy_callsite_inventory.py`, `tests/test_p0_baseline_inventory.py`, `tests/test_g01_capability_census.py`, and route-specific tests. |
| Browser UI | `src/whaxon/interfaces/web/templates/ui_v2_*.html` | UI actions are client requests into the shared API; route presence does not establish control parity or visual acceptance. | `tests/test_v2_ui_mandatory_crosswalk.py`, `tests/test_web_ui_v2_route_matrix.py`, and page-specific tests. |
| Tool/provider catalog | `src/whaxon/core/providers.py`, `src/whaxon/core/provider_execution.py`, `src/whaxon/adapters/registry.py`, and `src/whaxon/data/tools.json` | Capability admission, target types, permissions, and provider bindings are checked before dispatch; binary readiness and qualification remain separate. | `tests/test_providers.py`, `tests/test_catalog_provider_readiness_truthfulness.py`, `tests/test_g01_builtin_adapter_autoload.py`, `tests/test_g01_capability_census.py`, and the controlled-lab chain. |
| Durable workflow state | `src/whaxon/core/store.py` and `src/whaxon/core/workflow.py` | Immutable plans, exact-task approvals, leases, attempts, cancellation fences, result reconciliation, and evidence seals are durable. | `tests/test_workflow.py`, `tests/test_workflow_run_requests.py`, and Engine V2 lifecycle suites. |
| Local deployment | `Dockerfile`, `docker-compose.e5.yml`, `docker-compose.g01-lab.yml`, `whaxon-workflow-worker.service`, and `.github/workflows/ci.yml` | Web/worker and controlled-lab deployment paths are bounded to the documented CI topologies. | E5/systemd/Docker smoke jobs and the G01 controlled-lab job in CI. |

## G01 boundary

The crosswalk deliberately does not infer that a catalog row proves executable
availability, that a passing route proves all UI controls are wired, or that a
controlled lab authorizes an external target. The G01 controlled-lab chain is
repeatable evidence for the checked-in topology only. It is **not production
approval**, unrestricted scanner authorization, or closure of G02–G10/D1–D6.

The source-derived G01 census is executed by `python scripts/g01_capability_census.py` and
fails on missing catalog adapter/semantic bindings or omitted V2/bounty API modules.
It records unknown installation/qualification as unknown, never as acceptance.
The accompanying static tests fail when an inventory row names a source or
regression guard that no longer exists. Any surface change therefore requires
an explicit crosswalk and test review instead of silently drifting from the
documented workflow boundary.

## G01 gate-specific closeout (2026-12-31)

The inventory and fixed isolated controlled-lab chain are accepted in `docs/ENGINE_V2_G01_CLOSEOUT_20261231.md`. This does not qualify every provider, UI control, external target, or production release. The other gates remain open.
