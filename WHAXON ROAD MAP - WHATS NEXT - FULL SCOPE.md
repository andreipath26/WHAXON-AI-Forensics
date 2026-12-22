# WHAXON — PRODUCT ROADMAP MASTER

> **Current implementation and operating status — 2026-12-11.** Engine V2 is active and deployed per owner confirmation. Full-roadmap implementation remains active, and the ledger records remaining acceptance and qualification work. Those open requirements are not an operational hold on Engine V2. Main includes PR #331 at `87ea42745585a9892642ba6642821d4011378fff`; its exact-head checks passed in [CI run #48840199106](https://github.com/andreipath26/WHAXON-AI-Forensics/actions/runs/48840199106) after a Python 3.11 retry.
>
> **Active implementation gaps (not exclusions or deferrals):** finish Nemesis upstream mode/field parity and qualify end-to-end L2/L3 policy and BPF enforcement on target hosts; verify WMI DCOM/RPC negotiated-port behavior within the plan-bound per-attempt range; complete Hydra module/option and credential-source parity and establish enforceable or conclusively bounded remote HTTP proxy effects; integrate remaining roadmap-advertised Impacket/catalog capabilities; close UI/client lifecycle and control parity; finish sensitive-field rotation and safe query shapes; reconcile every roadmap requirement to implementation, review, regressions, and exact-candidate qualification. Systemd/BPF attachment and provider controls are present on supported paths; target-host qualification remains open.
>
> **Historical snapshot — 2026-11-29; main `6be7673b`, superseded.** The earlier assertion that phases 1–8 were complete, the 7 core UI pages were 100% wired, and the HOLD was lifted described a bounded solo-v1.0 status and was assistant-authored. It is not current scope, acceptance, or release authorization.

