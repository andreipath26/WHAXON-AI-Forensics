<div align="center">

# WHAXON

**Deterministic, Evidence-Led Security Assessment & Vulnerability Management**

*Define scope. Execute under approval. Capture sealed evidence. Verify remediation.*

[![CI](https://github.com/andreipath26/WHAXON-AI-Forensics/actions/workflows/ci.yml/badge.svg)](https://github.com/andreipath26/WHAXON-AI-Forensics/actions/workflows/ci.yml)
[![License: AGPL-3.0-or-later](https://img.shields.io/badge/license-AGPL--3.0--or--later-blue)](LICENSE)
[![Python: 3.11+](https://img.shields.io/badge/python-3.11%2B-3776AB)](pyproject.toml)
[![Status: Engine V2 Active](https://img.shields.io/badge/status-Engine%20V2%20active-emerald)](#project-status)

[Quick Start](QUICKSTART.md) · [Installation](INSTALL.md) · [Capabilities](#capabilities) · [Engine V2](#engine-v2) · [CLI & API](#cli-web-ui--api) · [Roadmap](ROADMAP.md) · [Documentation](#documentation)

</div>

---

## Why WHAXON?

A scanner alert is only a hypothesis. It does not prove exploitability, record what was skipped, or confirm that a fix actually worked.

**WHAXON** is an open-source, operator-led security assessment platform that connects tool execution, scope enforcement, deterministic verification, tamper-evident evidence, reporting, and retesting into a single durable workflow. It separates **observations**, **independently verified findings**, and **unresolved uncertainty**—never treating an AI suggestion or a tool exit code as proof.

> [!IMPORTANT]
> **Operating status (2026-12-23):** Engine V2 and the bug-bounty module are owner-confirmed active and deployed. Full-roadmap implementation and formal external release qualification remain active; see [Project Status](#project-status) and the [A001–A282 implementation ledger](docs/roadmap/implementation-ledger.json) ([CSV](docs/roadmap/implementation-ledger.csv)).

---

## Assessment Lifecycle

```text
  1. Scope & Authorization   ──▶  TargetSet, ScopeManager, programme gates
  2. Plan & Approval         ──▶  Immutable Engine V2 plans + operator sign-off
  3. Bounded Execution       ──▶  Transient systemd/egress confinement, 34 adapters
  4. Evidence & Traffic      ──▶  Encrypted vault, HAR/traffic store, SHA-256 bundles
  5. Verification & Retest   ──▶  FIXED | STILL_VULNERABLE | INCONCLUSIVE
  6. Reporting & Readiness   ──▶  Markdown, HTML, PDF, SARIF, readiness gates
```

---

## Quick Start

### Requirements

- **Python 3.11+** (Linux primary target; `systemd` used for transient unit sandboxing and IP egress confinement).
- External security tools (e.g., `nmap`, `httpx`, `nuclei`, `sqlmap`, `wapiti`) installed separately as needed.
- Explicit authorization for every target in scope.

### Install & Initialize

```bash
git clone https://github.com/andreipath26/WHAXON-AI-Forensics.git
cd WHAXON-AI-Forensics

python3 -m venv .venv
source .venv/bin/activate
pip install -e ".[web]"

whaxon doctor --json
whaxon init
whaxon scope --show
```

### Launch the Web Workspace & Engine V2 CLI

```bash
# Start the local web server (default UI V2 at http://127.0.0.1:5001/ui-v2)
whaxon up

# Inspect registered Engine V2 capabilities & provider readiness
whaxon workflow capabilities

# Create a mission (does not dispatch any scanner)
whaxon workflow mission-create --target https://authorized-target.example --goal "Baseline assessment"
```

---

## Capabilities

| Domain | What WHAXON Provides | Key Implementation |
| --- | --- | --- |
| **Engine V2 Orchestration** | Durable missions, immutable plans, worker queues, transactional SQLite state, leases, cancellation, and recovery | [`core/workflow.py`](src/whaxon/core/workflow.py), [`core/worker.py`](src/whaxon/core/worker.py) |
| **Tool Adapters & Providers** | 34 tool adapters, native V2 recon/verification/retest providers, Nemesis probe contracts, and session/MSF contracts | [`adapters/`](src/whaxon/adapters/__init__.py), [`core/providers.py`](src/whaxon/core/providers.py) |
| **Scope & Confinement** | Target sets, inventory diffing, filesystem sandboxing, process isolation, and network egress confinement | [`core/scope.py`](src/whaxon/core/scope.py), [`core/fs_confinement.py`](src/whaxon/core/fs_confinement.py) |
| **Findings & Deduplication** | Normalized findings, cross-tool deduplication, reasoning records, review workflow, and lifecycle history | [`core/finding_dedup.py`](src/whaxon/core/finding_dedup.py), [`core/finding_review.py`](src/whaxon/core/finding_review.py) |
| **Evidence & Traffic** | Encrypted sensitive vault, atomic evidence sealing, HTTP traffic inspector, HAR codec, and SHA-256 export bundles | [`core/evidence_export.py`](src/whaxon/core/evidence_export.py), [`core/traffic_store.py`](src/whaxon/core/traffic_store.py) |
| **AI Advisory & Safety** | Multi-provider pool & health monitor, hierarchical token/turn budgets, prompt-injection guards, and HITL-only proposals | [`ai/`](src/whaxon/ai/__init__.py) |
| **Reporting & Analytics** | Readiness evaluation, SVG severity charts, tool usage analytics, coverage/FP measurement, and SARIF 2.1.0 import | [`core/report.py`](src/whaxon/core/report.py), [`core/sarif.py`](src/whaxon/core/sarif.py) |
| **Notifications & Bridge** | Central outbox, masked delivery history, Slack/Teams/Telegram/Email/HMAC-webhook payloads, and signed chat bridge | [`core/notification_service.py`](src/whaxon/core/notification_service.py), [`core/operator_chat_bridge.py`](src/whaxon/core/operator_chat_bridge.py) |

---

## Engine V2

Engine V2 replaces ad-hoc subprocess execution with plan-bound, provider-routed execution:

- **Plan & Approval Separation**: Proposals (human or AI-assisted) are persisted for review and never auto-executed.
- **Architectural Boundary**: [`whaxon.core`](src/whaxon/core/__init__.py) and [`whaxon.adapters`](src/whaxon/adapters/__init__.py) are strictly isolated from [`whaxon.ai`](src/whaxon/ai/__init__.py) (enforced by [`tests/test_ai_boundary.py`](tests/test_ai_boundary.py)).
- **AI & MCP**: An MCP bridge (e.g., [Zalmoxis](https://github.com/andreipath26/zalmoxis/tree/main/bridge)) is **transport**, not model inference. AI cannot authorize or dispatch scans autonomously.

---

## CLI, Web UI & API

### Web UI V2 (`/ui-v2`)

WHAXON serves **22 V2 UI pages** ([`ui_v2_dashboard.html`](src/whaxon/interfaces/web/templates/ui_v2_dashboard.html) & [`V2 UI Crosswalk`](docs/V2_UI_MANDATORY_CROSSWALK.md)) backed by live `/api/v2/*` endpoints:

- **Operations**: `/ui-v2` (Dashboard), `/ui-v2/run`, `/ui-v2/approvals`, `/ui-v2/chains`, `/ui-v2/retest`, `/ui-v2/history`
- **Assessment & Evidence**: `/ui-v2/scope`, `/ui-v2/findings`, `/ui-v2/evidence`, `/ui-v2/reports`, `/ui-v2/report`
- **Intelligence & Governance**: `/ui-v2/ai`, `/ui-v2/adapters`, `/ui-v2/monitoring`, `/ui-v2/diagnostics`, `/ui-v2/audit`, `/ui-v2/settings`, `/ui-v2/compliance`, `/ui-v2/ptaas`, `/ui-v2/bas`, `/ui-v2/bug-bounty`, `/ui-v2/threat-intel`

### Selected V2 API Endpoints ([`v2_services_api.py`](src/whaxon/interfaces/web/v2_services_api.py))

- **Analytics & Diagnostics**: `GET /api/v2/analytics/{tools,coverage,fp,telemetry}`, `GET /api/v2/diagnostics/{isolation,platform,confinement,security,lifecycle,daemons}`
- **Findings, Retest & SARIF**: `GET /api/v2/findings/dedup`, `GET|POST /api/v2/findings/review`, `GET|POST /api/v2/retest/history`, `POST /api/v2/sarif/import`
- **Evidence, Traffic & Archives**: `GET|POST /api/v2/evidence/export`, `GET /api/v2/evidence/interpretation`, `GET /api/v2/traffic/{search,inspect}`, `GET /api/v2/archives`, `GET /api/v2/archives/remote`, `GET /api/v2/state/snapshot`
- **AI, Scope, Goals & Notifications**: `GET /api/v2/ai/{synthesis,roles,safety,catalog,history}`, `GET|POST /api/v2/ai/objectives`, `GET|POST /api/v2/scope/targets`, `POST /api/v2/goals`, `GET|POST /api/v2/notifications/dispatch`, `GET /api/v2/notifications/history`

### CLI Highlights

```bash
whaxon findings --dedup --group-by severity --json
whaxon report --readiness
whaxon jobs analytics
whaxon coverage --measure
whaxon evidence <job_id> --export-bundle
whaxon retest --history <finding_id>
whaxon scope --diff-targets targets.json
whaxon vulndb crosswalk sqli
whaxon ai --objectives "scan attack surface"
whaxon ai --telemetry
whaxon doctor --isolation --json
```

---

## Testing & Verification

```bash
# Run core/CLI/API wiring, security headers, documentation integrity, and AI boundary tests
pytest tests/test_end_to_end_core_cli_web_wiring.py tests/test_ai_boundary.py tests/test_documentation_integrity.py tests/test_web_security_headers.py

# Lint and static type checking
ruff check src tests
mypy src
```

---

## Project Status

- **Active & Deployed**: Engine V2 and the bug-bounty module are owner-confirmed active and deployed.
- **Qualification Gates**: Formal external target testing, independent review, manual accessibility review, and production-like install/upgrade/rollback/recovery exercises remain required release qualification steps tracked in [Engine V2 Master](docs/ENGINE_V2_MASTER.md), [Deployment Gate Ledger](docs/ENGINE_V2_E6_DEPLOYMENT_GATE_LEDGER.md), and [Release Decision](docs/ENGINE_V2_G10_RELEASE_DECISION.md).

---

## Documentation

- [Canonical Documentation Index](docs/README.md)
- [Product Roadmap & Full Scope](WHAXON%20ROAD%20MAP%20-%20WHATS%20NEXT%20-%20FULL%20SCOPE.md) · [Roadmap Summary](ROADMAP.md)
- [Quick Start](QUICKSTART.md) · [Installation Guide](INSTALL.md) · [Operations Master](docs/OPERATIONS_MASTER.md)
- [Engine V2 Master](docs/ENGINE_V2_MASTER.md) · [V2 UI Crosswalk](docs/V2_UI_MANDATORY_CROSSWALK.md)
- [Changelog](docs/CHANGELOG.md)

---

## Contributing and Security

See [CONTRIBUTING.md](CONTRIBUTING.md) for development guidelines and [SECURITY.md](SECURITY.md) for vulnerability reporting. Open issues on [GitHub Issues](https://github.com/andreipath26/WHAXON-AI-Forensics/issues).

## License and Responsible Use

WHAXON is licensed under **AGPL-3.0-or-later** ([LICENSE](LICENSE); see [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)). Use WHAXON only on systems and targets for which you hold explicit, verifiable authorization.
