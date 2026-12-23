# Engine V2 migration-slice completion matrix

**Source baseline:** commit `109bca9c` (`Complete Engine V2 execution boundary migration`) plus the current working-tree implementation changes. This document changes documentation only.

**Purpose:** Reconcile the exact migration slice implemented in the current
source with the older execution inventory and master roadmap. This matrix is
not a release checklist and does not close E1–E9 or any broader roadmap gate.

## Completion matrix

| Migration requirement | Current classification | Source evidence | What is still open |
| --- | --- | --- | --- |
| AI executor must not directly invoke tool runners | **Complete for the boundary slice** | `src/whaxon/ai/executor.py` accepts a typed V2 proposal/submission service; runner callables were removed; execution stops at proposal/`pending_approval`. | Full AI orchestration, multi-role planning, evidence-cited replanning and release qualification remain open. |
| AI bridge must not directly execute tools | **Complete for the boundary slice** | `src/whaxon/core/ai_bridge.py` converts actions into immutable provider-bound `WorkflowPlan` objects and does not approve, enqueue or dispatch them. | Broader AI lifecycle and persistent planner/context roadmap requirements remain open. |
| Rules provider must not call `run_tool`/`run_in_session` as execution authority | **Complete for the boundary slice** | `src/whaxon/ai/providers/rules.py` emits `propose_tool` and `propose_session_tool` actions. | Full action/provider coverage and end-to-end qualification remain open. |
| GUI execution must migrate rather than merely be disabled | **Complete for the boundary slice** | `src/whaxon/interfaces/gui/main_window.py` creates provider-bound plans, records approval, queues durable workflow requests and cancels through the durable request boundary. | Complete per-control UI wiring, visual/accessibility acceptance and cross-client parity remain open. |
| MSF port-forward and pivot routes must leave legacy gates | **Complete for the supported surface** | `src/whaxon/interfaces/web/server.py` routes call typed proposal services; `src/whaxon/core/msf_network_v2.py` provides port-forward, route-list and pivot capabilities. | External qualification and live-provider acceptance remain separate release requirements. |
| MSF client parity | **Complete for the repository-supported surface** | `src/whaxon/core/msf.py`, `src/whaxon/core/msf_rpc_v2.py`, `src/whaxon/core/msf_network_v2.py` and the `msf_engine_v2` catalog row cover framework status, module families/info/options/execution, payloads, handlers, sessions, jobs, port forwards, routes and pivots through typed workflow proposals. | Metasploit RPC methods outside the explicitly admitted typed surface remain default-denied; external qualification remains open. |
| Impacket typed V2 authorization coverage | **Complete for the repository-supported surface** | `src/whaxon/adapters/impacket.py`, `src/whaxon/core/impacket_v2.py` and the SMB/WMI providers cover every Impacket operation represented by the catalog/adapter surface with typed manifests, scope, authorization, credential isolation and evidence. | Operations outside WHAXON’s represented surface remain default-denied and require a new typed contract before admission. |
| Session durable identity | **Complete** | `src/whaxon/core/store.py` persists session identity, confidence, transport, generation and reconnect count; providers register identities and attach them to results. | External transport qualification remains separate. |
| Session cancellation | **Complete for the durable contract** | Cancellation is enforced before, after and between reconnect attempts and prevents cancelled sessions from certifying successful results. | A remote system’s own stop receipt remains provider evidence, not an assumption. |
| Session reconnect | **Complete for bounded provider recovery** | `_session_call_with_reconnect` performs bounded retries, records transitions and refuses reconnect after cancellation or terminal failure. | Long-lived remote-session reattachment remains transport-specific. |
| Session recovery | **Complete for durable workflow state** | Startup reconciliation, provider-job recovery, manual reconciliation and no-replay fencing are persisted through `Core` and `JobStore`. | Remote recovery is only claimed when a provider receipt or operator reconciliation exists. |
| Provider-side external-effect reconciliation | **Complete for the durable contract** | Effect transitions, crash/lost-lease classification, result-only recovery, manual reconciliation and read-only operator inspection are implemented; uncertain effects are never automatically replayed. | Remote effect verification remains evidence-bound. |
| Migration inventory/master roadmap classification | **Reconciled for this slice** | Current tables now classify AI, GUI and MSF network routes as V2 proposal/provider clients; historical snapshots are explicitly historical. | The wider roadmap remains active. No E1–E9 gate or release qualification is closed by this matrix. |

## Gate impact

This slice advances E3, E4 and E5 bounded implementation evidence and removes
the previously stale classification of the migrated AI/GUI/MSF route paths as
direct legacy execution owners. It does **not** close those phases: full
transport parity, external-effect recovery, security acceptance, UI acceptance,
deployment qualification and release authorization remain required.
