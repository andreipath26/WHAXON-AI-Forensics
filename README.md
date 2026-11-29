<div align="center">

# WHAXON

**Scope-locked, kernel-confined penetration testing and security validation engine.**

[![CI](https://github.com/andreipath26/WHAXON/actions/workflows/ci.yml/badge.svg)](https://github.com/andreipath26/WHAXON/actions/workflows/ci.yml)
[![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-3776AB?logo=python&logoColor=white)](https://www.python.org/downloads/)
[![License: AGPL-3.0-or-later](https://img.shields.io/badge/license-AGPL--3.0--or--later-blue.svg)](LICENSE)

[Quick Start](#quick-start) · [Features](#features) · [Architecture](#architecture) · [CLI & Web UI](#cli--web-ui) · [Documentation](#documentation) · [Contributing](#contributing)

</div>

---

## Quick Start

Install WHAXON in an isolated virtual environment, initialize local state, run diagnostics, and launch the loopback Web UI (`127.0.0.1:5001`):

```bash
git clone https://github.com/andreipath26/WHAXON.git && cd WHAXON
python3 -m venv .venv && source .venv/bin/activate
pip install -e ".[web]"
whaxon init && whaxon doctor --json
whaxon web
```

Or drive engagements headlessly from the CLI:

```bash
whaxon workflow capabilities
whaxon workflow mission create --id demo-mission --objective "Demo authorized assessment"
whaxon scope --show
```

---

## Features

- **Hard Scope & Authorization Gates** — Every target, host, CIDR, and port tuple is canonicalized and verified against explicit operator-approved scope before any tool process starts. Out-of-scope targets fail closed.
- **Kernel-Level Scanner Confinement** — Scanner child processes run inside transient `systemd` cgroup sandboxes with `IPAddressDeny=any`, exact resolved-IP allowlists, DNS rebinding protection via read-only pinned `/etc/hosts`, and stripped secret/proxy environments.
- **Deterministic Validation & Retesting** — Structured finding parsers, reproducible proof records, and explicit validation workflows verify findings instead of trusting raw scanner banners.
- **Tamper-Evident Evidence Bundles** — Jobs, findings, approvals, and report manifests are persisted in SQLite with SHA-256 integrity seals and exportable Markdown/JSON/HTML/CSV/PDF deliverables.
- **Air-Gapped & Headless First** — Full CLI, REST API (`/api/v2/*`), and durable background worker (`whaxon workflow plan serve-requests`) operate completely offline with zero mandatory cloud dependencies.
- **Operator-Governed AI Advisory** — Optional LLM integrations run behind an isolated egress broker and can only propose workflow plans; AI components never hold direct execution or approval authority.

---

## Architecture

Every assessment task follows a single fail-closed execution pipeline with durable state transitions:

```text
┌─────────┐     ┌──────────┐     ┌─────────────────┐     ┌────────────┐     ┌───────────────┐
│  Scope  │ ──▶ │ Approval │ ──▶ │ Confined Runner │ ──▶ │ Validation │ ──▶ │ Signed Report │
└─────────┘     └──────────┘     └─────────────────┘     └────────────┘     └───────────────┘
 canonicalize    operator gate    systemd cgroup pin      deterministic      SHA-256 sealed
 & epoch check   & lease token    IPAddressDeny=any       proof & triage     MD / JSON / PDF
```

- **Control Plane (`whaxon web` / Gunicorn):** Binds to `127.0.0.1:5001` by default, serves the V2 operator console (`/ui-v2/*`) and JSON API (`/api/v2/*`), and enqueues durable workflow run requests.
- **Execution Plane (`whaxon workflow plan serve-requests`):** Separate foreground worker process that claims queued runs, enforces runtime/cost/rate limits, checks revocation state, and launches confined scanner tasks.
- **Provider Egress Broker (`whaxon-provider-egress.service`):** Optional isolated Unix-socket proxy mediating outbound AI provider requests with revocation checks before connect and before response delivery.

---

## CLI & Web UI

| Surface | Entrypoint | Purpose |
| --- | --- | --- |
| **CLI** | `whaxon --help` | Headless mission/plan authoring, scope management, diagnostics (`whaxon doctor`), jobs, and reports |
| **Web Console** | `whaxon web` | Localhost operator UI at `http://127.0.0.1:5001/ui-v2` (Dashboard, Scope, Approvals, Findings, History, Reports) |
| **Workflow Worker** | `whaxon workflow plan serve-requests` | Durable background execution daemon for systemd or Docker Compose deployments |
| **Desktop / TUI** | `whaxon gui` / `whaxon tui` | Optional desktop and terminal interfaces over the shared core engine |

For production systemd or Docker Compose deployments (`whaxon.service`, `whaxon-workflow-worker.service`, `docker-compose.e5.yml`), see [`INSTALL.md`](INSTALL.md).

---

## Documentation

| Document | Description |
| --- | --- |
| [`QUICKSTART.md`](QUICKSTART.md) | Hands-on walkthrough for first-time setup, scope configuration, and running workflows |
| [`INSTALL.md`](INSTALL.md) | Linux, virtual environment, systemd service, and Docker Compose installation guide |
| [`ROADMAP.md`](ROADMAP.md) | Active roadmap summary and links to the full engineering scope |
| [`docs/README.md`](docs/README.md) | Complete index of architecture, operations, evidence, and governance documentation |
| [`CONTRIBUTING.md`](CONTRIBUTING.md) | Development workflow, coding standards, and pull request expectations |
| [`SECURITY.md`](SECURITY.md) | Responsible vulnerability disclosure policy and authorized-use rules |

---

## Contributing

Contributions are welcome! Read [`CONTRIBUTING.md`](CONTRIBUTING.md) for local setup, static analysis checks (`ruff`, `mypy`), and pull request guidelines before submitting changes.

> **Authorized Use Only:** WHAXON is built exclusively for authorized security assessments, defensive validation, and controlled lab environments. See [`SECURITY.md`](SECURITY.md).

---

## License

WHAXON is licensed under the **GNU Affero General Public License v3.0 or later (`AGPL-3.0-or-later`)**. See [`LICENSE`](LICENSE) for the full text.
