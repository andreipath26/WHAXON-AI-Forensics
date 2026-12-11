# WHAXON Product Roadmap

The canonical roadmap for the WHAXON platform is documented in **[WHAXON ROAD MAP - WHATS NEXT - FULL SCOPE.md](WHAXON%20ROAD%20MAP%20-%20WHATS%20NEXT%20-%20FULL%20SCOPE.md)** and **[docs/ENGINE_V2_MASTER.md](docs/ENGINE_V2_MASTER.md)**.

---

## Current Delivery State: Full-Scope Implementation Active — HOLD

> **Status — 2026-12-11:** PR #326 merged at `bba4594cee832dda597a7bbd22f30d81709a7250`; its exact PR-head CI run #3768 passed. Main run #3769 exposed a supervised-AI UI readiness race and a too-short synchronous-provider timeout test budget. The current follow-up fixes both; its exact-head CI is the next verification gate. The full roadmap remains in scope and release remains on HOLD.

- **Engine V2 status:** HOLD. Full roadmap implementation and qualification remain active. PR #326 adds the provider, evidence, confinement, and workflow updates described in the full-scope roadmap; it does not close G01–G10.
- **Operator UI:** UI routes and pages exist; complete live wiring, parity, responsive behavior, accessibility, visual acceptance, and end-to-end qualification remain open until evidenced.
- **Security and confinement:** Existing mechanisms require capability-by-capability and deployment qualification against the full roadmap.
- **Enterprise and advanced capabilities:** Multi-tenant SaaS, PTaaS portals, BAS validation, continuous monitoring, and all other roadmap requirements remain active work.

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

## Authoritative Documentation Links

- [Full Master Roadmap](WHAXON%20ROAD%20MAP%20-%20WHATS%20NEXT%20-%20FULL%20SCOPE.md)
- [Engine V2 Master Architecture](docs/ENGINE_V2_MASTER.md)
- [Deployment Gate Ledger](docs/ENGINE_V2_E6_DEPLOYMENT_GATE_LEDGER.md)
- [Release Decision Register](docs/ENGINE_V2_G10_RELEASE_DECISION.md)
- [Operations & Installation Guide](docs/OPERATIONS_MASTER.md)
