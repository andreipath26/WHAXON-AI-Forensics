# Engine V2 Batch 5 Slice C — UI-03 acceptance inventory

**Page:** Run & Orchestration  
**Route:** `/ui-v2/run`  
**Template:** `src/whaxon/interfaces/web/templates/ui_v2_run.html`  
**Status:** inventory and CI qualification defined; deployment acceptance remains open

This slice establishes a reproducible acceptance contract for the canonical
Run & Orchestration page. It does not change Core, web-server routes, workflow
authorization, or provider execution. Adding, renaming, or enabling a stable
control requires updating the contract and its tests in the same change.

## Stable control/state inventory

| Control ID | Element | Initial state | Acceptance meaning |
|---|---|---:|---|
| `toggle-planner-gate` | button | disabled | Reference approval-gate control is not an execution path |
| `v2-mission-select` | select | enabled | Select an existing durable mission |
| `v2-plan-select` | select | disabled | No plan is selectable until a mission is selected |
| `v2-refresh-missions` | button | enabled | Refresh durable mission inventory |
| `v2-use-plan` | button | disabled | Review only after a plan is selected |
| `v2-mission-objective` | input | enabled | Author the objective for a proposed mission |
| `v2-capability-select` | select | disabled initially | Enabled only after provider inventory is usable |
| `v2-provider-select` | select | disabled | Enabled only after a valid capability/provider choice |
| `v2-create-plan` | button | disabled initially | Creates a saved proposal after V2 readiness/input checks |
| `v2-plan-id` | input | enabled | Enter an existing durable plan ID for review |
| `v2-load-plan` | button | enabled | Load and review a durable plan |
| `v2-submit-run` | button | disabled | Enabled only for a reviewed plan with required approval |
| `v2-cancel-run` | button | disabled | Enabled only while a durable run request exists |
| `v2-inspect-report` | button | disabled | Enabled after a plan is loaded |
| `v2-propose-followups` | button | disabled | Enabled after a plan/evidence context is loaded |
| `v2-save-followups` | button | disabled | Enabled after a plan/evidence context is loaded |
| `run-tool-select` | select | enabled | Legacy catalog is inventory-only, never dispatch authority |
| `run-target-input` | input | enabled | Target input for V2 proposal authoring |
| `run-active-btn` | button | enabled | Sole visible primary action; creates a saved V2 plan |
| `ai-planner-toggle` | input | disabled | Legacy/unverified AI execution is fenced |
| `cli-input` | input | disabled | Arbitrary shell input is fenced |
| `btn-pause` | button | disabled/hidden | Legacy pause control is fenced |

The exact inventory is executable in
`tests/test_batch5_slice_c_ui03_acceptance_inventory.py`.

## Required lifecycle evidence

The dedicated browser qualification asserts:

1. Initial page state exposes the stable inventory, hides legacy pause, and
   contains no passive or legacy direct-run action.
2. The sidebar resolves to the five canonical destinations defined by the
   page shell.
3. Loading an existing V2 plan enables only review-bound actions: submit,
   evidence inspection, and follow-up proposal controls. It never enables
   arbitrary shell input, the AI toggle, or legacy pause behavior.
4. Existing UI-03 browser tests cover scope refusal, single-flight plan
   creation, malformed provider inventory, session-plan behavior, follow-up
   proposal boundaries, and external-request fencing.

## Qualification command

The `batch5-ui03-run` CI job runs this exact inventory suite plus the existing
UI-03 browser, session, visual/accessibility, and cross-page control tests on
Python 3.11. It is included in `full-merge-gate`. Visual review, manual
accessibility review, and deployment-host acceptance remain separate D1–D6 /
UI-03 sign-offs and are not inferred from automated tests.