> **Historical source reconciliation (2026-11-05; inspected main `9bd4dfe`):** E5 [PR #124](https://github.com/andreipath26/WHAXON/pull/124) **merged November 5** with exact PR-head 12/12 CI. This establishes bounded E5 engineering acceptance, NOT production sign-off. UI PRs #126 (Dashboard) and #127 (Scope & Targets) are merged; their merges do not close D1–D6 or authorize deployment. The final pre-merge #127 head `bf89063` passed focused Scope acceptance and Dashboard visual CI, but its Full CI run [42063514323](https://github.com/andreipath26/WHAXON/actions/runs/42063514323) failed when the Python 3.13 lane's Ubuntu mirror download exceeded the 17-minute pandoc-install timeout; its tests did not run, while Python 3.11/3.12 and the other reported jobs passed. This branch increases the bounded timeout without skipping report/PDF tests. Legacy dispatch migration, E6, independent evidence anchoring, real authorized targets and V1 G01–G10 release gates remain OPEN. Engine V2 UI implementation continues; external E6 qualification is active implementation work until the full agreed UI and engine scope is internally complete. Older assertions that E5 or #127 merge is pending are superseded.

> **Historical source and delivery-sequence reconciliation (2026-11-06; implementation baseline at main `0cef416155623199d8cb551b809dd469d62b4778`; superseded by the current status block above):** Exact-head CI run [42253317306](https://github.com/andreipath26/WHAXON-AI-Forensics/actions/runs/42253317306) passed all 20/20 jobs. Bounded G01–G05 and G07–G09 evidence remains useful engineering evidence, not full release approval. The current tree includes the G01 CLI inventory and AST guard, the PR #144 report overhaul, and the PR #143 upgrade smoke. Remaining implementation includes exhaustive legacy caller coverage, V2 lifecycle parity, full UI behavior/control wiring, and integration/recovery work. UI implementation is active. Run internal tests throughout implementation. Complete internal and controlled-lab validation alongside implementation. Finish independent review, accessibility review, and production-like rollout/rollback qualification before release. G10 remains **HOLD — NOT READY TO DEPLOY** until that sequence and final candidate qualification are complete.

> **Previous implementation snapshot — 2026-11-20 (superseded by the current-head reconciliation below).** Main was at `dfe6a38` after PR #221 merged; the merge-head README-freeze and CI workflows passed. A local continuation then contained typed request validation for V2 budget, approval, and recovery endpoints. This snapshot and its local test limitations are retained as historical evidence, not as the current branch or CI status.

> **Historical implementation status — 2026-11-21; main `f32ce0913d460f046f6d984ec54a1f7f5d775409`; superseded by the current status block above.** PR #226 merged after its exact head `65cae35059934a6032cb250bca3752152c88d918` passed CI [44833852913](https://github.com/andreipath26/WHAXON-AI-Forensics/actions/runs/44833852913) (20/20), README freeze [44833852900](https://github.com/andreipath26/WHAXON-AI-Forensics/actions/runs/44833852900), and dashboard acceptance [44833853031](https://github.com/andreipath26/WHAXON-AI-Forensics/actions/runs/44833853031). The squash merge has the same source tree as that tested head; no separate merge-SHA check run is recorded yet. PR #226 added explicit execution-path dispositions and regressions for legacy opt-in scope denial and real-effect cancellation/no-replay. Provider-specific effect reconciliation, full legacy-client lifecycle parity, complete UI control wiring, integrated acceptance, and external qualification remain open. G10 remains **HOLD — NOT READY TO DEPLOY**; no V2 release tag, package publication, or production deployment exists.

**Canonical product scope, priorities, delivery sequence and release gates. Consolidated 2026-11-05.**

The original product roadmap below is the governing source. The competitor-capability analysis is subordinate strategic input, not a parallel work order. The dated state snapshot is retained solely as historical evidence; exact-head code, tests and acceptance determine current state.

## Part I — Authoritative product roadmap

# WHAXON — Product trajectory and release gates

> **E5 engineering review (2026-11-04):** E5's supported durable V2 service has [bounded engineering acceptance evidence](docs/ENGINE_V2_MASTER.md) on source SHA `557311dfa125`, [12/12 CI](https://github.com/andreipath26/WHAXON-AI-Forensics/actions/runs/41815823360), and passing supervised Ubuntu systemd plus Docker worker/restore smokes. **Historical status at the time of this 2026-11-04 review:** final documentation-head CI and PR #124 phase-review/merge were still pending then; PR #124 subsequently merged on 2026-11-05. See the current-head reconciliation above. **This is not production acceptance:** legacy direct dispatch remains a recorded P2/E4 migration obligation, and G01–G10, real-target, external audit-anchor and full deployment gates remain OPEN. Earlier pre-E5 status notes below are historical.

## Engine V2 implementation-first sequence

Complete the full V2 engine and supplied UI roadmap scope across P1–P8 and E0–E9 before beginning final external qualification. Keep internal unit, integration, static, adversarial, and browser testing active throughout development; fix defects as they are found. These checks support implementation and do not substitute for final external qualification.

Complete these qualification activities as release acceptance work after the corresponding implementation is ready: controlled target testing with explicit authorization, independent evidence/audit review, manual accessibility and security review, production-like multi-worker operation, and install/upgrade/rollback/restore exercises. Production rollout follows a passing exact-candidate qualification; it is not a development test or a prerequisite to finishing features.

Existing bounded lab and CI results remain historical engineering evidence. Complete implementation across P1–P8 and E0–E9; no phase or requirement is outside the completion denominator. Keep internal testing active, and perform controlled-target, independent-review, accessibility, security, deployment, upgrade, rollback and restore qualification when each implementation slice is ready.

> **Engine V2 current-head evidence note (2026-11-03):** At main `f0b25d3629d776b433f72c83db679bb41313c812`, the [dated source audit](docs/ENGINE_V2_MASTER.md) and [checkpoint ledger](docs/ENGINE_V2_AUDIT_CHECKPOINTS_2026-11-03.csv) reconcile 33 source-backed of 48 *selected unweighted checkpoints* (68.75% sampled presence), including newer E2–E5 changes and merged E5 service-unit work. This is **not** a whole-engine completeness or v1.0 release percentage. The roadmap's priority/acceptance requirements below remain authoritative and no E0–E6 phase has formal full-gate sign-off. The earlier 25/40 audit is historical.

> **Integration update — 2026-11-02, supersedes affected baseline statements below:** Four one-shot CLI commands now use `initialize(drain=False)` with regression coverage. Desktop startup targets `/ui-v2`. Test catalog consumers use the packaged seed; the duplicate tracked root catalog and unused qasync requirement/manifest entry are removed, while operator catalogs and protected legacy designs remain preserved. See [UI control inventory](docs/V2_UI_MANDATORY_CROSSWALK.md) for 793 source controls across 22 templates; static coverage does not establish complete runtime wiring, visual fidelity, accessibility or service parity. Local browser execution is blocked by unavailable Chromium downloads. The earlier CI/source records below describe their stated baseline, not acceptance of this integration.


**Historical reviewed snapshot:** 2026-11-02 · **Repository:** `andreipath26/WHAXON-AI-Forensics`
**Historical inspected baseline:** `6fa1fa5f9bcff9b7afffb87ca908b0f78562fa3b` · **Package at that snapshot:** `0.11.16`, Beta
**Current package identity:** `1.0.0`, Production/Stable metadata; no qualifying final publication is recorded. Current source identity is maintained by `docs/roadmap/implementation-ledger.json`.
**Decision:** implement and qualify the complete roadmap scope. **Full-scope acceptance is OPEN; no roadmap phase or requirement is excluded or deferred.**

This is the single active work order. It replaces the accumulated schedules, session diaries, tool-count targets and contradictory status snapshots in the previous roadmap. It does not turn implemented components into accepted product workflows; every requested capability remains active until verified complete. Current source/tests establish behavior; this file establishes priorities and acceptance; operator guides explain use. [Due diligence](docs/PROJECT_GOVERNANCE_MASTER.md) records removal and retirement decisions; [baseline register](docs/V1_0_BASELINE_AND_ACCEPTANCE_REGISTER.md) records source/test/CI evidence.

## 0. How to use this trajectory

Read the current baseline and implement all P0–P8 requirements in dependency order, closing §38 with exact evidence. A mapped critical correctness/security defect may move immediately into P1 while independent P0 inventory continues; P0 is not a serial waiting gate for a known bounded repair. P6–P8 remain active implementation scope, not gated expansion. Work on independent tasks concurrently only when contracts, ownership, integration order and tests are agreed; follow [the engineering execution model](docs/PROJECT_GOVERNANCE_MASTER.md).

Status meanings:

| Status | Meaning |
|---|---|
| Implemented | Source and regression coverage exist for the named behavior; acceptance may remain open |
| Partial | Some required behavior exists; specific gaps remain |
| Accepted | Named workflow passed its full gate on an exact revision/environment with retained evidence |
| Open | Required work or acceptance evidence is missing |
| Not implemented — active work | Required capability not yet implemented; remains in active scope until completed and verified |
| Retire after migration | Consumers/contracts must be migrated before removal |
| Remove after checks | No required behavior is lost; follow the due-diligence removal conditions |
| (removed) | No roadmap capability is excluded or deferred by this status glossary |

Do not derive a project-completion percentage from test counts, page counts, old DONE labels or merged PRs. There is no validated remaining-hours estimate. An accepted milestone needs commit, environment, commands/checks, result, limitations and evidence links. A failed, skipped or unavailable check is never a pass.

### Non-negotiable product rules

1. Deterministic plans and policy checks; AI proposes or explains, never grants authority or sets verification status.
2. Explicit consent bound to scope, exact plan/parameters, impact and expiry. An activated campaign may authorize routine in-envelope work; material changes and consequential actions need separate approval.
3. Bounded, allowlisted execution with least privilege, time/output/resource/rate ceilings, cancellation and fail-closed scope checks at dispatch and follow-up boundaries.
4. Independent verification. Tool output, exit zero, an installer result, a model assertion or a rendered page is not proof of success.
5. Attributable, timestamped, durable and tamper-evident evidence linking proposal, approval, action, observation, verification and recovery with stable operation/event IDs, plan/policy versions and digests, actor/approval identity and evidence hashes. Provide export and integrity checking through a verifiable hash chain or equivalent with an explicit trust anchor and stated limitations. Record denial, cancellation, timeout, crash, audit failure and uncertain effects. Hash chaining without an independent trust anchor is not immutability.
6. ZERO REDESIGN. Use the supplied `web ui files and rendering/` design inputs; preserve layout, typography, colors, spacing, components, icons, navigation and animations on supported desktop targets. Keep unimplemented controls visible as active gaps, mark them unavailable until their real backend path exists, and never delete distinct supplied reference designs or invent backend success. Preserve legacy design source unchanged.
7. CLI/API/headless services own behavior; clients do not own durable jobs or implement independent authorization rules. Preserve tested parsers, scope checks and data compatibility during migration.
8. No universal zero-false-positive, unlimited-scale, fully air-gapped or production-ready claims without evidence for the stated scope.

## 1. Where the project stands — prior-main baseline snapshot

> **Historical baseline notice:** The following workstream table and status narrative describe an earlier main-branch baseline, before PR #326 merged. They are retained for traceability. The authoritative current implementation state and active gaps are in the 2026-12-11 status block at the top of this document; all roadmap requirements remain active until implemented and accepted.

The product has substantial implementation. The remaining release work is correctness, consolidation, durable shared lifecycle and integrated acceptance—not rebuilding the existing Trust Layer or replacing the supplied UI.

| Workstream | Current evidence | Remaining boundary |
|---|---|---|
| Package and quality | `0.11.16` Beta, Python `>=3.11`; [13/13 CI jobs passed at `fc056d0`](https://github.com/andreipath26/WHAXON-AI-Forensics/actions/runs/42033360849), including Python 3.11–3.13, systemd, Docker, SearchSploit and installation lanes | Exact-SHA engineering checks, not v1.0 or the next HEAD's acceptance; standard test matrix still records environment-dependent skips |
| Runner, adapters, persistence | Shared `Core`, ToolRunner, SQLite store, 24 packaged catalog entries, registered parsers and session integrations | Reconcile catalog/adapter/provider/readiness distinctions and each advertised support combination |
| Existing correctness fixes | CLI `run` drains its own follow-ups while preserving older pending jobs; Nikto current-format parser; worker leases and session/pivot identity guards | Do not reopen fixed bugs from historical notes; audit other entry points and boundary races |
| Trust Layer | Request-context replay, deterministic validation, observation/blind checks, retest, reproduction helpers, coverage persistence/reporting | Prove evidence completeness, conservative outcomes, meaningful coverage and report reproducibility end to end |
| Supplied UI | 22 production templates/routes; 23 UI-v2 test modules; web root redirects to `/ui-v2` | All-control inventory, visual fidelity, accessibility, service parity, external assets and desktop entry-point acceptance |
| Setup/readiness | Packaged manifest, doctor, profiles, approval-bound Python install, curated apt/Homebrew plans, operation/history APIs | Platform/upgrade/offline/partial-failure/restart acceptance; native Windows tool install remains manual |
| Engine v2 | Versioned DAG/approvals; persisted missions, plans, tasks and attempts; mission cost/rate/deadline limits, durable run-request queue, provider routing, lease fencing, cancellation/audit and guarded reconciliation; **E5 bounded engineering acceptance merged in PR #124** | Legacy direct CLI/web/AI/Metasploit migration, whole-portfolio/transport parity and production, real-target and independent audit-anchor acceptance remain OPEN |
| Headless | Waitress local service plus separate Gunicorn web and durable worker systemd units; paired Docker E5 staging with CI-backed startup/restart and offline-state snapshot/restore | Bounded staging engineering smoke passed; production host/TLS/secrets, independent audit anchoring, external-effect crash, real-target and disaster-recovery acceptance remain OPEN |
| Expansion | Bounty ingestion/policy primitives and detailed approved designs exist | Full bounty autonomy, multi-target, broad Metasploit/provider coverage, patch application and enterprise are not delivered merely because designed |

The old Route/session-host collection failure is **closed at this baseline**: `routes.py` carries `session_host`, the live resolver supplies peer identity, regression tests cover drift/missing identity and the exact-baseline matrix passes. The historical approvals-browser failure is not a current red-CI blocker either. Keep security acceptance open without pretending these earlier failures still occur.

### Resolved correctness dependency — one-shot initialization

**Fixed and retained as regression coverage.** Current `coverage_cmd.py`, `validate_cmd.py`, `retest_cmd.py`, `recon_cmd.py` and `run_cmd.py` explicitly call `Core.initialize(drain=False)`; `tests/test_cli_initialization_isolation.py`, `tests/test_initialize_drain.py` and `tests/test_run_cmd.py` cover unwanted historical draining and intended own-follow-up behavior. The `Core.initialize(drain=True)` path still intentionally drains when selected by a long-lived worker. Earlier sections/dated snapshots describing default draining by those five one-shot commands are historical, not a current P1 bug.

## 2. Critical path and active workstreams

| ID | Outcome | Current status | Dependencies and execution | Acceptance / owner boundary |
|---|---|---|---|---|
| P0 | One trustworthy baseline and cleanup decisions | Active; exhaustive census and acceptance open | Foundation; continue inventory alongside independent repairs | Complete source/control census, AST guards, dispatch fences, retained evidence |
| P1 | Correct execution, scope and Trust Layer semantics | Active; full-scope acceptance open | Build on P0 contracts; fix known critical issues immediately | Strict authorization, zero startup dispatch, fail-closed boundaries, end-to-end evidence |
| P2 | Shared durable lifecycle and compatibility seams | Active; lifecycle and client parity open | Implement against P1 contracts; migrate callers without bypass | Shared V2 worker, durable budgets, crash recovery, cancellation and parity |
| P3 | Truthful first run and headless deployment | Active; supported-mode acceptance open | Implement alongside P2 integration | Python 3.11–3.13 entrypoints, doctor, systemd, Docker, upgrade and recovery evidence |
| P4 | Supplied UI integrated with real services | Active; full control and client acceptance open | Wire against P2/P3 service contracts while implementation proceeds | Every requested control backed by live V2 behavior, truthful state, accessibility and parity |
| P5 | Full-scope end-to-end readiness and release qualification | Active; qualification work remains open | Integrate P1–P4 and all remaining roadmap scope; qualify after implementation | Confinement, CLI/API/UI workflows, G01–G10 evidence and final release decision |
| P6 | Programme policy and bounded autonomy | Active; complete subsystem acceptance open | Implement policy and authorization contracts in parallel with prerequisite hardening | Isolated customer/bounty policies and audited in-envelope operations |
| P7 | Multi-target and competitive measurement | Active; implementation and acceptance open | Implement target policy and fan-out on shared lifecycle contracts | Per-target policy, bounded fan-out, seeded lab comparison |
| P8 | Selective platform/business expansion | Active; implementation and acceptance open | Implement every roadmap-named domain; sequence by technical dependency | Per-capability design, support, test evidence and qualification |

**Implementation queue:** (1) finish exhaustive execution-path, capability, and UI-control inventories; (2) migrate remaining legacy direct-execution clients onto shared V2 services and close cross-client policy parity; (3) complete provider-effect recovery, evidence/report behavior, and every engine/UI workflow named in the roadmap; (4) finish supported installation, headless operation, and internal regression/security/browser coverage across all phases. Run internal checks continuously and fix issues before declaring implementation complete.

**Qualification work queue:** After full roadmap implementation is complete and internal checks pass, run controlled real-target validation, independent evidence/security review, manual accessibility review, production-like deployment, and rollback/restore exercises. These are release qualification gates, not permission to omit implementation work. Earlier bounded test evidence remains historical and does not substitute for exact-candidate qualification.

### P0 — Baseline and repository simplification

- Maintain the exact source/CI baseline and capability states: implemented, integrated, partial, planned, unverified, unsupported, blocked.
- Inventory every advertised tool/adapter/provider, CLI verb, API route, UI control, worker, transport and deployment mode; record source, authorization, persistence, tests and limitations. This review maps principal paths; it does not close an exhaustive security or per-control audit.
- Execute only independently reviewable cleanup batches from the [disposition register](docs/PROJECT_GOVERNANCE_MASTER.md). Preserve Git history; no history rewrite or automatic branch deletion.
- Keep one maintained tool-catalog seed after migrating root-catalog consumers. Research inventories must not masquerade as runtime support.
- Retire historical implementation plans as active instructions. Keep unique rationale/evidence where necessary, with corrected links. Do not create another competing roadmap or a new archive full of duplicate files.
- Recheck `main` and exact branch tips before any later deletion. An ancestry-contained branch can be retired after reference checks; a diverged/squashed branch needs content/PR reconciliation.

**Exit:** one current baseline, disposition/retirement list, complete capability inventory, dependency map, work ownership and acceptance plan. This review does not mark the entire P0 exit accepted.

### P1 — Existing execution correctness and Trust Layer

- Preserve and extend the already-tested one-shot `initialize(drain=False)` isolation and `run` own-follow-up handling. Any new CLI entry point must demonstrate that it does not dispatch unrelated queued jobs.
- Verify fail-closed scope for original/redirected/resolved/replayed/follow-up/pivot/session targets, and recheck immediately before consequential dispatch. Cover ownership races, closed/drifted sessions, cancellation and descendants. Document external-tool DNS/secondary-request and egress limitations.
- Enforce approved action identity, permissions, scope, expiry and impact independently of AI/UI. Host/programme authorization and external RPC/TLS transport checks must not weaken during refactoring.
- Retain deterministic request-context replay for supported methods/headers/bodies and authenticated contexts without leaking secrets. Current security guards refuse POST and other state-changing replay until a separately authorized safe-replay contract exists; request-context storage is not proof that every method is replayable. Validate SQL/error markers, reflected XSS, blind timing, observation probes, malformed inputs and changed scope; state timing limitations.
- Retest only eligible previously verified findings; keep `fixed`, `still_vulnerable`, `inconclusive` and reasons distinct. Network failure or changed evidence alone is not proof of a fix. This is narrower than the future remediation lifecycle.
- Preserve raw request/response or timing/baseline evidence, target identity, artifact/reproduction provenance and state transitions. AI may triage/summarize only; human review does not turn ambiguity into deterministic proof.
- Coverage discloses skipped, failed, unrequested, inaccessible and unsupported work from persisted records. A heuristic confidence number must not imply measured recall, endpoint completeness or certainty.
- Prove audit/evidence behavior on success, refusal, cancellation, timeout, interruption, recovery and audit-write failure. Document remaining integrity/trust-anchor limits.

**Exit:** controlled workflows do not silently dispatch unrelated work, bypass authorization, fabricate success/verification or omit material coverage/evidence gaps.

### P2 — Shared services and Engine v2 migration

- Use one versioned domain/service boundary for missions, plans, tasks/attempts, approvals, progress, findings, evidence, coverage, verification, reports and errors; CLI/API/web/headless are clients.
- Preserve existing ToolRunner, parsers, store compatibility and safe transport behavior behind façades. The worker/Automator/sequential AI executor are still live; remove them only after caller and persisted-state migration, parity, no-bypass and rollback evidence.
- Preserve existing mission-wide rate, cost, deadline and concurrency controls and durable plan cancellation/stop intent, already represented in `workflow_cmd.py`, `Core`, storage and the V2 HTTP API. Verify unaccepted resource-accounting, provider-effect recovery and multi-client cases against exact requirements; never describe the entire category as absent or replay uncertain effects.
- Retain tested atomic claims, worker leases, conservative crash/restart reconciliation, durable progress and audit/outbox behavior in the bounded E5 V2 service. Complete still-open production chaos, independent audit/witness, real-provider external effects, legacy execution migration and operator recovery cases. Do not promise exactly-once external side effects.
- Replace fixed Automator branches with evidence/capability-driven follow-ups only after equivalent behavior is tested. Feed AI proposals through the same plan/policy/approval services. Use a versioned structured proposal contract that cites persisted source records, distinguishes observation from inference, states uncertainty and requests a typed action; reject and audit malformed, stale or out-of-scope proposals. Provider/model routing may consider task capability, complexity and configured resource policy, but never grants permission or bypasses approval. No second scheduler or execution authority.
- Define common versioned provenance, capability-report and onboarding/readiness-state models for existing-portfolio reconciliation before adding candidate automation. Reconcile catalog-only, adapter-only, import-only and session integrations; use bounded read-only discovery/extraction and deterministic gap/compatibility analysis in P0/P2, as P0/P2 implementation requirements. Manifests describe actual target/protocol/platform/auth/input/output, dependency, impact/permission, timeout/cancellation, readiness, parser/evidence and reconciliation support. Registration never authorizes execution.
- The initial provider bridge is constrained to an allowlist and catalog defaults, with no dynamic task inputs; its manifest readiness is `registered`. Do not advertise all providers as generally safe or fully verified.

**Exit:** a supported job can be created, authorized, observed, cancelled and recovered through shared services independently of a browser, with audit and coverage intact.

### P3 — Setup, readiness and headless deployment

- Maintain the schema-validated dependency manifest and deterministic environment/readiness evaluator. Missing optional dependencies degrade only dependent capabilities. Distinguish presence, version verification, functional smoke-test evidence and actual runtime readiness.
- Keep Core/Standard/Full/Custom preview read-only. Use exact-plan approvals and separate system/elevation consent for curated OS tools. No commands copied from AI/tool output, silent elevation or arbitrary installer execution.
- Verify clean and partial installs, optional extras, wheel/sdist resources, venv/no-admin behavior, upgrade, offline/manual fallback, PATH conflicts, missing assets, wrong versions, partial changes, cancellation, interruption, restart and audit failures. Disclose that completed package changes are not generally rolled back.
- Curated apt support is restricted to recognized Debian/Ubuntu/Kali combinations; Homebrew is the supported curated macOS path. Treat native Windows and WSL as distinct environments with separate support/test records. Native Windows package-manager installation stays manual until separately implemented/accepted. Setup-preview smoke is not full platform acceptance.
- Make first-run, doctor, administration, job/campaign/status and approval workflows usable without desktop/TUI/browser. Test foreground first, then advertised daemon/systemd/Docker modes, health/readiness, secrets/auth/TLS/reverse proxy, restricted permissions, persistent volumes, resource limits and backup/restore.
- Consolidate installation/readiness operations onto the durable lifecycle rather than assuming operation files/process-local workers guarantee every restart/multi-process case.

**Exit:** a clean supported host installs a truthful profile, runs headlessly and retains/reconciles supported jobs/approvals/evidence across disconnects and restarts; unsupported combinations are explicit.

### P4 — Supplied UI integration and acceptance

- Use the 22 current production routes/templates and named supplied designs. The baseline package contained 32 HTML and 32 PNG files. Cleanup removes five exact loose copies of each type, leaving 27 HTML and 27 PNG named inputs including distinct alternatives; counts are not accepted product workflows.
- Complete one page/workflow at a time against real service contracts. Every visible control must be recorded as real, hidden or disabled with its endpoint, permission, loading/empty/error/progress/cancel/reconnect behavior and test. A passing route is not acceptance of all its controls.
- In the supplied Run & Orchestration and AI Gate workflows, present only state persisted by shared services: plan/task/attempt status and dependencies where available, ready or blocked work and its recorded reason, approval/recovery holds, and AI proposal rationale linked to its cited source records. Keep suggestions distinct from tool observations, validated findings and completed work. Do not infer state from agent prose or add a second graph/store; preserve the supplied designs and map every exposed control to an accepted service contract.
- Account for dashboard, scope, run, findings, report, reports, history, diagnostics, evidence, AI, retest, chains, adapters, settings, audit, monitoring, BAS, bounty, compliance, PTaaS, threat intelligence and approvals. Pages may present supported subsets; future capabilities stay inaccessible.
- Run visual regression against approved supplied references on supported desktop targets, keyboard/focus/non-color/screen-reader acceptance, and CLI/API/UI service parity or documented deliberate differences.
- Resolve external Tailwind/font/icon/image dependencies and verify the supported deployment/offline policy without altering the supplied design. Current CDN-dependent pages do not prove air-gap readiness.
- Keep the **already corrected** desktop `embed.URL` pointing to `/ui-v2` (`src/whaxon/interfaces/gui/embed.py`) and preserve regression tests; complete independent desktop deployment/visual acceptance. Preserve old UI templates/CSS/JS/screenshots and the legacy audit unchanged; reference-only retirement and public route deprecation need compatibility evidence.
- Distinct `_forensics_hardened` and `_v0.11.16` source variants require a canonical mapping/difference review. Do not delete them because their names look old. Exact loose duplicates are a different disposition.

**Exit:** every exposed page/control has real authorized behavior; unsupported features remain inaccessible; design, accessibility, parity and deployment acceptance pass on the candidate.

### P5 — Solo v1.0 proof and release

One operator must complete an authorized controlled-lab chain: scope/recon → enumeration → discovery → supported initial access where in scope → independent validation → findings/evidence → honest coverage/report → remediation retest. Declare which stages/targets/transports were exercised and which were not. Demonstrate reproducibility and false-positive handling against known ground truth; never generalize a clean lab result to all targets.

Complete V2 providers and parity for every applicable catalog, session, validator, report and retest capability. Business-logic, browser and AI-system testing remain active; implement the relevant workflow where the assessment target exposes that surface and report an explicit evidence-backed not-applicable result otherwise.

Close all §38 gates. Capture current reports, inspect HTML/PDF/Markdown/JSON behavior and evidence/redaction differences, then refresh state/operator docs and version/tag/build/publication evidence. Launch activity and commercial claims follow acceptance. Team, enterprise, bounty and platform breadth remain active requirements and release blockers until implemented and verified.

## 3. Expansion after the solo foundation

### P6 — Programme policy, bounty and bounded campaigns

See [Bug bounty next steps](#bug-bounty-next-steps) for the deduplicated P6 backlog and shared-platform reuse map.

Retain the detailed [bounty design](docs/bounty-addon.md) and original §§26, 45–46 as requirement sources, subordinate to this order:

1. Source-backed programme ingestion and policy versioning, uncertainty, review/activation, dual programme+host gates, staleness/change suspension and audit. Import or URL availability never authorizes testing.
2. Controlled-lab plan/execution with separate customer/bounty policy/state, exact permission envelope, expiry, rate/concurrency/request/cost limits and emergency stop.
3. Provenance-preserving asset graph and monitoring; proposals never expand scope automatically.
4. Independent verification, evidence vault/reproduction, correlation and attack-path analysis.
5. Programme knowledge, measured prioritization and differential sessions/invariant/workflow inference. Managed-browser capture and identities use explicit authorization and deterministic boundaries.
6. Platform-specific report drafts, redaction, integrations and isolated multi-programme orchestration. Disclosure/submission requires separate explicit approval.

Manual/guided/supervised/autonomous modes share one controller. Routine activated in-envelope actions need no repetitive confirmation; scope ambiguity/expansion, increased limits, intrusive/destructive tests, sensitive-data access, identities/accounts, third-party testing, disclosure and paid actions pause for approval. Defend ingestion against prompt injection, SSRF, unsafe redirects/DNS, size/time/content limits and untrusted downloads. Do not assume third-party API/terms access.

### P7 — Multi-target, subnets and measurement

After P4/P5 acceptance, support domain/IP/URL/CIDR/mixed inputs with canonical assets, explicit authorization/provenance and exclusions; no discovery-driven scope expansion. Bound fan-out/per-target budgets and concurrency, isolate failures, preserve cancellation/recovery, deduplicate without losing per-asset evidence, and report partial/non-tested outcomes. Network discovery and transport/pivot behavior require separate accepted lab coverage.

Build a sourced competitor capability matrix and reproducible seeded-lab benchmark: ground truth, false positives/negatives, coverage, time/resource/cost, evidence quality, installability, usability and retest outcomes. Retain version/date/environment and uncertainty. Feature counts and vendor claims are not superiority evidence. Keep this work after the supplied UI/solo gate.

### P8 — Selective tools, Metasploit, remediation and business platform

| Direction | Retained scope and admission rule |
|---|---|
| Tool intelligence/onboarding | [Detailed design](docs/APPLICATION_ARCHITECTURE_MASTER.md): source-backed capability/gap/risk report, bounded read-only introspection, overlap/license/maintenance/platform assessment, proposed→researched→assessed→approved→integrated→validated→enabled/deprecated lifecycle; no auto-install/enable/plugin execution; monitoring reports deltas only |
| Tool portfolio | Evaluate unique capability and measurable value; reconcile catalog/adapters/providers before adding breadth. Keep CLI-native tools native; adopt structured harness/verification/discovery methodology on touch; GUI/Burp control is a separate integration. No 120-tool quota or old hour estimates |
| Recon/API/cloud/code | Preserve provenance/scope for recon; design authenticated API/OpenAPI contracts and typed cloud-SDK/account/region/IAM scope; distinguish source/SARIF, container/dependency/SBOM, Kubernetes and secrets inputs. Prefer supported unique providers over overlapping frameworks; maintenance substitutions require current evidence |
| Metasploit/Armitage | [Detailed design](docs/APPLICATION_ARCHITECTURE_MASTER.md): full module metadata/search/options/payload/compatibility/job/session/route/pivot coverage and collaborative-workbench patterns inside the supplied UI, through the same Engine v2 services; individual operations require scope, impact/privilege, approval, timeout, cleanup and lab acceptance. Existing RPC support is not full integration |
| Remediation | [Approved detailed addendum](#competitor-remediation-roadmap): native/imported finding normalization → root cause/context → reviewable patch → isolated validation → separately authorized application → rollback/recovery → original-check retest and before/after evidence. Current `core/remediation.py` is dependency remediation planning, not this vulnerability patch engine |
| AI/business-logic/AIRT | Provider-neutral proposal interface; budgets/backoff/resume/escalation/dry-run and confidential-data policy; differential sessions, workflow/invariant checks and AI-surface adapters only with evidence and demand. No fixed free-tier/pricing/privacy assumptions from historical notes |
| Small teams/MCP | Shared workspaces, delegated roles/approvals, graph, retrieval and separate multi-agent roles after stable services and demonstrated demand. MCP metadata never grants permission; no mandatory new runtime dependency |
| Company/platform | Tenant/RBAC/SSO isolation, engagement lifecycle, collaboration, HA/observability, deployment/secrets/upgrade, billing/support only after validated customer need; preserve actor/tenant seams without pretending enterprise exists |
| Business capabilities | PTaaS, broader remediation lifecycle, ASM, report versioning/templates/redaction, compliance mapping, threat intelligence, training, CSPM/CIEM, SIEM/ticketing/CI/CD/webhooks/SDK, internationalization, offline bundles and responsive/PWA client remain active implementation work. BAS/AEV needs its own bounded scope and evidence. Mobile client support does not mean mobile application pentesting |
| Research | Fact-Intent Graph, hints/RAG/governed replanning, app-to-backend chains and full proof-driven remediation are post-foundation hypotheses. KILN, Aletheia, SYBIL and other portfolio projects are separate products, not WHAXON dependencies or release tasks |

Each addition needs source/license/version/platform, overlap/replacement, permissions/impact, parser/evidence, install/readiness, timeout/cancellation/recovery and test/rollback decisions. Discovery/research is not approval to install or execute. Credential access, poisoning, C2 and post-exploitation are separate high-impact capability classes, never ordinary unattended scanners.

## 4. Exclusions and retirement boundaries

**Owner-confirmed product boundary (2026-12-14):** Wireless/SDR/hardware, digital forensics and mobile-app testing are outside WHAXON's product scope and are retired from implementation requirements. Reverse engineering and malware analysis are restricted to offline static binary capability triage directly supporting WHAXON's assessment and evidence workflows; they do not imply a general reverse-engineering suite, malware detonation lab, C2, unpacking, credential extraction or post-exploitation. The selected narrow provider is Mandiant capa, subject to the artifact-evidence and exact-approval contract in [the tool selection and scope decisions](docs/TOOL_SELECTION_AND_SCOPE_DECISIONS.md). This portfolio review recommends against native social-engineering campaign delivery and honeypot deployment because they are separate campaign/monitoring products rather than WHAXON's authorized assessment workflow; retain them as unselected until a distinct product need is confirmed, with customer-authorized imported evidence handled through generic evidence ingestion. Commercial scanner support is vendor-neutral structured-result import (SARIF first), not a catalog of vendor-specific execution adapters. Protocol attack tooling remains limited to the existing, explicitly authorized Nemesis packet-probe capability and its qualification work. Other selected integrations and their implementation states are defined in the linked decision record. All retained execution continues through deterministic plans, scoped authorization, exact approval, isolation, bounded execution, cancellation and tamper-evident evidence.

Safe removal is distinct from product retirement. The [disposition register](docs/PROJECT_GOVERNANCE_MASTER.md) identifies exact duplicate/no-consumer candidates, dependency-bound removals, retained evidence/design/legal resources and migration gates. Cleanup removes only verified loose copies and superseded non-runtime artifacts; named design originals, runtime code, evidence and branch refs remain intact.

## 38. Solo v1.0 release acceptance — OPEN

This section retains the established release-gate number so references to §38 remain meaningful. Every item requires exact-candidate evidence; prior implementation markers or green CI alone do not close it. The candidate evidence below is historical; current operating status and release qualification are maintained in the current gate ledger.

> **Current main evidence — 2026-11-21:** PR #226's tested source head `65cae35059934a6032cb250bca3752152c88d918` passed CI [44833852913](https://github.com/andreipath26/WHAXON-AI-Forensics/actions/runs/44833852913) (20/20 jobs), README freeze [44833852900](https://github.com/andreipath26/WHAXON-AI-Forensics/actions/runs/44833852900), and dashboard acceptance [44833853031](https://github.com/andreipath26/WHAXON-AI-Forensics/actions/runs/44833853031), then merged to main as `f32ce0913d460f046f6d984ec54a1f7f5d775409`. The merge tree is identical to the tested PR tree; no separate main-commit check run is recorded yet. This is engineering evidence, not exact release-candidate qualification. G10 remains **HOLD — NOT READY TO DEPLOY** until implementation and qualification are complete.

| Gate | Required evidence | Baseline state |
|---|---|---|

> **Historical G10 implementation checkpoint (2026-11-06; superseded as operating status):** The [release decision record](docs/ENGINE_V2_G10_RELEASE_DECISION.md) then stated **HOLD — NOT READY TO DEPLOY** because full-scope V2 implementation and integration work was incomplete. External qualification follows completion of the V2 engine, V2 UI, and all remaining roadmap implementation, with internal checks throughout.


| G01 Capability/workflow crosswalk | All advertised CLI/API/UI/tool/transport/deployment surfaces, source/tests, supported limits and complete controlled-lab chain | Bounded V2 crosswalk/lab acceptance is recorded at exact head `90e099f` / CI #2194 (14/14). Current main additionally contains `docs/ENGINE_V2_G01_CLI_MODE_INVENTORY.csv` and its AST guard; exhaustive V1 caller inventory and real authorized-target evidence remain OPEN |
| G02 Authorization/execution | No unrelated initialization dispatch; fail-closed target/scope/auth/approval, session/pivot/DNS/redirect/follow-up boundaries, ownership races and cancellation/descendants | Bounded V2 authorization/execution acceptance is recorded at `7c166e7`; exact head `ca8d98a` / CI #2204 passed 14/14, including `/api/run` bypass and redirect authorization regressions; remaining G03–G10/release gates OPEN |
| G03 Independent validation/retest | Supported replay/SQL/XSS/timing/observation paths; candidate/inconclusive never promoted by AI/UI; eligible retest and conservative outcomes with reasons | Bounded acceptance is recorded at PR #137 merge `fd8e2db`; exact head `c98b99d` / CI #2214 passed 14/14; unsupported methods/kinds stay candidate, timing alone is not proof, and missing replay does not prove a fix |
| G04 Evidence, coverage and reports | Reproducible raw proof/provenance, honest skipped/failed/unrequested disclosures, redaction/format review, timestamped audit IDs/digests, export/integrity verification, explicit trust anchor/limits and audit failure/crash/recovery behavior | Bounded report/coverage acceptance is recorded at PR #138. PR #142 established the client-facing engagement HTML/PDF baseline; PR #144 then expanded the engagement and per-job reports at `edb427b` / exact head `28543e3`; CI run `42249696631` passed 20/20. Markdown, HTML and PDF regression coverage includes evidence, remediation, coverage, provenance, empty states and escaping. Unsigned digests, external audit anchoring, production custody and broader recovery remain OPEN |
| G05 Shared durable lifecycle | CLI/API/web/headless service parity; persisted jobs/approvals/progress; budgets, cancellation, restart/reconciliation and no unsafe replay | Bounded acceptance is recorded at exact head `53d3535` / CI #2227 passed 14/14; shared CLI/API persistence, approvals, budgets, cancellation, reconciliation and uncertain-attempt no-replay covered. Generic provider-effect uncertainty/no-replay and manual reconciliation also have focused internal tests; in-scope legacy migration, supported-client parity, provider-specific outcome verification and production recovery remain OPEN |
| G06 Supplied UI | Complete every roadmap UI workflow and wire visible controls to real V2 services; keep unsupported actions truthful and inaccessible | Implementation remains in progress. The 22 routes and browser suites are present, but per-control behavior and integration are not complete. Continue implementation and internal browser/API checks. Complete external visual approval, manual accessibility/security review, and deployment/rollback qualification after the full-scope V2 implementation is ready |
| G07 Installation/deployment | Clean wheel/sdist/core/extras install and upgrade; catalog/payload resources; safe doctor/setup; supported platform/service modes, offline/partial failure, secrets, backup/restore and restart tests | Bounded setup/staging acceptance is recorded at exact head `53d3535` / CI #2227 passed 14/14, including approved installer behavior, platform setup and staging/restart/offline-restore lanes. PR #141 added the initial same-version upgrade preservation smoke (`d8ed413`, head `8132269`, CI #2266 passed 14/14). PR #143 expanded this to 0.11.14 → candidate 0.11.16 and same-version 0.11.16 reinstall on Python 3.11–3.13; exact head `b54957a` / CI #2283 (`42232819920`) passed 22/22, merge `78470c8`. It preserves catalog, scope, legacy jobs and V2 mission storage. Snapshot restore now detects mutation during copy; injected snapshot/restore interruptions leave no partial destination. Broader release-history compatibility, package-install rollback, production security and whole-system disaster recovery remain OPEN |
| G08 Candidate CI | Required Python 3.11–3.13 tests/static/build, browser and supported-platform checks green on exact release candidate; skips/limitations recorded | Bounded acceptance is recorded at PR #139 / exact head `35cf928` / CI #2239 (14/14). Current `main` exact-head CI run `42253317306` also passed; no V2 release-candidate identity exists |
| G09 Release identity | Matching intended version/tag/commit, successful release workflow and verified expected index publication | Release-safety acceptance is bounded at PR #140 / CI #2249 (14/14). No V2 release tag, publication or GitHub Release exists; full G09 remains OPEN |
| G10 Documentation and decision | Keep implementation state, capability/control/UI records, known limits, candidate evidence, and final release decision accurate | **Qualification work remains open** while agreed implementation remains incomplete. Once implementation and internal checks are complete, perform the required external qualification, establish V2 release identity/publication, then record the final go/no-go decision. No unverified “operator direction” is assumed |

Any unmet correctness, safety, user-visible workflow, report-honesty or installability requirement blocks a readiness claim. Every unimplemented requirement remains an open blocker. Do not remove requested work from scope by changing status labels. After acceptance: controlled dogfooding and reproducible report examples, then launch material and publication. Patch/minor versions reflect actual change scope; bumping to 1.0 is a release decision, not a document revision.

## 49. Engine architecture authority and specification boundaries

Keep [Engine v2 architecture/crosswalk](docs/ENGINE_V2_MASTER.md) as the detailed architecture source, subordinate to this trajectory. E0 inventory is historical; E1 guards, E2 contracts, E3 scheduler primitives and initial E4 providers exist. E1 acceptance, durable mission-wide guarantees, broad E4 reconciliation, E5 shared lifecycle and E6 product/UI acceptance remain open. E7 autonomy, E8 multi-target and E9 expansion are active requirements under P6–P8 and proceed according to their technical dependencies.

Required contracts remain Mission/AuthorizationContext/Plan/Task/TaskAttempt/CapabilityManifest/ProviderRegistration/PolicyDecision/Approval/BudgetLedger/ExecutionContext/Observation/Finding/VerificationRun/EvidenceArtifact/AuditEvent/ReadinessSnapshot, delivered only where implemented and tested. Local process, session, API, browser, cloud SDK and local analysis are separate execution kinds—not automatically supported transports. No manifest, AI agent, plugin or browser becomes a second authority.

## 50. Previous-roadmap reconciliation and retained scope

The complete pre-rewrite text is retained in [Git at the inspected baseline](https://github.com/andreipath26/WHAXON-AI-Forensics/blob/6fa1fa5f9bcff9b7afffb87ca908b0f78562fa3b/WHAXON%20ROAD%20MAP%20-%20WHATS%20NEXT%20-%20FULL%20SCOPE.md). No duplicate 296 KB archive is added to the working tree. Its detailed requirements remain reference material where not superseded below; its priorities, estimates, current-state assertions and implementation instructions are superseded by this file. All detailed scope remains active implementation work until implemented and verified. Dependency ordering controls execution sequencing; it does not defer a roadmap phase or requirement.

| Previous section(s) | Disposition and destination |
|---|---|
| Foundations, §0, engineering rule | Consolidated into §0 and P0–P8; five principles and dependency-driven work retained |
| §§1–4 | Completed phase/migration/small-fix history → baseline/changelog; no rebuild queue |
| §§5–6, 10 | Revalidate medium/large/AI gaps against source; correctness/durable bounds → P1/P2, broader AI/objectives/streaming → P8 |
| §§7, 39 | Tool candidates/substitutions and harness requirements → P2 portfolio reconciliation/P8 admission; quotas, old totals and fixed estimates retired |
| §§8–9 | Cloud and platform scope → P3 supported-platform acceptance/P8 typed expansion; old Kali-only assumptions superseded |
| §§11–12 | Obsolete time/version schedules retired; evidence-based gates replace session forecasts |
| §§13–16 | Exclusions/invariants → §0/§4; companion index → docs index; MCP/competitor/vendor references are research, not dependencies or facts to repeat without rechecking |
| §§17–18 | Solo validation → P1; team/MCP/enterprise → P8. Old “solo complete” and MCP-first priorities superseded |
| §19 | Supplied UI integration → P4. Old redesign alternatives/effort proposals retired; legacy designs preserved |
| §20 and remediation addendum | Narrow existing retest/report correctness → P1/P5; full business/remediation platform → P8; old PTaaS-urgent priority retired |
| §§21–22, 25 | Report fixes/session diaries/PR plans → historical Git/changelog; current report acceptance → P1/P5/G04 |
| §§23–24 | Adversarial evidence/scope/prompt-injection concerns → P1/P2/P6; speculative triage/research → P8, not new implemented capabilities |
| §26 | Programme policy/ingestion/browser/differential analysis/reporting → P6 and detailed bounty design; partial primitives remain implemented, full subsystem not implemented |
| §§27–31 | No numbered sections existed in the baseline; no scope inferred |
| §32 | Solo chain → P5; validation/coverage/retest → P1; business logic/browser/AIRT active implementation → P6/P8. Three-tab/UI restructure and fixed six-tool quota are not grounds for omitting functionality |
| §33 | Trust Layer → P1; reproduction/evidence/coverage → G03/G04; local/privacy constraints → P3/P8. No simplistic response-change=fixed or universal confidence claim |
| §34 | Solo foundation/launch/versioning → P5/§38; stale remaining-session estimates and earlier sequencing retired |
| §35 | Portfolio R&D, adversary archives and portfolio product integrations remain active roadmap requirements; complete their WHAXON integration under the shared scope, approval, isolation and evidence controls |
| §36 | Existing passive recon → baseline/P5; bounded enrichment and new data providers → P8 |
| §37 | Graph/hints/governance/A2B/full remediation hypotheses → P8 |
| §38 | Preserved and consolidated as G01–G10 above |
| §§40–41, 47 | Dependency manifest/doctor/setup/readiness/four existing UI states → P3/P4; old provisional module layouts and branch-only status snapshots superseded by actual source |
| §§42–44 | Multi-target and measured competition → P7; both are active implementation requirements and remain in the completion denominator |
| §§45–46 | Bounty phases/campaign autonomy/transport and evidence requirements → P6; older unconditional approval or no-autonomy statements superseded by exact activated envelope |
| §48 | Full capability inventory → P0/G01; shared headless/deployment/transport acceptance → P2/P3/§38 |
| §§49–50 | Engine specification → §49/P2; E0 findings are historical and must not reopen already-fixed defects |
| §51 | Full Metasploit/Armitage integration → P8 and its detailed design; current RPC/session primitives retained |
| §52 | Existing-portfolio audit, provenance/report/readiness contracts and bounded discovery/gap analysis → P0/P2; broader candidate onboarding/upstream monitoring → P8 and its detailed design. No competing manifest/scheduler or automatic upstream changes |

When a historical requirement is ambiguous or conflicts with a later approved decision, record a decision at the affected gate before implementation. Do not silently drop scope, treat historical prose as current evidence, or restart obsolete plans.


### Bug bounty next steps

Status: proposed implementation backlog, not release acceptance. The bounty module and Engine V2 are active/deployed per owner confirmation. Existing source at `bd57d283ea796c3907d42c22dfa52bc02838d2dc` is the comparison baseline, not a claim about the deployed SHA. Preserve current work; do not treat the old DRAFT in [bounty design](docs/bounty-addon.md) as current operating status.

**Execution order:** (1) shared intake safety, provenance, redaction and export gates; (2) reliable comparison and coverage of existing evidence; (3) offline workflow review and remediation evidence; (4) operator UX and handoff; (5) isolated team operations and enterprise connectors. Start with B10, B13, B20, B35, A18 and A41–45 alongside the evidence contract. Add bounty UI on the same contract, not separate parsing or redaction logic. Use the existing [Engine V2 architecture](docs/ENGINE_V2_MASTER.md), [evidence/reporting master](docs/EVIDENCE_AND_REPORTING_MASTER.md) and [UI crosswalk](docs/V2_UI_MANDATORY_CROSSWALK.md). New IDs trace proposals, not completed features or replacement G/D gates.

**Boundary:** Planned comparison and regression use supplied or synthetic records, plus results from existing developer-owned application tests. Recommendations do not authorize any live action. The proposals to expose active replay, generate executable exploit reproductions, automate credential or identity swaps, probe alternative requests, or distribute intentionally exploitable practice targets are not implementation items here. Their original numbers remain traceable below, with the corresponding evidence-review or defensive alternative. Imported scope text, heuristic labels, successful HTTP status, equal hashes, a ticket closure and a generated report do not prove authorization, verified exploitation, a fix, portal submission, or payment.

#### B — Original 50-item backlog

| ID | Next step |
|---|---|
| B01 | Compare supplied baseline and observed variants by status, selected headers, body size, schema and declared business fields. Preserve raw fingerprint as metadata, not the verdict. |
| B02 | Extend the existing volatile-field cleanup into the primary comparison; version per-context ignored fields, keep ignored-path visibility, and ensure configured masking never erases a business field silently. |
| B03 | Add a precondition-evidence classification for recorded traces; require an explicit rule and trace coverage, otherwise classify unknown. |
| B04 | Compare captured resources using explicit owner/tenant evidence and typed IDs. Keep uncertain matching unresolved; similarities, names and response hashes alone cannot establish identity or ownership. |
| B05 | Export a sanitized, non-executable request/response evidence excerpt, field differences and source references. Do not generate executable exploit reproductions. |
| B06 | Review saved pairs and recorded invariant results from CLI and web. Do not expose active cross-principal replay. |
| B07 | Link a new approved evidence snapshot or normal application regression result to the original finding and patch; record fixed, still present, partial or inconclusive with reviewer and reason. No target replay from the bounty module. |
| B08 | Record reviewed false positives and intended behaviors by scope and revision, with rationale and expiry. Make suppressed counts and reasons visible; reopen on changed evidence. |
| B09 | Tag out-of-scope, excluded and low-signal observations; retain a reviewable count and reason without silently treating unreviewed traffic as harmless. |
| B10 | Record evidence quality by dimension: identity attribution, resource binding, original-vs-excerpt coverage, body availability and rule provenance. Keep medium/low evidence from masquerading as verified. |
| B11 | Assess the existing Burp adapter for evidence compatibility; add recorded Burp XML/history input through the same normalization contract, with fixtures for missing fields and duplicates. |
| B12 | Add bounded offline adapters for documented Caido, mitmproxy and browser exports; preserve capture provenance and operator-provided role labels. No bridge that sends requests. |
| B13 | Tag or drop captures outside reviewed scope before pair storage; prefer explicit exclusions and flag ambiguous or unsupported scope. Report what was excluded. |
| B14 | Show whether evidence contained authentication metadata; store presence/labels, not live token values. No recoverable credentials in evidence. |
| B15 | Build an ordered timeline from imported artifacts with checkpoints, missing segments and source links. No automated interaction to generate the sequence. |
| B16 | Surface partial, unavailable, oversized and binary evidence states. Reference a governed original only when it was intentionally retained, never silently expand collection. |
| B17 | Add side-by-side inspection of redacted observations with accessible highlights, source links and explicit omitted/truncated states. |
| B18 | Separate recorded-evidence tooling from inactive browser controls; remove mock action states and avoid implying live capture or replay is hooked up. |
| B19 | Add fixture-backed HackerOne and Bugcrowd policy parsers for reviewed scope and reward records; preserve unmapped fields and keep drafts unapproved. |
| B20 | Apply identical conservative imports in CLI and web; separate parse, review, persistence and activation. Test that a parser cannot grant permission. |
| B21 | Make policy lifecycle explicit per operation. Inactive records may be reviewed offline with a conspicuous label, never used to bypass live authorization. |
| B22 | Use typed host/subdomain, port, path, method and exclusion checks for recorded evidence eligibility and shared restrictive policy validation; ambiguous matches fail closed. |
| B23 | Consolidate policy limit field meanings and enforce tighter caps in existing authorized services; fail closed for absent or invalid limits. No new dispatch or replay surface. |
| B24 | In already authorized services, halt on configured throttle or denial signals, alert the operator, and require review before resumption; do not work around defenses. Also expose recorded denial reasons offline. |
| B25 | Keep payout tier, estimate confidence, manually reviewed systemic decay and verified actual award separate, with source date and unsupported cases. |
| B26 | Review dated policy revisions side by side; alert on narrowed scope, new exclusions or other material restrictions, and block affected existing approvals until re-reviewed. |
| B27 | Connect the stored graph/graph-comparison evidence to a visual and text-accessible view; link each anomaly to the captured record. |
| B28 | Supply declarative, offline invariant examples over synthetic or explicitly supplied responses. Keep them about expected application rules, not exploit enactment. |
| B29 | Add a true no-network validation mode for invariant schema, expressions, variable bindings and recorded responses. Missing records cannot cause network fallback. |
| B30 | Show which expected value or predicate differed from which redacted observation; preserve step provenance and report missing values. |
| B31 | Compare graphs derived from supplied role-labeled evidence. Show incomplete coverage separately from unexpected differences. |
| B32 | Support multiple recorded roles and a declared role/access matrix. Keep identity assertion and confidence visible; no automatic role switching. |
| B33 | Expose reviewed multi-finding narrative exports in CLI and web. Keep individual evidence and verdicts; grouping does not prove a causal chain. |
| B34 | Add versioned platform-specific field profiles and checklist validation for drafts; distinguish layout assistance from verified portal acceptance. |
| B35 | Block outward export when redaction cannot be verified; cover structured evidence, metadata and errors. Surface blocked reasons without repeating the secret. |
| B36 | Reuse shared audit integrity and independently retained checkpoints where available. Hash chains alone do not prove omission resistance; document verification limits. |
| B37 | Give explainable local duplicate suggestions using normalized endpoint/issue context and evidence references; retain reviewer control and distinguish local matches from portal duplicates. |
| B38 | Produce a sanitized, human-reviewed issue brief for Markdown and supported trackers; refer to evidence and remediation rather than export executable exploit steps or secrets. |
| B39 | Snapshot evidence and draft revisions at export, and record the precise revision and verifier context without claiming remote receipt. |
| B40 | Use separate states for observed, candidate, independently supported, draft/exported, externally submitted, and paid. Remote claims require distinct verification. |
| B41 | Allow opt-in prose cleanup and evidence-gap review on authorized, pre-redacted text. No offensive hypothesis generation, model-driven validation or actions, and no new finding claims. |
| B42 | Treat capture content and program text as untrusted. Keep instruction/data separation, allowlisted output fields and no model access to action tools in this workflow. |
| B43 | Offer a one-command offline demo using synthetic captures and draft reports, with no vulnerable service or target traffic. |
| B44 | Filter and batch local review by program, asset, severity, classification and status while retaining provenance and auditability. |
| B45 | Show supported inputs and offline examples in help; distinguish missing data, invalid policy, ambiguous scope and failed verification. |
| B46 | Add explicit, visible program/workspace selection across clients. Conceal other tenants' paths, caches and data from current context. |
| B47 | Emit structured, masked events for findings under review, overrides and reviewed remediation changes. No event handler launches testing. |
| B48 | Run deterministic offline fixtures and import developer-owned app regression results in CI. Separate project CI pass from vulnerability verification. |
| B49 | Add positive and negative parser, graph, redaction, policy and regression cases at each milestone; use synthetic and sanitized fixtures. |
| B50 | Publish which features are deployed per owner, wired, library-only, fixture-tested, planned or otherwise unverified. Keep evidence date and interface next to each claim. |

#### R — Research-derived refinements

The research notes sharpen existing items rather than adding parallel engines: ground claims in recorded evidence; look at prerequisite coverage across a trace, not just adjacent transitions; and publish a reviewed closure trail. Named research and products supplied in the proposal are leads, not verified performance or regulatory claims. Compliance-oriented evidence is not legal attestation. Defensive references: [OWASP logging guidance](https://cheatsheetseries.owasp.org/cheatsheets/Logging_Cheat_Sheet.html) and [HTTP 429 semantics](https://www.rfc-editor.org/rfc/rfc6585#section-4).

| ID | Refinement and owner item |
|---|---|
| R01 | B04/B10: distinguish observed object identity from operator-asserted or independently supported ownership. Require explicit provenance; public pages, ambiguous matches and empty bodies do not prove object access. |
| R02 | B01/B32/A02: show a coverage view of methods and encodings **already present** in supplied records; distinguish “not observed” from denied. No generation of variant probes, live coverage runs or identity swaps. |
| R03 | B03/B15/B27: review declared prerequisites and artifact presence across the full trace; if the recording began late or ended early, preserve uncertainty. |
| R04 | B01/B02: deterministic semantic JSON comparison with configurable volatile fields and preserved source references. Compare representation and coverage before interpreting any delta. |
| R05 | B35/B42: one fail-closed redaction verifier across all portal and issue exports, including nested fields and rendered metadata; no secret values in quarantine reasons. |
| R06 | B05/B33/B38: portable minimal evidence pack containing sanitized excerpts, recorded steps, comparison and provenance. No executable PoC or replay package. |
| R07 | B07/B39: tie fix verdicts to a build or change and independently supplied regression results; store an inconclusive outcome if context differs or evidence is incomplete. |
| R08 | B11/B12: share normalized adapters for recorded proxy exports and preserve original source locator, field completeness and unsupported-format status. |
| R09 | B23/B24: stop existing operations on restrictive guardrail triggers and record the reason; no adaptive attempts to get traffic through. |
| R10 | B40/B50: use a consistent evidence-status vocabulary across CLI, API and web and make remote receipt distinct from local export. |

#### A — API, interoperability, teamwork and resilience

| ID | Next step |
|---|---|
| A01 | Match captured operations to operator-supplied OpenAPI templates and GraphQL schemas; show version, match certainty and unmatched items. No generated test requests. |
| A02 | Build a declared access matrix from reviewed policies and supplied role-labeled evidence; show observed allow/deny and unobserved cells without probing endpoints. |
| A03 | Compare recorded JSON fields with declared writable/readable allowlists. Flag discrepancies for developers without generating mutations or retaining sensitive values. |
| A04 | Describe batching, aliases and depth in supplied GraphQL traces and compare them with documented local limits. No bypass detection runs or generated queries. |
| A05 | Present explicitly provided non-secret claim metadata and compare it with developer-declared issuer, audience and expiry policy. No raw bearer-token retention, forgery or token-variant testing. |
| A06 | Review captured CORS and cookie attributes against a declared defensive baseline; preserve ambiguity and do not claim server-side exploitability. |
| A07 | Display timestamp and operation overlap in supplied traces and accept first-party concurrency-test results; do not generate races or send concurrent traffic. |
| A08 | Inventory declared webhook/callback surfaces and index developer-provided evidence for authentication, signature and duplicate-delivery controls. No generated callbacks, SSRF checks or live replay. |
| A09 | Compare observed tenant identifiers with explicit account/workspace metadata, keeping identifiers minimized and the provenance and ambiguity visible. |
| A10 | Reconcile declared endpoint inventory, observed captures and first-party regression records; present untested, excluded and unknown routes separately. |
| A11 | Version OWASP API Top 10/WSTG taxonomy mappings and keep references distinct from verified evidence. |
| A12 | Add validated SARIF for compatible consumers, with stable rule IDs and fingerprints and honest locations; do not invent source file locations for runtime observations. |
| A13 | Use reviewed CWE and contextual CVSS metadata; expose defaults and rationale and keep risk scores separate from evidence strength. |
| A14 | Add authorized scoped tracker synchronization with deduplication, conflict resolution and attribution. A fix event requests evidence/review; it must not automatically dispatch testing. |
| A15 | Forward redacted, schema-versioned events using configured destinations, delivery tracking and least privilege; no raw capture values. |
| A16 | Import Postman, Insomnia and OpenAPI as endpoint inventories. Never execute embedded scripts, collection requests or credential variables on import. |
| A17 | Support operator-selected, sanitized **existing** browser/proxy artifacts via file handoff first; require explicit data selection and recipient, with no interactive target bridge. |
| A18 | Package evidence as a portable archive with an allowlisted manifest, source references, policy revision, content hashes and verification result. A hash is not a truth claim. |
| A19 | Validate submission draft fields against reviewed, dated platform profiles, including Intigriti where supported. No remote submission or unsupported platform claim. |
| A20 | Compare a finding to local known records and exclusions before drafting. Make candidate, suppressed and confirmed duplicate statuses distinct. |
| A21 | Build on shared workspace roles, including reviewer, auditor and read-only access. Attribute every review, override and export. |
| A22 | Track work time, local outcomes, duplicates, estimates and imported confirmed payouts separately. Keep analyst and program data private by default. |
| A23 | Alert on changes between reviewed program snapshots; apply restrictions conservatively and keep change history. No automatic expansion of permissions. |
| A24 | Reuse a tenant-scoped secrets service with encryption, rotation and least privilege. Separate integration secrets from evidence; no live capture credential library or replay credential reuse. |
| A25 | Track agreed remediation deadlines, retest windows and sign-offs against evidence and status changes. |
| A26 | Produce audit summaries with framework control references, evidence limitations and reviewer sign-off; avoid regulatory compliance guarantees. |
| A27 | Verify tenant isolation at APIs, stores, indexing, event delivery and export boundaries, including negative tests against cross-tenant access. |
| A28 | Support retention, archive, deletion and legal-hold policy for sensitive evidence with attributable decisions and restore tests. |
| A29 | Use shared identity/OIDC and scoped, expiring, rotatable automation credentials. Sensitive exports require explicit permissions. |
| A30 | Compose organization policy with engagement policy so children can narrow permissions but not silently lift mandatory controls. |
| A31 | Apply configurable static/noise filters after provenance capture and disclose filtered counts and reasons. Retain recoverable references subject to retention policy. |
| A32 | Guide pairing of stored session artifacts with a preview of coverage, auth presence and principal labels, without extracting reusable credentials. |
| A33 | Share reviewed declarative rule libraries that run offline over supplied records; sign/version them and prohibit network execution or arbitrary code. |
| A34 | Search and filter redacted diff results by recorded response metadata, class, operation, path and sanitized fields. |
| A35 | Copy sanitized Markdown, JSON and non-executable evidence excerpts. No command or raw-request action that would reproduce an exploit. |
| A36 | Add accessible keyboard navigation across local review, approvals and evidence inspection; do not bind a shortcut directly to risky external action. |
| A37 | Add timestamps, tags and human notes to supplied recorded sessions so reviewers can return to the exact observation. |
| A38 | Detect expired credential metadata and request operator reauthentication where appropriate; no automated session-refresh hook for replay or invariant runs. |
| A39 | Provide a deterministic offline synthetic capture pack and static expected outputs; no intentionally exploitable practice service. |
| A40 | Provide stable versioned JSON output, separate diagnostics, and explicit status codes across CLI commands. |
| A41 | Fuzz HAR/program/import boundaries and invariant expression parsing for bounded success or failure; fixtures must not touch the network. |
| A42 | Cap file and decoded sizes, depth, resource use and stored body excerpts; show truncation, skip, cancellation and limit reasons. |
| A43 | Qualify authentication, request-forgery protection, origin and session controls in the web workspace, including non-loopback deployment defaults. |
| A44 | Apply shared scrubbing and access controls before diagnostics, logs, traces and backup snapshots; verify restores do not recreate leaked secrets. |
| A45 | Use atomic policy/pair updates, durable records and tested interrupted-write recovery. Preserve evidence of recovery rather than silently discarding data. |
| A46 | Constrain custom analyzers to read-only artifacts with least privilege, resource limits and no network/credential access by default. |
| A47 | Version policies, pairs, invariant specs and findings; test migrations and rollback with representative data and retain integrity checks. |
| A48 | Export an opt-in, reviewed diagnostic bundle of versions, bounded parser failures and health data without raw evidence, credentials or sensitive topology. |
| A49 | Pin build inputs and make offline fixture/report output reproducible from a declared dataset, schema and config version. No replay-seed engine. |
| A50 | Clearly distinguish review, export and any pre-existing external action. Explain blocked gates; never let a notice substitute for permission or an export safety check. |

#### What WHAXON should reuse across modules

| Shared capability | Reuse in WHAXON core | Leave bounty-specific |
|---|---|---|
| Evidence intake and normalization (B11–17, A01/A16–18/A41–42) | Build on the adapter registry and finding model for bounded parsing, source references, completeness, sanitization and schema/version metadata. Apply to assessment imports, remediation records and incident evidence. | Program-source extraction patterns and bounty capture role labels. |
| Evidence comparison and assurance (B01–04/B07–10/B27–32, R01–04/R07, A02/A09–10) | Share semantic comparisons, uncertainty, source-linked assertions, coverage views and closure status. Connect to existing Trust Layer, Engine V2 review and remediation workflows without giving them a new action path. | Program-specific rules and bounty-oriented classification views. |
| Policy, identity and tenancy (B13/B20–24/B26/B46, A21/A23–24/A27–30/A43) | Share revisions, exclusion-first scope eligibility, authorization review, rate-limit vocabulary, operator attribution, isolation and scoped integration credentials. Reuse existing policy and audit seams before adding stores. | Program onboarding, portal policy parsing and asset/reward conventions. |
| Reports, integrity and handoff (B33–40, A11–15/A18–20/A25–26) | Extend existing evidence/reporting and audit pipelines with shared export validation, versioned bundles, independent integrity verification, finding identity, report revisions and reviewed issue handoff. | Platform forms, submitted/paid status and bounty payout analytics (B25/A22). |
| Operator surfaces and lifecycle events (B17–18/B40/B43–47/B50, A31–37/A40/A48/A50) | Use common inspector, filters, capability indicators, machine-readable output, and masked event/log contracts across web, CLI and TUI. | Bounty pairing and program dashboard language. |
| Defensible engineering and assistance (B41–42/B48–49, A28/A41–49) | Share no-network fixtures, parser budgets, migration/recovery checks, redaction verification, attributable review-only AI and isolated offline analyzers with other WHAXON modules. | Bounty canned examples and program-page fixtures, kept in the module. |

Acceptance for the first batch: identical web/CLI draft defaults; tests proving unreviewed inputs and ambiguous exclusions cannot become active authorization; no network during offline analysis even when records are missing; completeness and adverse-scope markers in comparison results; and the same fail-closed export policy in every client. Add explicit negative fixtures for truncation, mislabeled or ambiguous evidence, malformed input, mixed tenants and outward leakage. Integrate with existing gate owners; do not declare a feature qualified without exact-revision evidence.

---

## Part II — Competitor capability and remediation research (subordinate)

<a id="competitor-remediation-roadmap"></a>

# WHAXON Competitor Capability and Vulnerability Remediation Roadmap Addendum

**Status:** QUEUED — approved product direction; not yet implemented.
**Applies to:** `andreipath26/WHAXON-AI-Forensics`.
**Relationship to the master roadmap:** This addendum expands the remediation lifecycle already described in §20.2 of `WHAXON ROAD MAP - WHATS NEXT - FULL SCOPE.md`. Read it alongside the master roadmap; it does not replace the roadmap, change release gates, or mark any capability DONE.
**Execution constraint:** Respect the master roadmap's UI-first execution gate. Complete and verify the agreed existing UI work before beginning this larger capability implementation. Preserve the approved UI assets/design; do not redesign the UI as part of remediation work.

## 1. Product objective

Make remediation a core WHAXON capability, not merely a report containing generic advice. For vulnerabilities WHAXON discovers—and, by design, supported findings imported from other scanners—WHAXON should be able to:

1. Explain the finding, likely root cause, evidence, affected asset/component, and security/business impact.
2. Recommend a mitigation or corrective action appropriate to the finding and its context.
3. Generate a concrete, reviewable patch whenever sufficient evidence, source/configuration context, and a defensible fix are available.
4. Test the proposed patch in an isolated or otherwise controlled environment.
5. Offer a user-controlled path to apply an approved patch through an authorized workflow.
6. Retest the original finding and record whether the vulnerability is fixed, partially fixed, unresolved, or not verifiable.
7. Preserve a traceable before/after evidence record and an auditable history of proposed, approved, applied, rolled-back, and verified changes.

The goal is broad coverage across vulnerability types and remediation surfaces. This is a product objective, **not a claim that every vulnerability can always be fixed automatically**. If context is missing, a fix is ambiguous, or a patch cannot be validated with sufficient confidence, WHAXON must state the limitation and provide the safest useful next step rather than fabricate certainty.

## 2. Scope: broad vulnerability and remediation coverage

Design the remediation engine to support these classes and allow future categories to be added through adapters/strategies rather than hard-coded into one narrow patcher:

- Injection vulnerabilities, XSS, unsafe parsing, insecure input handling, and output encoding.
- Authentication, authorization, access-control, session-management, and identity flaws.
- Vulnerable or unsupported dependencies, including compatible upgrades, replacement options, and lockfile changes.
- TLS, HTTP security headers, insecure service settings, and application/server configuration.
- Exposed credentials and secrets, including safe removal/rotation guidance and prevention of recurrence. A patch alone cannot invalidate a leaked credential; rotation/revocation must be represented separately.
- Insecure file permissions and operating-system/service configuration.
- Container images, Dockerfiles, Kubernetes manifests, deployment definitions, and infrastructure-as-code.
- Cloud policies, identities, network exposure, and resource configuration.
- Business-logic vulnerabilities requiring domain-specific context and regression tests.
- Vulnerabilities reported by external tools where a safe fix can be derived from normalized finding data and additional repository/asset context.
- Novel, complex, or poorly understood findings where automated patching is not yet reliable; provide structured investigation, compensating controls, and manual remediation guidance.

Remediation targets can include source code, dependencies, application/server configuration, operating-system/service configuration, containers, Kubernetes, infrastructure-as-code, and cloud configuration/resources. Actual application to a live target must depend on explicit authorization, supported integrations, and the risk policy; a finding's presence never grants permission to modify a system.

## 3. Finding intake and context normalization

Create a normalized remediation request that can originate from:
- WHAXON-native findings; and
- imported findings from other scanners or security tools.

Retain source/provenance and original identifiers. Normalize severity, confidence, affected asset/component, location, evidence, reproduction/validation status, references, and remediation context without discarding tool-specific data. Correlate duplicates while preserving links to every source.

Before patch generation, determine whether the finding has enough actionable context. Retrieve source/configuration/dependency context only from authorized workspaces and connections. Do not infer missing source code, business rules, cloud permissions, or deployment details. Imported findings with insufficient evidence should be enriched or returned for clarification before a patch is proposed.

## 4. End-to-end remediation lifecycle

### Stage A — Triage and root-cause analysis
- Review finding evidence and validation status; distinguish confirmed, probable, unverified, and informational findings.
- Identify the likely root cause, affected component, attack path, and impact.
- Explain uncertainty and identify missing context.
- Recommend the appropriate remediation strategy, including a compensating mitigation when a permanent fix is not immediately feasible.

### Stage B — Patch generation
- Generate a concrete diff or equivalent reviewable change when justified by available context.
- Explain the root cause, why each material change is needed, expected security benefit, compatibility/performance implications, and residual risk.
- Include relevant tests or test changes, migration notes, dependency constraints, and operational steps.
- Keep the patch minimal and scoped; avoid unrelated refactoring.
- Never treat hiding a finding, disabling a feature, suppressing a scanner rule, or weakening a control as a successful fix.
- If no defensible patch can be generated, say why and give actionable manual steps or a mitigation plan.

### Stage C — Pre-application validation
Use an isolated worktree, sandbox, test environment, or equivalent controlled mechanism appropriate to the target. Where relevant, run:
- syntax/build checks and static analysis;
- unit and integration tests;
- regression tests for the affected functionality;
- security-specific tests and negative/bypass cases;
- dependency, configuration, container, or infrastructure validation;
- the original finding's reproduction/validation procedure.

Record commands/checks actually run, their environment, exit status, output/evidence, and checks not run. Never claim a test passed when it was skipped, unavailable, or not executed. A successful build alone does not prove the vulnerability is fixed.

### Stage D — User-controlled application
Support these workflow modes:
1. **Advisory:** explain the fix and provide a patch artifact; the user applies it.
2. **Approval-based (recommended default):** generate, test, and present the patch; apply only after explicit approval.
3. **Explicitly authorized bounded automation:** permit automatic application only within user-defined target, scope, and risk constraints, with audit trail and rollback/recovery planning.

Keep patch generation and patch application as separate permissions. Never silently change production or other live systems. Require explicit approval for high-impact, destructive, externally visible, credential/identity, cloud-permission, or production changes. Respect least privilege and authorization boundaries. Provide dry-run/review mode, diff preview, backup/snapshot where appropriate, and rollback guidance or mechanism where feasible. If rollback is not feasible, disclose this before application.

### Stage E — Post-application verification and evidence
- Re-run the relevant original validation/reproduction check and regression tests.
- Classify the outcome as **fixed**, **partially fixed**, **unresolved**, or **unable to verify**, with a reason and supporting evidence.
- Check that the finding was not merely suppressed and that the fix did not introduce obvious regressions or an alternate bypass.
- Preserve before/after evidence, patch/diff, test results, timestamps, target identity, approval and actor, application outcome, and rollback details.
- Link the remediation record to the original finding and subsequent retest history/report.

## 5. Confidence, safety, and trust requirements

These are non-negotiable design requirements:

- **Do not conflate patch creation with a verified fix.** Report patch status, application status, and verification status separately.
- **No fabricated certainty.** Label assumptions, missing context, unsupported checks, and uncertainty.
- **No live modification by default.** Testing a target and changing it are separate actions requiring separate authorization.
- **Least privilege and scope enforcement.** Imported findings or AI-generated plans cannot expand the authorized target/scope or bypass WHAXON scope checks.
- **Preserve functionality.** Evaluate regressions, compatibility, performance, and security side effects; do not "fix" a finding by breaking intended behavior.
- **Secrets safety.** Never echo secret values into reports or patch descriptions unnecessarily. Credential rotation/revocation is a distinct operation and needs authorization.
- **Auditable provenance.** Store the origin of the finding, evidence used, patch generation method/version, reviewer/approval, checks performed, and final outcome.
- **Safe failure.** If scope, target identity, patch context, or authorization cannot be confirmed, stop before application and explain what is needed.
- **Rollback and recovery.** Plan for reversal where feasible; disclose when recovery is not straightforward.
- **No unverified blanket support claims.** Coverage grows by vulnerability/target adapters with acceptance tests; unsupported cases remain visible as unsupported or manual.

## 6. Architecture direction

Implement remediation as a modular lifecycle/orchestration layer rather than embedding patching logic into one scanner or UI page.

Expected conceptual components (names are provisional):
- Finding normalizer/provenance layer for WHAXON and imported findings.
- Root-cause/context resolver with explicit evidence and confidence.
- Remediation strategy registry/adapters keyed by vulnerability class and target type.
- Patch generator that emits a diff plus structured rationale and assumptions.
- Isolated validation runner with bounded commands, resource/time limits, and recorded results.
- Approval/policy gate separating generation, validation, and application.
- Target-specific application adapters with least-privilege credentials and dry-run support.
- Retest/evidence recorder connected to the existing finding and retest lifecycle.
- Audit/event history and report/API/UI surfaces.
- Extensible capability matrix documenting what each adapter can generate, apply, and verify.

Reuse existing finding, request-context, validation, retest, reporting, scope enforcement, and evidence mechanisms where appropriate. Inspect actual code and contracts before deciding implementation details; do not duplicate existing functionality or assume an interface is complete just because its module exists.

## 7. UI and user workflow

After the UI-first gate is satisfied, integrate remediation into the approved existing UI without redesigning it. The user should be able to:
- inspect the original finding and evidence;
- view the proposed remediation and a readable patch diff;
- understand impact, confidence, assumptions, risk, and tests;
- select advisory, approval-based, or explicitly authorized bounded automation where supported;
- approve/reject a patch and see what permissions are required;
- inspect application/test progress and logs;
- review before/after evidence and verification outcome;
- retry, roll back, or follow manual recovery instructions where supported.

Controls must be wired to real backend behavior and safe authorization checks. Hide or disable unsupported actions; never present mock buttons or imply that an action succeeded before the backend confirms it.

## 8. Delivery sequence and dependencies

1. **Respect the current UI-first gate:** finish and verify the already-approved UI work before implementation of the broader remediation engine. Do not use this roadmap item as permission to redesign the UI.
2. **Inventory existing lifecycle primitives:** inspect finding schemas, validation/retest, report/evidence, scope/authorization, storage, and API contracts. Record what can be reused and gaps with file/test evidence.
3. **Define normalized remediation and audit contracts:** include source provenance, target identity, permissions, confidence, patch artifact, validation results, approvals, and outcome states.
4. **Build read-only/advisory remediation first:** guidance, context checks, structured patch proposal, diff output, and explicit unsupported/uncertain outcomes.
5. **Add isolated patch validation:** reproducible tests, recorded results, regression checks, and security-specific verification.
6. **Add approval-gated application adapters:** start with a small, well-defined set of target types where safe end-to-end testing is feasible; expand through adapter contracts rather than weakening safeguards.
7. **Support imported findings:** normalize/import, preserve provenance, correlate, enrich context, and reject unsafe or context-free patch attempts.
8. **Expand vulnerability/target coverage incrementally:** maintain a published capability matrix and prioritize by customer value, exploitability, frequency, safe testability, and implementation confidence.
9. **Integrate the approved UI and reports:** only after the UI-first gate; maintain truthful state transitions and complete evidence.
10. **Acceptance and release gate:** require automated tests, controlled lab demonstrations, failure-path tests, authorization/scope tests, rollback/recovery checks, and end-to-end proof before calling each capability verified or shipped.

Do not invent time estimates until the code inventory and test plan establish the actual remaining work.

## 9. Required acceptance criteria

A remediation capability is not complete until tests demonstrate, at minimum:

- A WHAXON-native finding can produce an evidence-linked recommendation and, when context supports it, a reviewable patch.
- An imported finding retains its source/provenance and can be remediated when sufficient context is available.
- Missing/ambiguous context results in a safe, explicit refusal to generate or apply an unreliable patch.
- Generated patches are isolated from the original working tree until an approved application step.
- The user can inspect a diff and understand the expected change and risks before approval.
- Application cannot bypass target scope, authorization, or least-privilege policy.
- Production/high-impact changes are not applied without explicit approval.
- Validation distinguishes passed, failed, skipped, and unavailable checks.
- A test can prove the original vulnerability is fixed, or the system accurately reports that it cannot verify the result.
- Regression tests detect representative cases where a patch breaks intended behavior or only suppresses the finding.
- The audit record links finding, patch, approvals, applied change, checks, and retest outcome.
- Failure, cancellation, partial application, and rollback/recovery paths are tested where supported.
- UI controls map to real backend routes and show truthful status; unsupported controls are disabled/hidden.
- Documentation and capability matrix distinguish **generated**, **tested**, **applied**, and **verified** states.

## 10. Success measures

Track measurable indicators rather than marketing claims:
- percentage of findings with actionable guidance;
- patch-generation coverage by vulnerability class and target type;
- patch acceptance rate and human edit rate;
- validation pass/failure rate and false-fix rate from controlled tests;
- regression rate;
- percentage of applied fixes independently retested;
- time from validated finding to verified remediation;
- rate of safe refusal when evidence/context is insufficient;
- imported-finding coverage and provenance retention.

Do not optimize for raw patch volume at the expense of correctness, safety, or evidence quality.

## 11. Relationship to existing roadmap and status discipline

This addendum expands existing remediation lifecycle scope in §20.2 and complements the roadmap's validation, retest, reporting, evidence-reproduction, and scope-safety work. When the master roadmap is next edited, add a short cross-reference from §20.2 to this addendum so the relationship is visible from the canonical section.

Until implementation and acceptance tests are completed, all capabilities described here remain **QUEUED**. Planning approval does not mean code exists, tests pass, a patch is safe, or a vulnerability has been remediated.


---

## Competitor capability parity backlog (2026-12-11)

The complete competitor capability comparison and WHAXON implementation backlog, previously kept separately in `docs/COMPETITOR_CAPABILITY_PARITY_BACKLOG.md`, is incorporated here as part of the canonical roadmap. Preserve its evidence labels, bounded comparisons, and delivery order; reassess any comparison whose source baseline has moved.

---

### WHAXON competitor capability parity backlog

**Prepared:** 2026-12-11  
**Input:** user-supplied “WHAXON vs. 50 competitors — technical capability matrix” (50 entries, dated 2026-12-11).  
**Current WHAXON status:** Engine V2 is active and deployed per owner confirmation. The bug-bounty module is also active and deployed per owner confirmation. No bug-bounty implementation or PR work is part of this backlog.  
**Baseline caveat:** the matrix pins WHAXON at `178267803968f49b0b4fc35ade1ec4e5ca519f82`; main has since advanced through PR #331 to `87ea42745585a9892642ba6642821d4011378fff`. PR #330 added Stage 1 assessment persistence and PR #331 added reviewed lessons to AI planning. Re-audit the WHAXON side of every comparison against the current source before calling an item a verified gap. The matrix is a prioritized evidence source, not a feature acceptance test.

## How to use this backlog

“Do everything competitors do” spans security-testing products, source-code scanners, API protection platforms, EDR/SIEM/SOAR vendors, and consulting or managed-service firms. Default to first-party WHAXON capabilities. Where customers need data exchange with their existing tools, build and test WHAXON-owned connectors end to end.

For each item, record one of: **implemented and accepted**, **implemented but unqualified**, **partial**, **missing**, or **not planned with owner approval**. Keep the distinction between an observation, an independently supported verification, and an unresolved result.

## 1. Assessment, exposure, and asset coverage

**Compared with:** A Security, XBOW, Horizon3.ai, Pentera, Fleuret, Escape, Terra, MindFort, RunSybil, Ethiack, Hadrian, Bishop Fox, NetSPI/Synack, Detectify, NCC Group, Tenable, Rapid7, Darktrace.

- [ ] Maintain organization, subsidiary/group-company, managed fleet, engagement, project, application, API, domain, host, cloud account, and asset records with stable IDs, tags, ownership, business criticality, environment, and change history.
- [ ] Build asset-to-finding-to-evidence-to-remediation relationships. Support parent/child hierarchy, source history, duplicate linking, repeated-finding history, and cross-assessment aggregation without erasing the original source records.
- [ ] Support scoped web and API assessments, external attack-surface/exposure observations, infrastructure and cloud assessment inputs, and identity-related exposure context. State precisely which are native execution, imported evidence, or integration-fed.
- [ ] Add scheduled and on-demand assessment plans with scope, cadence, exclusions, approved windows, operator identity, run history, and visible coverage.
- [ ] Track asset discovery and changes over time; flag new, removed, changed, shadow, stale, and unowned assets, with source and last-seen timestamps.
- [ ] Provide business-context prioritization using severity, exploitability, exposure, asset importance, identity reach, evidence confidence, and remediation state. Explain every score and permit review of its inputs.
- [ ] Provide continuous rediscovery and post-fix checks for supported sources. Never imply continuous monitoring when the source is only a point-in-time import.
- [ ] Add exposure inventory and portfolio summaries that distinguish assessed assets, observed assets, excluded assets, untested assets, and stale evidence.
- [ ] Provide repeatable cross-environment assessment and retest workflows. Keep wrong-environment observations visibly separate from evidence collected on the approved target.
- [ ] Add engagement readiness/configuration checks and clear preflight findings before any execution.

**Acceptance:** A controlled fixture with multiple projects, duplicate findings, asset changes, and two environments must retain source lineage, show accurate scope/coverage, avoid merging distinct assets, and demonstrate that a retest is bound to the correct environment.

## 2. Application security and developer workflow

**Compared with:** Aikido, Snyk, Semgrep, StackHawk, Invicti, Detectify, A Security, Escape.

- [ ] Add native or integrated static source analysis for supported languages, including taint/dataflow analysis, custom rule authoring, maintained rule packs, rule provenance, confidence, code locations, suppressions, and remediation references.
- [ ] Add open-source dependency inventory and vulnerability intelligence, including direct/transitive dependency paths, reachability context where available, licenses, and component lifecycle.
- [ ] Generate and validate SBOMs in CycloneDX and SPDX formats; retain source revision, dependency resolver, timestamp, and integrity digest.
- [ ] Add repository secret detection, validation state, safe redaction, and incident/remediation workflow. Never include secret values in reports or logs.
- [ ] Add container image and infrastructure-as-code scanning, configuration/drift context, and links to the affected resource and source revision.
- [ ] Add developer-facing CLI, SCM, IDE, and CI integrations with policy gates, commit-SHA binding, configurable severity thresholds, and actionable failure summaries.
- [ ] Support SARIF and machine-readable exports in addition to JSON/CSV; preserve tool identity, rule IDs, locations, and fingerprints.
- [ ] Add finding deduplication and reachability-aware prioritization across code, dependencies, containers, and runtime observations.
- [ ] Add safe remediation proposals and pull-request upgrade workflows behind explicit human review. Keep proposed fixes separate from applied changes.
- [ ] Support local and disconnected scans where the scanner permits them; document which metadata or intelligence requires a network connection.
- [ ] Preserve developer feedback, accepted-risk rationale, suppressions, expiration dates, and re-open behavior when evidence changes.

**Acceptance:** Seed known vulnerable and clean source, dependency, secret, container, and IaC fixtures. Require deterministic output, correct commit and file locations, redaction, stable fingerprints, policy-gate behavior, and no fabricated “fixed” status.

## 3. API security lifecycle

**Compared with:** 42Crunch, Wallarm, Salt, Akamai/Noname, Escape, Invicti, StackHawk, Aikido.

- [ ] Ingest and validate OpenAPI specifications; report semantic defects, risky patterns, missing controls, and a transparent contract score.
- [ ] Discover APIs from specifications, repositories, gateways, and traffic integrations, while keeping each source and confidence visible.
- [ ] Maintain API/service/endpoint inventories with owner, environment, version, authentication, sensitive parameters, last observed time, and shadow/obsolete state.
- [ ] Compare contract to observed behavior and assessment results; identify undocumented endpoints, drift, and mismatched versions.
- [ ] Add dynamic API assessment against approved environments, including auth and role-aware coverage and business-logic test cases where supported.
- [ ] Add runtime API visibility/protection by integrating with supported gateways or API-security vendors. Make inline blocking a separate, explicitly enabled deployment capability.
- [ ] Record runtime incidents, evidence, exports, filters, and remediation context; support JSON/OpenAPI/CSV exports and stable endpoint identities.
- [ ] For SOC integrations, preserve threat-intelligence references, detection-rule/correlation context, retention and search metadata, and controlled multi-tenant case sharing.
- [ ] Map code-to-runtime ownership and route findings to service owners and engineering systems.
- [ ] Provide local audit and contract-conformance options for customers who cannot send specifications or traffic metadata to a hosted service.
- [ ] Inventory MCP servers, discovered tools, exposed resources, connected agents, and observed activity when customer-authorized telemetry is available.
- [ ] Add policy management across multiple API contracts and environments with reviewable versions and audit history.

**Acceptance:** Use a versioned OpenAPI contract plus traffic/assessment fixtures to prove endpoint inventory, contract drift, sensitive-parameter redaction, finding provenance, and accurate coverage. Runtime protection must be tested separately from offline contract analysis.

## 4. Finding lifecycle, remediation, and collaboration

**Compared with:** XBOW, Horizon3, Pentera, Fleuret, Escape, MindFort, Intigriti, HackerOne, Bugcrowd, NetSPI, Cobalt, Detectify, Tenable, Rapid7.

- [ ] Standardize lifecycle states, ownership, severity, confidence, source, first/last seen, remediation status, accepted risk, and verification outcome across supported products.
- [ ] Provide deduplication, repeated-finding linkage, triage queues, saved views, filters, analyst assignment, notes, comments, and immutable change attribution.
- [ ] Add Jira, Linear, GitHub Issues, and other justified ticket integrations with two-way state synchronization, idempotency, retry handling, and audit records.
- [ ] Add event webhooks and a documented, versioned REST API for findings, assets, assessments, reports, and remediation status.
- [ ] Support issue routing, notification rules, remediation ownership, due dates, risk exceptions, and evidence-backed closure.
- [ ] Add one-click or scheduled retesting for supported checks, with explicit retest scope and linkage to the original finding and remediation change.
- [ ] Add remediation projects, goals, trends, and closure metrics; separate a recommendation from an actual ticket or completed fix.
- [ ] Provide customer and reviewer collaboration views with appropriately scoped permissions and exports.
- [ ] Support CSV/JSON/SARIF/XML where useful, with stable schemas, pagination, filtering, and export provenance.
- [ ] Add audit snapshots and report locks for accepted deliverables; later changes must produce a new version instead of silently mutating an issued report.

**Acceptance:** Run an end-to-end finding from import through assignment, ticket creation, fix evidence, retest, closure, export, and audit review. Test duplicates, repeated findings, webhook retries, stale tickets, permission boundaries, and failure recovery.

## 5. Evidence, reporting, and assurance

**Compared with:** Fleuret, XBOW, Horizon3, Cobalt, Yogosha, YesWeHack, consulting firms, Rapid7, Aikido.

- [ ] Preserve original source artifacts, metadata, timestamps, tool versions, target identity, collection context, and transformations.
- [ ] Bind every report claim to its supporting evidence, source finding, test, or reviewer decision. Mark unsupported or conflicting statements explicitly.
- [ ] Record tested, skipped, failed, blocked, excluded, stale, and untested coverage; explain why a check did not run.
- [ ] Provide independent verification and conservative inconclusive outcomes; do not treat an AI suggestion, scanner exit code, or imported “fixed” flag as proof.
- [ ] Add cryptographic integrity protection with managed signing keys or an external trust anchor. A SHA-256 digest alone detects changes only when the expected digest is trusted.
- [ ] Add report versioning, reproducible exports, signatures, evidence manifests, provenance, redaction records, and reviewer identity.
- [ ] Support Markdown, HTML, PDF, JSON, CSV, SARIF, XML where appropriate, and portable machine-readable evidence bundles.
- [ ] Provide technical, executive, remediation, compliance/control-mapping, and engagement-methodology report views.
- [ ] Include scope, methodology, participants, limitations, source systems, timestamps, and coverage caveats in client deliverables.
- [ ] Add branded/customer-configurable templates, report sharing permissions, expiry, download audit, and reader handoff.
- [ ] Add report comparison across runs and remediation trend snapshots without changing sealed prior versions.
- [ ] Add standards/control mapping only when each mapping has a maintained source and a reviewable rationale.

**Acceptance:** Reproduce a report from a sealed evidence set, verify its signature and lineage independently, deliberately alter an artifact, test redaction, and confirm all coverage gaps and uncertain conclusions remain visible.

## 6. Enterprise identity, tenancy, and governance

**Compared with:** Aikido, Escape, Randori/IBM, Sekoia, HarfangLab, TEHTRIS, WithSecure, Lakera, Rapid7, managed platforms.

- [ ] Provide role-based access control for organization, project, engagement, asset, evidence, and report scopes.
- [ ] Add tenant isolation and cross-tenant negative tests before offering multi-tenant SaaS or managed service operation.
- [ ] Add SSO, MFA, API-key lifecycle, least-privilege service identities, credential rotation, and access review.
- [ ] Separate viewing, editing, approving, executing, administering, and report-signing permissions.
- [ ] Add organization/project administration, invitations, researcher/customer collaboration roles where applicable, and auditable membership changes.
- [ ] Support policy segmentation, engagement-specific rules, approvals, exceptions with expiry, and independent review of sensitive actions.
- [ ] Add central audit search, immutable event history, actor attribution, retention policy, export, and tamper-evidence.
- [ ] Provide multi-tenant sharing and managed-service-provider operations with explicit customer boundaries, delegated administration, and verifiable isolation.
- [ ] Add data-retention, deletion, residency, backup, restore, and export controls suitable for customer and regulatory requirements.
- [ ] Maintain a permission and threat model for every API, CLI, UI, worker, integration, and headless operation path.

**Acceptance:** Use adversarial tests for cross-tenant access, stale/revoked credentials, role confusion, report leakage, and audit tampering. No UI-only permission may stand in for server-side enforcement.

## 7. Operations, detection, response, and managed capability

**Compared with:** Sekoia, HarfangLab, TEHTRIS, WithSecure, Darktrace, Rapid7, Orange Cyberdefense, Wavestone, Almond, Lexfo, Synacktiv, Quarkslab, SysDream, SCRT/Telsys, NCC Group.

These competitors include SOC, EDR, MDR, incident-response, and consulting capabilities. Build WHAXON's equivalent software workflows and measure them end to end.

- [ ] Integrate with SIEM/event platforms for normalized event ingestion, CTI, detection-rule and alert-correlation references, retention/search metadata, case timelines, and evidence handoff.
- [ ] Add supported alert/case imports with timelines, assignments, comments, notebook notes, edit attribution, and investigation exports.
- [ ] Integrate with EDR/XDR for endpoint inventory, fleet administration, supported OS coverage, telemetry references, prevention/containment actions and their audit; do not claim WHAXON is an endpoint sensor.
- [ ] Provide connector health, ingestion lag, source coverage, deduplication, retention, and replay visibility.
- [ ] Support approved SOAR playbook triggers only through explicit, scoped approvals and recorded effects; recovery must handle uncertain external outcomes.
- [ ] Add incident-response and forensic case templates, chain-of-custody records, evidence acquisition metadata, and controlled handoff to qualified responders.
- [ ] Add engagement dashboards for delivery status, remediation trends, repeated findings, and reviewer workload.
- [ ] Provide control/evidence matrices, limitations, and audit-ready reports for specialist assessments and assurance work.

**Acceptance:** Use a test SIEM and EDR integration to show imported event provenance, scope, latency, idempotency, permissions, and export. Any response action must be denied by default and bound to an approved workflow.

## 8. AI and agent security

**Compared with:** Prelude/Origin, Check Point/Lakera, Salt, security telemetry vendors.

- [ ] Inventory AI applications, models, agents, tools, endpoints, and owners from supported sources.
- [ ] Record prompts/responses or policy events only under explicit customer configuration, with secret/PII controls and retention limits.
- [ ] Capture agent tool calls, action traces, identity, approvals, policy decisions, model selection, and outcome evidence.
- [ ] Detect and assess prompt injection, unsafe tool use, data exfiltration, policy violations, and unapproved model/service usage using documented tests.
- [ ] Add inline policy enforcement as a separately deployed integration with fail-open/fail-closed behavior made explicit.
- [ ] Provide investigation timelines and audit exports that distinguish observed activity from inferred risk.
- [ ] Support local model visibility and customer-controlled processing where available.
- [ ] Add risk policies, project segmentation, RBAC, SIEM export, and review queues for AI activity.
- [ ] Ensure WHAXON's own AI planning remains proposal-only unless an independent authorization path permits a specific action.

**Acceptance:** Simulate benign and malicious agent traces, unauthorized tools, redacted secrets, policy overrides, and telemetry gaps. Verify no inferred or missing event is represented as observed fact.

## 9. Deployment, integrations, and product operations

- [ ] Document and qualify local, customer-cloud/BYOC, hosted, on-premises, and disconnected deployment modes; document EU-region/residency options, identify which modes are actually supported, and state their data-flow boundaries.
- [ ] Add clean install, upgrade, rollback, restore, multi-worker, proxy, DNS, storage-failure, and offline qualification.
- [ ] Publish supported platforms, resource limits, external tool prerequisites, data flows, network destinations, and version compatibility.
- [ ] Provide API versioning, SDK/examples, webhook retry contracts, integration health, and deprecation policy.
- [ ] Add CI/CD, SCM, ticketing, cloud, API-gateway, SIEM, EDR, and identity integrations according to validated customer demand.
- [ ] Add tenant-specific configuration, secrets management, encryption-key lifecycle, backup/restore, retention, and data-residency controls.
- [ ] Provide upgrade notices and compatibility checks without silently changing policies or re-running actions.
- [ ] Maintain support, release, migration, incident, and vulnerability disclosure processes with clear ownership.
- [ ] Add usage, cost, assessment volume, connector health, and operational dashboards with exportable metrics.
- [ ] Complete accessibility, responsive behavior, localization, and keyboard acceptance for every supported interface.

**Acceptance:** A clean environment must install from documented artifacts, process a controlled assessment, produce verifiable outputs, upgrade and roll back, restore from backup, and explain all failures without unrecorded side effects.

## 10. Cross-cutting “much more” improvements

- [ ] Make every important statement evidence-linked, uncertainty-aware, reproducible, and independently reviewable.
- [ ] Bind scope, approval, identity, target, tool, network policy, and execution attempt cryptographically or transactionally so they cannot drift independently.
- [ ] Make every action idempotent where possible and explicit about uncertain external effects when exactly-once behavior cannot be guaranteed.
- [ ] Keep source artifacts append-only or versioned, with provenance and safe redaction.
- [ ] Give operators one end-to-end view of assets, evidence, coverage, findings, decisions, remediation, and retests.
- [ ] Provide explainable prioritization and coverage-adjusted confidence rather than a black-box risk number.
- [ ] Design offline/local mode, portable evidence, and customer-controlled data flow as first-class deployment choices.
- [ ] Expose machine-readable APIs for every accepted workflow while preserving the same authorization and audit semantics across UI, CLI, API, and workers.
- [ ] Measure time-to-triage, unsupported conclusions, false-positive rate, coverage gaps, retest accuracy, integration reliability, and analyst review effort.
- [ ] Run a repeatable competitor benchmark with identical findings, change ticket, wrong-environment observation, and later correct-environment evidence. Score lineage, factual support, missing coverage, independent verification, review time, and unsupported conclusions.

## Recommended delivery order

1. **Foundation and status truth:** keep operational status accurate; reconcile the current A001–A282 ledger and post-PR #330/#331 source; finish V2/UI/client/security gaps already in the roadmap.
2. **Evidence and workflow parity:** source lineage, asset/finding model, deduplication, lifecycle, reports/signatures, API/webhooks, ticketing, retests, and audit.
3. **Assessment breadth:** code/SCA/secrets/container/IaC, API specification and runtime integrations, cloud/identity exposure, and continuous asset tracking.
4. **Enterprise operations:** identity/tenancy, SIEM/EDR/XDR connectors, remediation projects, deployment options, and compliance deliverables.
5. **AI security and advanced differentiation:** agent inventory/telemetry, prompt/tool policies, risk context, local/offline assurance, and independent benchmarks.

Before scheduling implementation, map every checklist item to an existing A001–A282/roadmap requirement or propose a deduplicated new requirement; record source paths, owner, dependencies, tests, acceptance evidence, and exact-candidate qualification. Re-audit the current main source because the supplied matrix baseline predates PR #330 and #331. Do not mark a workstream complete from a design, adapter name, roadmap checkbox, or single green test.

For assurance and consulting competitors, implement evidence matrices, engagement scope/methodology/limitations, control mapping tied to source evidence, reviewer attribution, and deliverable exports. Keep software output distinct from a human assurance conclusion.

## Comparator coverage index

- **Assessment and exposure platforms:** exposure inventory, scheduled testing, business context, asset/finding hierarchy, verification, remediation, managed assessment workflows, and agent visibility.
- **Managed security and consulting platforms:** SIEM/SOAR, EDR/XDR, MDR, incident-response workflows, specialist testing, training, and audit deliverables.
- **Exposure and AppSec platforms:** vulnerability/exposure management, DAST/API, CI, SAST, SCA, secrets, container/IaC, SBOM, and remediation.
- **AI security platforms:** AI application/tool monitoring, inline policy, governance, and audit.


---

## Part III — Dated engineering state snapshot (historical; not live status)

# WHAXON — Project state

> **Acceptance reconciliation — 2026-11-03:** At source commit `f0b25d3629d7`, 4 of 75 bounded requirement entries (P0-04, P1-01, P2-07, P4-01) are accepted with exact-commit CI evidence; 71 remain NOT_ACCEPTED. No E0–E9 phase or G01–G10 v1.0 release gate is closed. Prior claims that one-shot coverage/validate/retest/recon still drain unrelated pending jobs are historical and superseded by current source and `test_cli_initialization_isolation.py`. See [acceptance reconciliation](docs/V1_0_BASELINE_AND_ACCEPTANCE_REGISTER.md).

> **Current-head Engine V2 reconciliation (2026-11-03):** `main` at `f0b25d3629d776b433f72c83db679bb41313c812` includes E2 strict JSON contracts, E3 uncertain-request audit events and a synthetic child-process-kill/no-replay regression, E4 live adapter/binding checks, and merged E5 systemd worker-unit packaging, SQLite-only backup/restore regressions and Core health checks. [Updated bounded checkpoint audit](docs/ENGINE_V2_MASTER.md): **33/48 = 68.75%** source-backed *selected checkpoints*, **not** full-engine completion. **Formal E0–E6 and v1.0 release acceptance remain open.** Earlier baseline sections below are historical where superseded.

> **Integration update — 2026-11-02, supersedes affected baseline statements below:** Four one-shot CLI commands now use `initialize(drain=False)` with regression coverage. Desktop startup targets `/ui-v2`. Test catalog consumers use the packaged seed; the duplicate tracked root catalog and unused qasync requirement/manifest entry are removed, while operator catalogs and protected legacy designs remain preserved. See [UI control inventory](docs/V2_UI_MANDATORY_CROSSWALK.md) for 793 source controls across 22 templates; static coverage does not establish complete runtime wiring, visual fidelity, accessibility or service parity. Local browser execution is blocked by unavailable Chromium downloads. Local Python 3.12 verification: **1,110 passed, 14 skipped**, excluding 34 browser-dependent modules because Chromium downloads fail. Ruff, mypy (142 source files), wheel/sdist build and metadata checks, and clean-wheel arbitrary-workspace catalog bootstrap passed. The earlier CI/source records below describe their stated baseline, not acceptance of this integration.


**Reviewed:** 2026-11-02
**Repository / inspected branch:** `andreipath26/WHAXON-AI-Forensics` / `main`
**Historical source baseline:** `6fa1fa5f9bcff9b7afffb87ca908b0f78562fa3b`
**Authority:** [Product trajectory](#part-i--authoritative-product-roadmap), especially P0–P5 and §38. This is a dated summary; [the baseline register](docs/V1_0_BASELINE_AND_ACCEPTANCE_REGISTER.md) holds detailed evidence.

## Release and verification

This dated project-state snapshot recorded the package as **0.11.16, Beta**. Current package metadata is **1.0.0, Production/Stable**; **v1.0 acceptance and release qualification remain OPEN**, and no qualifying final publication is recorded.

Exact-baseline [CI #41488450899](https://github.com/andreipath26/WHAXON-AI-Forensics/actions/runs/41488450899) passed all nine jobs. Python 3.11, 3.12 and 3.13 each reported **1,408 passed, 14 skipped**, with Ruff, mypy and distribution builds passing. Python 3.12 also passed sdist-resource and clean-wheel checks. Ubuntu/macOS/Windows setup smoke, headless Linux Waitress startup and curated apt/Homebrew installation/scanner smoke passed.

This certifies those checks on that SHA. It does not certify every external tool, platform, transport, deployment mode, UI control or v1.0 release criterion. No local runtime/browser tests were executed for this documentation review; future commits require their own CI evidence.

The old `Route.session_host` collection failure is fixed in current source and covered by the passing matrix. The earlier approvals Refresh-queue failure is historical, not the current CI state. Preserve the session identity guards; do not reopen resolved defects because an old document still lists them.

## What exists

- Shared Core/runner, SQLite job/finding/session persistence, adapter registry, 24 packaged catalog entries and guarded command/session execution.
- Reconnaissance, normalized findings, request-context handling, deterministic supported validation/observation/blind checks, retest and coverage/report paths. POST/state-changing context replay is refused; do not imply arbitrary authenticated replay support.
- Engine v2 immutable contracts/digests/manifests, persisted missions/tasks/attempts, scheduler leases/retries/deadlines/fencing, bounded per-run concurrency/task limits and an initial constrained provider bridge.
- Doctor/setup profiles, deterministic plans, explicit approval-bound Python installation, curated apt/Homebrew tools and diagnostics/operation/history UI/API paths. Native Windows external-tool installation remains manual.
- Supplied UI with 22 production page templates/destinations and 23 UI-v2 test modules. Web root redirects to `/ui-v2`; desktop `gui/embed.py` still loads legacy `/ui` and needs migration. Legacy design source remains preserved unchanged.

Code and tests demonstrate substantial implementation. Registered/installed/verified/authorized are separate states; component presence does not equal full product acceptance.

## Immediate correctness issue and remaining gates

**P1 priority:** `coverage`, `validate`, `retest` and `recon` call `Core.initialize()` with its default queue draining enabled. They can dispatch unrelated older pending jobs before their own action; `run` and `workflow` explicitly use `drain=False`. This is a source-confirmed startup side-effect risk, not an executed exploit demonstration. Add per-command no-unrelated-dispatch tests and repair the contract while preserving intentional worker/follow-up behavior.

Remaining trajectory:

| Gate | Current position |
|---|---|
| P0 baseline/cleanup | Evidence and principal paths refreshed; exhaustive capability/control inventory remains open |
| P1 correctness/Trust Layer | Substantial guards and validators exist; startup issue and integrated authorization/evidence/retest/coverage acceptance remain open |
| P2 shared durable lifecycle | Scheduler primitives exist; durable mission-wide budgets/cancellation/audit/reconciliation and CLI/API/UI parity remain open |
| P3 install/headless | CI smoke passes; clean-platform/upgrade/offline/partial-failure/restart, backup/restore and advertised service-mode acceptance remain open |
| P4 supplied UI | Integration exists; complete control inventory, desktop visual/accessibility/parity, external assets and desktop default remain open |
| P5 release | Controlled-lab end-to-end proof and §38 G01–G10 acceptance remain open |
| P6–P8 full roadmap scope | Full bounty autonomy, multi-target/competition, broad providers, vulnerability patch application and enterprise remain active implementation requirements; none is deferred |

## Repository simplification

The tracked baseline has **534 files, including 82 Markdown files**. The old 102-file count and claims that an experiment archive remains in the current tree are stale. [Due diligence](docs/PROJECT_GOVERNANCE_MASTER.md) distinguishes exact duplicate/no-consumer removals from dependency-bound retirement and retained design/evidence/legal resources. Cleanup now removes the 23 verified non-runtime superseded files; runtime and branch retirements remain gated.

The 56 remote branches include main, ten other tips strictly behind it and 45 diverged tips. Retire only after exact-tip/reference checks; divergence needs content/PR reconciliation. Old branch tips are not merge instructions.

Scope remains application-level preflight, not a network firewall or connection-time DNS pin. External tool requests/redirects require deployment-specific egress controls. Installation changes are not generally rolled back; hash chains without an independent trust anchor are not immutable. AI proposes and explains; it neither authorizes operations nor determines verification.

Resume from current main/CI and the trajectory's next unmet gate. Do not restart completed implementation from historical notes or infer a global completion percentage from tests/pages.



## P2/P3 — Keyless AI-provider interoperability through Zalmoxis MCP (2026-11-23)

**Priority:** Engine V2 AI advisory/service integration; preserves every
pre-existing phase requirement and does not accelerate G10 sign-off.
See [the binding architecture and gates](docs/ENGINE_V2_MASTER.md#engine-v2--account-authenticated-mcp-advisory-bridge-and-local-inference-2026-11-23).

- Reuse **patterns**, not Android-specific implementation, from
  [Zalmoxis's MCP/OAuth bridge](https://github.com/andreipath26/zalmoxis/tree/main/bridge):
  official Streamable HTTP MCP, Cloudflare OAuth resource server, account
  authentication, 15-minute pairing, scoped per-client isolation, 24-hour
  relay retention, revocation and manual approval.
- No AI model API key is needed to *communicate* with a compatible
  authenticated MCP provider application. **Inference** must happen in a
  genuinely supported logged-in agent (e.g. eligible DeepSeek Harness,
  ChatGPT/Claude/Mistral integration) or locally via KILN/Ollama.
  MCP does not itself generate answers, wake idle consumer chats, or
  confer unrestricted access; each provider's account/tool support must be
  independently validated. Cloudflare infrastructure auth is still required
  for a hosted relay.
- Implement a transport-neutral durable mission-bound advisory ledger first:
  per-client IDs, exact correlation, idempotency, response expiry, provenance,
  read/review/reject lifecycle, zero tool/approval powers. An advisory may
  inspire an ordinary typed V2 proposal, but never execute it.
- Then integrate OAuth transport adapters and a local-inference route,
  reconnect/polling, safe privacy defaults, user-controlled provider routing
  and measured 10+ real round trips both directions per provider.
- **Release blockers:** identity-bound remote ingress; explicit outbound
  authorization/redaction; end-to-end encryption for sensitive evidence;
  prompt-injection and cross-client replay tests; all Engine V2 existing
  functional and deployment acceptance gates. The Zalmoxis source itself is
  not yet proof of a deployed MCP/inference connection.


---

## Active implementation register — technology and capability requirements (2026-11-28; scope corrected 2026-12-10)

**Scope correction — 2026-12-10:** The preceding “Owner decision” statement and the A01–A281 deferral were written by the assistant; the user did not authorize those exclusions or deferrals. The user has directed complete implementation. All A01–A282 remain in scope and are active requirements until implemented and verified. “Not implemented” records an engineering gap; it does not remove a requirement from scope or authorize leaving it unfinished. Preserve these rows as the implementation crosswalk and update each status only with source, test and evidence.

### Provenance and admission

Reference: Exploratory architecture and technology evaluation register. Full candidate inventories, selected source inspection and architecture documentation were reviewed, not exhaustive line-by-line verification or runtime benchmarks. These 281 candidates include enhancements, tests and inferred proposals; they are not 281 proven missing features. Reconcile each against source, tests and runtime evidence; classify it as implemented, partial, missing or technically blocked; map to canonical roadmap IDs, deduplicate, verify source and license, define acceptance, and implement all applicable capabilities.

### Architectural constraints

Keep Python, SQLite for local deployment, the approved WHAXON UI, existing Engine V2 lifecycle, provider contracts, deterministic authorization, independent verification, evidence integrity and least privilege. The proposed intelligence layer may submit typed recommendations; it cannot authorize or execute actions independently. Prefer independently implemented concepts. Direct reuse and third-party datasets require individual licensing review, especially for WHAXON commercial/enterprise licensing. Do not fork external codebases wholesale, mandate Go, PostgreSQL or Norma, inherit unlimited default inference budgets, disable untrusted-content protection, or accept AI claims as verified findings. Preserve original evidence independently of compacted context; isolate customer data, use shadow-mode memory evaluation before activation, and require verified archive commits before local cleanup. No live keyless model inference is implied by MCP connectivity.

### 1. Persistent intelligence architecture

Reference paths: `db/exploration.go`, `db/exploration_sources.go`, `db/assets.go`, `agent/hypothesis.go`, `agent/goals.go`, `db/lessons.go`.

| ID | Candidate requirement | Status |
|---|---|---|
| A01 | Asset graph | Partial — work remains |
| A02 | Exploration graph | Partial — work remains |
| A03 | Shared worker memory | Partial — work remains |
| A04 | Hypothesis ledger | Not located — work remains |
| A05 | Goal ledger | Partial — work remains |
| A06 | Fact provenance | Partial — work remains |
| A07 | Confidence model | Partial — work remains |
| A08 | Historical knowledge | Partial — work remains |
| A09 | Asset context retrieval | Partial — work remains |
| A10 | Knowledge lifecycle | Partial — work remains |
| A11 | Graph visualization | Partial — work remains |
| A12 | Assessment context snapshots | Partial — work remains |

### 2. AI intelligence and orchestration

Reference paths: `agent/assembly.go`, `agent/goals.go`, `agent/planner.go`, `agent/worker.go`, `agent/triage.go`, `agent/retester.go`, `sidequestion/`, `server/ask_operator.go`, `agent/antipoll.go`, `agent/terminalreason.go`, `agent/cancelcause.go`, `agent/wrapup.go`, `agent/task_brief.go`, `db/conversation.go`, `db/digest.go`, `server/intent_intervention.go`.

| ID | Candidate requirement | Status |
|---|---|---|
| A13 | Specialized AI roles | Partial — work remains |
| A14 | Dedicated objective reasoning | Partial — work remains |
| A15 | Persistent planner context | Partial — work remains |
| A16 | Shared worker context | Partial — work remains |
| A17 | Finding review and triage assistance | Partial — work remains |
| A18 | Evidence-based retest assistance | Partial — work remains |
| A19 | Operator questions during workflows | Partial — work remains |
| A20 | Suspended task and answer resumption | Partial — work remains |
| A21 | Stagnation detection | Present, bounded — qualification open |
| A22 | Explicit termination reasons | Present, bounded — qualification open |
| A23 | Controlled cancellation | Present, bounded — qualification open |
| A24 | Final assessment synthesis | Partial — work remains |
| A25 | Context-aware task briefing | Partial — work remains |
| A26 | Persistent conversation context | Partial — work remains |
| A27 | Context digest generation | Partial — work remains |
| A28 | Read-only operator intervention | Partial — work remains |

### 3. Learning from previous assessments

Reference paths: `docs/rsi-lessons.md`, `db/lessons.go`.

| ID | Candidate requirement | Status |
|---|---|---|
| A29 | Positive lessons from verified findings | Not located — work remains |
| A30 | Negative lessons from false positives | Not located — work remains |
| A31 | Cautionary lessons from inconclusive retests | Not located — work remains |
| A32 | Evidence-linked lesson extraction | Partial — work remains |
| A33 | Lesson confidence and relevance scoring | Not located — work remains |
| A34 | Historical lesson retrieval | Partial — work remains |
| A35 | Lesson withdrawal and correction | Not located — work remains |
| A36 | Lesson evidence history | Not located — work remains |
| A37 | Engagement-specific memory isolation | Partial — work remains |
| A38 | Shadow-mode evaluation before AI integration | Not located — work remains |
| A39 | Measurement of memory usefulness | Not located — work remains |

### 4. AI efficiency and context optimization

Reference paths: `llmrec/context_telemetry.go`, `docs/context-telemetry.md`, `agent/compaction.go`, `agent/worker.go`, `db/llm_context.go`, `agent/spill.go`, `agent/data_envelope.go`, `agent/toolrag.go`, `agent/toolcatalog.go`, `agent/budget.go`, `db/llm_usage.go`, `db/tool_usage.go`.

| ID | Candidate requirement | Status |
|---|---|---|
| A40 | Context size telemetry | Partial — work remains |
| A41 | Token attribution by context category | Not located — work remains |
| A42 | Bounded context windows | Partial — work remains |
| A43 | Evidence-preserving context compaction | Not located — work remains |
| A44 | Prompt cache prefix stabilization | Not located — work remains |
| A45 | Retrieval of relevant historical context | Partial — work remains |
| A46 | Large-output external storage | Partial — work remains |
| A47 | Structured tool-result envelopes | Partial — work remains |
| A48 | Context-aware tool selection | Partial — work remains |
| A49 | Dynamic tool catalog retrieval | Partial — work remains |
| A50 | Hierarchical token budgets | Partial — work remains |
| A51 | Hierarchical inference-turn budgets | Partial — work remains |
| A52 | Reserved final-response budget | Not located — work remains |
| A53 | Per-agent inference usage accounting | Not located — work remains |
| A54 | Tool usage analytics | Partial — work remains |

### 5. Multi-provider AI infrastructure

Reference paths: `llmpool/`, `agent/providerstop.go`, `db/llmretry.go`, `agent/provider.go`, `server/task_llm.go`, `llmrec/`, `agent/bedrock_gateway.go`, `server/mcpdiscover.go`, `mcphttp/client.go`, `db/config.go`.

| ID | Candidate requirement | Status |
|---|---|---|
| A55 | Provider pooling | Partial — work remains |
| A56 | Provider health monitoring | Partial — work remains |
| A57 | Provider failure classification | Partial — work remains |
| A58 | Controlled inference retry | Present, bounded — qualification open |
| A59 | Provider quota monitoring | Partial — work remains |
| A60 | Role-specific model selection | Not located — work remains |
| A61 | Provider compatibility testing | Partial — work remains |
| A62 | Inference request telemetry | Partial — work remains |
| A63 | Configurable diagnostic retention | Not located — work remains |
| A64 | AWS Bedrock integration | Not located — work remains |
| A65 | MCP server discovery | Not located — work remains |
| A66 | MCP HTTP/SSE connectivity | Not located — work remains |
| A67 | Provider configuration management | Partial — work remains |

### 6. Security and execution isolation

Reference paths: `agent/untrusted_prompt.go`, `agent/untrusted_boundary.go`, `intercept/`, `egress/`, `server/pathconfine.go`, `server/isolation.go`, `server/execpriv.go`, `server/env_scrub.go`, `server/envseal.go`, `db/secrets.go`, `server/login_limit.go`, `server/security_headers.go`, `mcphttp/client.go`, `db/intercept_execution.go`, `server/upload_open_unix.go`.

| ID | Candidate requirement | Status |
|---|---|---|
| A68 | Untrusted AI input isolation | Partial — work remains |
| A69 | Untrusted tool-output boundaries | Partial — work remains |
| A70 | Structured command-policy validation | Partial — work remains |
| A71 | Compound-command policy enforcement | Partial — work remains |
| A72 | Fail-closed approval decisions | Present, bounded — qualification open |
| A73 | Stateful security guards | Present, bounded — qualification open |
| A74 | Destination authorization rechecks | Present, bounded — qualification open |
| A75 | DNS rebinding protection | Present, bounded — qualification open |
| A76 | Redirect authorization | Present, bounded — qualification open |
| A77 | Network egress enforcement | Present, bounded — qualification open |
| A78 | Filesystem confinement | Partial — work remains |
| A79 | Agent process isolation | Partial — work remains |
| A80 | Execution privilege separation | Partial — work remains |
| A81 | Environment-variable sanitization | Present, bounded — qualification open |
| A82 | Protected credential handling | Present, bounded — qualification open |
| A83 | Encryption of secrets at rest | Present, bounded — qualification open |
| A84 | Startup isolation self-tests | Partial — work remains |
| A85 | Login rate limiting | Present, bounded — qualification open |
| A86 | HTTP security headers | Not located — work remains |
| A87 | MCP endpoint security | Not located — work remains |
| A88 | Approval decision provenance | Present, bounded — qualification open |
| A89 | Approval execution traceability | Present, bounded — qualification open |
| A90 | Request rate and concurrency controls | Present, bounded — qualification open |
| A91 | Adaptive backoff on server overload | Not located — work remains |
| A92 | Secure file upload validation | Partial — work remains |

### 7. Network traffic and forensic evidence

Reference paths: `traffic/`, `db/finding_traffic.go`, `server/finding_traffic_export.go`, `db/finding_traffic_archive.go`, `agent/finding_recorder.go`, `evidence/store.go`, `db/secrets.go`, `web/src/`, `server/sharedbrowser.go`.

| ID | Candidate requirement | Status |
|---|---|---|
| A93 | Integrated HTTP traffic capture | Not located — work remains |
| A94 | Request and response inspection | Partial — work remains |
| A95 | Traffic evidence binding | Partial — work remains |
| A96 | HAR import and export | Partial — work remains |
| A97 | External traffic ingestion | Partial — work remains |
| A98 | Traffic streaming | Not located — work remains |
| A99 | Searchable traffic index | Not located — work remains |
| A100 | Traffic body compression | Not located — work remains |
| A101 | Traffic archival | Not located — work remains |
| A102 | Persistent finding-to-traffic relationships | Partial — work remains |
| A103 | Evidence export | Partial — work remains |
| A104 | Evidence retention during archival | Not located — work remains |
| A105 | Host-controlled atomic evidence recording | Partial — work remains |
| A106 | Evidence reference existence checks | Partial — work remains |
| A107 | Evidence integrity validation | Present, bounded — qualification open |
| A108 | Credential and sensitive-data redaction | Partial — work remains |
| A109 | Traffic evidence inspection interface | Partial — work remains |
| A110 | Browser-generated assessment evidence | Not located — work remains |

### 8. Asset and assessment management

Reference paths: `db/assets.go`, `db/companies.go`, `db/company_scope.go`, `db/task_assets.go`, `db/task_assets_context.go`, `db/asset_dsl.go`, `db/finding_assets.go`, `server/target_fingerprint.go`, `server/sync_scopesentry.go`, `agent/scan_ingest.go`, `agent/bbot_ingest.go`, `db/task_templates.go`, `db/task_categories.go`, `server/task_metadata.go`, `db/task_outcome.go`.

| ID | Candidate requirement | Status |
|---|---|---|
| A111 | Structured asset inventory | Partial — work remains |
| A112 | Organization-level asset ownership | Not located — work remains |
| A113 | Organization-level scope management | Partial — work remains |
| A114 | Assessment-specific asset inventories | Partial — work remains |
| A115 | Asset context summaries | Partial — work remains |
| A116 | Advanced asset filtering | Partial — work remains |
| A117 | Finding-to-asset relationships | Partial — work remains |
| A118 | Asset change history | Not located — work remains |
| A119 | Target identity fingerprinting | Partial — work remains |
| A120 | External asset inventory synchronization | Not located — work remains |
| A121 | Structured scanner-result ingestion | Present, bounded — qualification open |
| A122 | BBOT data ingestion | Not located — work remains |
| A123 | Reusable assessment templates | Partial — work remains |
| A124 | Assessment categorization | Partial — work remains |
| A125 | Assessment metadata management | Present, bounded — qualification open |
| A126 | Assessment outcome tracking | Partial — work remains |

### 9. Coverage, findings and verification

Reference paths: `db/coverage_ledger.go`, `agent/coverage_ledger.go`, `agent/coverage.go`, `web/src/`, `agent/finding_fingerprint.go`, `db/finding_dedup_pool.go`, `db/findings.go`, `agent/finding_workflow.go`, `server/findings_groups.go`, `report/quality.go`, `db/finding_retests.go`, `db/finding_verification.go`, `db/migrations/0007_finding_report_state.sql`, `agent/goals.go`, `agent/terminalreason.go`.

| ID | Candidate requirement | Status |
|---|---|---|
| A127 | Structured coverage ledger | Partial — work remains |
| A128 | Evidence-backed negative results | Partial — work remains |
| A129 | Coverage gap identification | Present, bounded — qualification open |
| A130 | Assessment completeness tracking | Partial — work remains |
| A131 | Asset coverage visualization | Partial — work remains |
| A132 | Stable finding fingerprints | Partial — work remains |
| A133 | Finding deduplication pools | Partial — work remains |
| A134 | Structured finding reasoning | Partial — work remains |
| A135 | Finding review workflows | Partial — work remains |
| A136 | Finding grouping | Partial — work remains |
| A137 | Evidence quality checks | Partial — work remains |
| A138 | Structured retest histories | Partial — work remains |
| A139 | Finding verification state | Present, bounded — qualification open |
| A140 | Finding lifecycle history | Partial — work remains |
| A141 | Report readiness state | Partial — work remains |
| A142 | Goal-to-evidence relationships | Partial — work remains |
| A143 | Unresolved assessment outcome tracking | Partial — work remains |

### 10. Knowledge and skills infrastructure

Reference paths: `knowledge/`, `skills/`, `db/skill_gaps.go`, `db/skill_usage.go`.

| ID | Candidate requirement | Status |
|---|---|---|
| A144 | MITRE ATT&CK knowledge integration | Not located — work remains |
| A145 | CWE weakness classification | Not located — work remains |
| A146 | OWASP WSTG reference integration | Not located — work remains |
| A147 | Structured security knowledge retrieval | Partial — work remains |
| A148 | Source and version tracking | Present, bounded — qualification open |
| A149 | Modular skill definitions | Not located — work remains |
| A150 | Skill registry | Not located — work remains |
| A151 | Skill usage analytics | Not located — work remains |
| A152 | Skill-gap identification | Not located — work remains |
| A153 | Skill version management | Not located — work remains |
| A154 | Third-party skill review and approval | Not located — work remains |
| A155 | Evidence interpretation skills | Partial — work remains |
| A156 | Source-code review assistance | Not located — work remains |
| A157 | Patch comparison assistance | Not located — work remains |
| A158 | Remediation validation guidance | Partial — work remains |
| A159 | Secure knowledge package import | Not located — work remains |

### 11. Browser workspace

Reference paths: `server/sharedbrowser.go`, `server/sharedbrowser_cdp.go`, `server/sharedbrowser_guard.go`, `db/browser_mcp.go`, `extension/`.

| ID | Candidate requirement | Status |
|---|---|---|
| A160 | Integrated browser workspace | Not located — work remains |
| A161 | Operator and AI shared browser context | Not located — work remains |
| A162 | Browser session isolation | Not located — work remains |
| A163 | Browser MCP connectivity | Not located — work remains |
| A164 | Browser evidence recording | Partial — work remains |
| A165 | Screenshot evidence management | Partial — work remains |
| A166 | Browser activity audit | Not located — work remains |
| A167 | Browser session lifecycle management | Not located — work remains |
| A168 | Browser extension integration | Not located — work remains |
| A169 | Browser credential protection | Partial — work remains |

### 12. Operator experience and frontend

Reference paths: `web/src/`, `screenshots/`.

| ID | Candidate requirement | Status |
|---|---|---|
| A170 | Interactive exploration graph | Partial — work remains |
| A171 | Interactive asset graph | Partial — work remains |
| A172 | Real-time assessment activity | Present, bounded — qualification open |
| A173 | AI conversation workspace | Partial — work remains |
| A174 | Agent execution visualization | Partial — work remains |
| A175 | Resource usage dashboard | Partial — work remains |
| A176 | Assessment progress breakdown | Present, bounded — qualification open |
| A177 | Operator questions inbox | Present, bounded — qualification open |
| A178 | Approval history inspection | Present, bounded — qualification open |
| A179 | Evidence-linked finding inspection | Partial — work remains |
| A180 | Traffic search interface | Not located — work remains |
| A181 | Assessment context viewer | Partial — work remains |
| A182 | Historical lesson viewer | Not located — work remains |
| A183 | Skill management interface | Not located — work remains |
| A184 | Model configuration dashboard | Partial — work remains |
| A185 | Provider health dashboard | Partial — work remains |
| A186 | Live backend diagnostics | Present, bounded — qualification open |
| A187 | Assessment archive browser | Not located — work remains |
| A188 | Structured task intervention controls | Present, bounded — qualification open |
| A189 | Internationalization architecture | Not located — work remains |
| A190 | Reusable frontend state management | Partial — work remains |

### 13. Notifications and operator communication

Reference paths: `notify/`, `chatbridge/`, `db/activity_outbox.go`.

| ID | Candidate requirement | Status |
|---|---|---|
| A191 | Central notification service | Not located — work remains |
| A192 | Event-based notification rules | Not located — work remains |
| A193 | Email notifications | Not located — work remains |
| A194 | Telegram notifications | Not located — work remains |
| A195 | Generic webhook notifications | Partial — work remains |
| A196 | Optional enterprise messaging integrations | Not located — work remains |
| A197 | Notification filtering | Not located — work remains |
| A198 | Sensitive-information masking | Partial — work remains |
| A199 | Notification templates | Not located — work remains |
| A200 | Delivery history | Partial — work remains |
| A201 | Durable delivery retries | Partial — work remains |
| A202 | Notification deduplication | Not located — work remains |
| A203 | Operator chat bridge | Not located — work remains |
| A204 | Pending approval notifications | Partial — work remains |
| A205 | Assessment completion notifications | Partial — work remains |
| A206 | Provider failure notifications | Partial — work remains |

### 14. Archiving, backup and storage management

Reference paths: `docs/task-archive-storage.md`, `archivestore/s3.go`, `db/task_archives.go`, `db/task_archives_restore.go`.

| ID | Candidate requirement | Status |
|---|---|---|
| A207 | Complete assessment archival | Not located — work remains |
| A208 | Compressed evidence packages | Not located — work remains |
| A209 | S3-compatible archival storage | Not located — work remains |
| A210 | Encrypted remote archives | Not located — work remains |
| A211 | Archive integrity checksums | Partial — work remains |
| A212 | Upload verification | Not located — work remains |
| A213 | Durable archive transaction journals | Not located — work remains |
| A214 | Interrupted upload recovery | Not located — work remains |
| A215 | Interrupted restoration recovery | Partial — work remains |
| A216 | Orphan archive cleanup | Not located — work remains |
| A217 | Idempotent archive deletion | Not located — work remains |
| A218 | Archive metadata search | Not located — work remains |
| A219 | Archived assessment statistics | Not located — work remains |
| A220 | Storage consumption monitoring | Not located — work remains |
| A221 | Archive storage connectivity diagnostics | Not located — work remains |
| A222 | Configurable retention policies | Not located — work remains |
| A223 | Disaster recovery qualification | Partial — work remains |

### 15. Database and persistence

Reference paths: `db/`, `db/migrations/`, `db/schema.sql`.

| ID | Candidate requirement | Status |
|---|---|---|
| A224 | More modular persistence services | Partial — work remains |
| A225 | Versioned database migrations | Partial — work remains |
| A226 | Database schema compatibility tests | Partial — work remains |
| A227 | Dedicated graph persistence | Not located — work remains |
| A228 | Database query performance telemetry | Not located — work remains |
| A229 | Targeted database indexing | Present, bounded — qualification open |
| A230 | Encrypted sensitive columns | Present, bounded — qualification open |
| A231 | Durable notification outbox | Partial — work remains |
| A232 | Database operation fault-injection tests | Partial — work remains |
| A233 | Optional PostgreSQL backend for enterprise deployments | Not located — work remains |
| A234 | Database backup and restoration validation | Present, bounded — qualification open |
| A235 | Per-engagement data isolation | Partial — work remains |

### 16. Deployment and infrastructure

Reference paths: `Dockerfile`, `install.sh`, `docs/OPS.md`, `docker-compose.yml`, `.github/workflows/release.yml`.

| ID | Candidate requirement | Status |
|---|---|---|
| A236 | One-command installation | Partial — work remains |
| A237 | Automated upgrade management | Not located — work remains |
| A238 | Cross-platform release archives | Partial — work remains |
| A239 | Prebuilt container images | Partial — work remains |
| A240 | Docker Desktop compatibility | Needs proof — source review required |
| A241 | Native systemd deployment | Present, bounded — qualification open |
| A242 | Graceful process shutdown | Present, bounded — qualification open |
| A243 | Startup configuration validation | Present, bounded — qualification open |
| A244 | Startup security self-tests | Partial — work remains |
| A245 | Service readiness diagnostics | Present, bounded — qualification open |
| A246 | Release artifact verification | Present, bounded — qualification open |
| A247 | Pinned container dependencies | Not located — work remains |
| A248 | Protected runtime key directories | Present, bounded — qualification open |
| A249 | Offline installation qualification | Not located — work remains |
| A250 | Reverse proxy deployment profiles | Not located — work remains |
| A251 | Version and build revision reporting | Partial — work remains |
| A252 | Controlled update checks | Not located — work remains |
| A253 | External database deployment profiles | Not located — work remains |

### 17. Testing and engineering quality

Reference paths: `scripts/benchmark/`, `agent/`, `server/`, `db/`, `traffic/`.

| ID | Candidate requirement | Status |
|---|---|---|
| A254 | Adversarial prompt-injection regression tests | Partial — work remains |
| A255 | Untrusted-content boundary tests | Present, bounded — qualification open |
| A256 | Authorization bypass regression tests | Present, bounded — qualification open |
| A257 | Destination-validation tests | Present, bounded — qualification open |
| A258 | Redirect and DNS security tests | Present, bounded — qualification open |
| A259 | Filesystem confinement tests | Present, bounded — qualification open |
| A260 | Secret exposure tests | Present, bounded — qualification open |
| A261 | Evidence provenance tests | Present, bounded — qualification open |
| A262 | Evidence reference integrity tests | Present, bounded — qualification open |
| A263 | Finding deduplication regression tests | Not located — work remains |
| A264 | Coverage completeness tests | Partial — work remains |
| A265 | Agent memory isolation tests | Not located — work remains |
| A266 | Historical lesson correctness tests | Not located — work remains |
| A267 | AI context budget tests | Partial — work remains |
| A268 | Hierarchical budget enforcement tests | Partial — work remains |
| A269 | Provider failure and quota tests | Partial — work remains |
| A270 | Concurrent worker coordination tests | Present, bounded — qualification open |
| A271 | Cancellation and timeout tests | Present, bounded — qualification open |
| A272 | Archive interruption tests | Partial — work remains |
| A273 | Migration integrity tests | Partial — work remains |
| A274 | Browser integration tests | Not located — work remains |
| A275 | Notification delivery tests | Not located — work remains |
| A276 | Ground-truth benchmark fixtures | Partial — work remains |
| A277 | False-positive measurement | Partial — work remains |
| A278 | Assessment coverage measurement | Partial — work remains |
| A279 | AI inference cost measurement | Partial — work remains |
| A280 | Context consumption measurement | Partial — work remains |
| A281 | Regression benchmark reporting | Not located — work remains |
| A282 | Scoped, approval-bound Nemesis IPv4 TCP SYN, UDP and ICMP echo probes | Present, bounded — qualification open |

### Active implementation sequence (all remaining work in scope)

1. Existing Engine V2 completion remains the current priority; do not introduce new exploratory scope to close it. Existing security/evidence obligations remain binding independently.
2. Persistent intelligence: dual graphs, provenance, hypotheses and shared context.
3. AI infrastructure: specialized analytical roles, context optimization, provider reliability, bounded budgets and historical lessons.
4. Evidence infrastructure: integrated acquisition, inspection, coverage and finding quality.
5. Knowledge and browser workspace: approved reference material, skills and isolated browser evidence.
6. Platform integration: notifications, archives, operator experience and frontend integration without redesign.
7. Enterprise qualification: optional PostgreSQL, organization isolation, scalability, comparative benchmarks and deployment qualification.

Highest-value study topics (qualitative, not benchmarks): dual graphs; evidence provenance; shared memory; isolation; evidence-backed coverage; context optimization; historical lessons; provider pooling/budgets; traffic evidence; durable archives. The future architecture is operator workspace → AI intelligence → persistent knowledge → deterministic trust/authorization → Engine V2 → evidence acquisition → forensic verification → platform infrastructure. These are conceptual layers, not new release claims.

**Acceptance rule:** no candidate may be marked implemented or accepted without code-level crosswalk, tests and retained evidence appropriate to its scope. A282 currently has only the one-packet IPv4 subset implemented; full upstream Nemesis protocol and link-layer integration remains open. A01–A282 remain active requirements and must not be dropped or deferred.




## CI efficiency and exact-candidate merge discipline (2026-11-29)

## CI tiers (development, merge, release)

- Keep incremental work in draft PRs. Documentation/UI-only drafts use the primary Python suite and focused security regressions; protected README/dashboard checks still run. Core, authorization, deployment, packaging, workflow, unknown or incomplete change sets run the entire matrix even in drafts. A skipped job is not acceptance evidence.
- Mark the final candidate ready for review to trigger the complete existing CI matrix. Require the **Full merge verification** check and protected-file workflows, all on the current candidate; do not merge a draft or a failed/cancelled/partial run. Pushes to main always run the complete matrix. Manual CI dispatch is full but does not qualify publication.
- Preserve the release workflow and exact-main-push-SHA CI preflight. Final external qualification and operator approval remain separate requirements; green CI does not close qualification gates or determine current operating status.
- Repository administrator must configure main ruleset/required checks and require current base before merge. Until configured, enforce the same checks explicitly before merging. Do not use branch protection bypasses.
- Reuse compatible artifacts/caches only after measured correctness and retention checks; do not remove a test to shorten CI. Keep commits consolidated and avoid triggering repeated runs for trivial edits.


## Future hosted/team data projection — MongoDB Atlas (planned, not core)

WHAXON may later offer an optional MongoDB Atlas projection for hosted/team collaboration: redacted findings indexes, engagement metadata, dashboards, notifications, and cross-engagement search. This is explicitly not a replacement for the local SQLite/evidence/audit system. Raw forensic evidence, secrets, credentials and canonical audit records remain local or in separately controlled evidence storage. The feature is disabled by default, must tolerate Atlas outages without interrupting local operation, and requires explicit redaction, tenant isolation, consent, encryption, private-network and backup/restore qualification before implementation is accepted.
