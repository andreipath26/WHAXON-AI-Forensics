# WHAXON Product Roadmap

The canonical roadmap for the WHAXON platform is documented in **[WHAXON ROAD MAP - WHATS NEXT - FULL SCOPE.md](WHAXON%20ROAD%20MAP%20-%20WHATS%20NEXT%20-%20FULL%20SCOPE.md)** and **[docs/ENGINE_V2_MASTER.md](docs/ENGINE_V2_MASTER.md)**.

---

## Current Delivery State: Full-Scope Implementation Active; Engine V2 Active and Deployed

> **Current status — 2026-12-28:** Engine V2 is active and deployed per owner confirmation. Full-roadmap implementation remains active, and the ledger records remaining acceptance and qualification work. Those open requirements are not an operational hold on Engine V2. Batch 1’s reconciled source baseline is recorded in the ledger and generated inventory; see [the current baseline inventory](docs/BASELINE_INVENTORY_CURRENT.md) and [the dependency map](docs/BASELINE_DEPENDENCY_MAP_CURRENT.json). The baseline contains 282 ledger requirements, 66 CLI parser entries, 8 API routes, 22 V2 UI templates, 33 adapter modules, 335 test modules, and 6 workflows. All current ledger evidence paths exist. Dependency dispositions are explicit for all rows: 12 independent rows and 270 ordered workstream mappings. These phase mappings are sequencing dependencies, not claims that every A-item directly imports every earlier A-item.

- **Engine V2 status:** Active and deployed per owner confirmation. Full-roadmap implementation and qualification remain active; G01 inventory/lab gate is closed; G02–G10 track open work and do not mean the running engine is on hold.
- **Operator UI:** UI routes and pages exist; complete live wiring, parity, responsive behavior, accessibility, visual acceptance, and end-to-end qualification remain open until evidenced.
- **Security and confinement:** Existing mechanisms require capability-by-capability and deployment qualification against the full roadmap.
- **Enterprise and advanced capabilities:** Multi-tenant SaaS, PTaaS portals, BAS validation, continuous monitoring, and all other roadmap requirements remain active work.
- **Competitor capability parity:** The complete dated capabilities comparison and adopt/improve/implement backlog is in [Part II — Competitor capability parity backlog](WHAXON%20ROAD%20MAP%20-%20WHATS%20NEXT%20-%20FULL%20SCOPE.md#competitor-capability-parity-backlog-2026-12-11); it is now incorporated into this canonical roadmap.

### Current execution rule — strict serial phases

The repository is now governed by [`docs/PHASE_CONTROL.json`](docs/PHASE_CONTROL.json)
and [`docs/PHASE_LOCK.md`](docs/PHASE_LOCK.md). Exactly one delivery phase may be
active. P0 has now passed its complete acceptance and deployment-readiness closeout. P1 is the only active delivery phase; no P2–P8 implementation, branch, PR or agent task may begin until P1 closes through `scripts/phase_guard.py`. This
supersedes older wording in this roadmap and in the engineering execution model
that permitted cross-phase parallelism.

### Batch 1 baseline boundary

Batch 1 is an inventory and reconciliation gate, not an implementation-completion claim. The generated report is the current existence/evidence baseline; it deliberately does not convert source presence into acceptance. Its reconciliation record is [docs/BASELINE_RECONCILIATION_2026-12-22.md](docs/BASELINE_RECONCILIATION_2026-12-22.md). Exact-candidate product qualification remains downstream work.

---

## Phase Summary (Full Roadmap)

| Phase | Description | Status |
|---|---|---|
| **Phase 1** | Baseline Inventory, P0 Census, AST Guard & Direct-Dispatch Fences | **Active; acceptance open** |
| **Phase 2** | Authorization Boundaries, Cryptographic Epochs, Cancellation Fences | **Active; acceptance open** |
| **Phase 3** | Independent Verification State Machine & Retest Reconciliation | **Active; acceptance open** |
| **Phase 4** | Evidence Integrity, Coverage Ledgers, Multi-Format Report Pipeline | **Active; acceptance open** |
| **Phase 5** | Durable Lifecycle, Transactional SQLite Epochs, Crash Recovery | **Active; acceptance open** |
| **Phase 6** | Cross-Client Parity (CLI, TUI, REST, Web) & Shared Service Seams | **Active; acceptance open** |
| **Phase 7** | Complete Core Operator UI Wiring (7 Pages, Zero Mocks) | **Active; acceptance open** |
| **Phase 8** | Full-Scope Release Readiness, Security & Confinement Remediation, Release Decision | **Active; acceptance open** |

---

## AI assurance and evidence workflow adoption

The [adoption backlog](docs/WHAXON_AI_ASSURANCE_ADOPTION.md) maps the 14-tool review to WA01–WA12, with acceptance criteria and links to the existing platform work. Start with offline advisory assurance, then evidence-to-fix lineage, provider and MCP governance, and review-only defensive telemetry.

## Authoritative Documentation Links

- [Full Master Roadmap](WHAXON%20ROAD%20MAP%20-%20WHATS%20NEXT%20-%20FULL%20SCOPE.md)
- [Engine V2 Master Architecture](docs/ENGINE_V2_MASTER.md)
- [Deployment Gate Ledger](docs/ENGINE_V2_E6_DEPLOYMENT_GATE_LEDGER.md)
- [Release Decision Register](docs/ENGINE_V2_G10_RELEASE_DECISION.md)
- [Operations & Installation Guide](docs/OPERATIONS_MASTER.md)
