<div align="center">

# WHAXON

> **Scope and repository status — 2026-12-11:** Previously assistant-authored solo-v1.0 completion and HOLD-lift claims do not reduce the requested scope. All roadmap capabilities remain in scope; unsupported or unadmitted states are implementation gaps.
>
> **Repository status — 2026-12-11:** PR #326 is merged at `bba4594cee832dda597a7bbd22f30d81709a7250`. Its exact PR-head CI run [#3768](https://github.com/andreipath26/WHAXON-AI-Forensics/actions/runs/48797655506) passed. Post-merge run [#3769](https://github.com/andreipath26/WHAXON-AI-Forensics/actions/runs/48799650068) exposed two issues: a supervised-AI UI readiness race (Python 3.12) and a timeout regression test whose 0.3-second budget could expire before a synchronous provider began (Python 3.11). This update fixes both; the exact-head CI result for the update is authoritative. Full-roadmap implementation and qualification remain active, and release status remains **HOLD**.

### A001–A282 implementation ledger

Track current source evidence and remaining work in the [machine-readable JSON ledger](docs/roadmap/implementation-ledger.json) or its [CSV export](docs/roadmap/implementation-ledger.csv). The register distinguishes implementation status from acceptance; roadmap work and release qualification remain open.

### Evidence-led security assessment and vulnerability management

**Discover responsibly. Validate independently. Keep the evidence. Verify remediation.**

[![CI](https://github.com/andreipath26/WHAXON/actions/workflows/ci.yml/badge.svg)](https://github.com/andreipath26/WHAXON/actions/workflows/ci.yml)
[![License: AGPL-3.0-or-later](https://img.shields.io/badge/license-AGPL--3.0--or--later-blue)](LICENSE)
[![Python: 3.11+](https://img.shields.io/badge/python-3.11%2B-3776AB)](pyproject.toml)
[![Status: Implementation active](https://img.shields.io/badge/status-implementation%20active-yellow)](#project-status)

[Quick start](QUICKSTART.md) · [Installation](INSTALL.md) · [Features](#capabilities) · [Engine V2](#engine-v2) · [Roadmap](ROADMAP.md) · [Documentation](#documentation) · [Contribute](#contributing-and-security)

</div>

---

## Security findings need more than a scanner alert

A scan can indicate a potential weakness. It does not prove that a vulnerability is exploitable, establish what was actually tested, or demonstrate that remediation worked.

**WHAXON** is an open-source, operator-led platform for **authorized security assessments**. It brings external tool execution, normalized findings, scope checks, supported validation, evidence, reporting, and retesting into a connected, deterministic workflow.

WHAXON is designed for security practitioners, maintainers, and researchers who want to distinguish **observations**, **supported verification results**, and **unresolved uncertainty**—without treating AI output or a tool's exit code as proof.

> [!IMPORTANT]
> **Project status: full-scope implementation active; Engine V2 HOLD.** The previous solo-v1.0 release candidate and HOLD-lift statements were assistant-authored and are superseded. The user directed implementation of all roadmap capabilities. Existing code is partial evidence; no release or deployment is authorized by this README. See [Project status](#project-status).

## At a glance

| Area | What WHAXON provides | Boundary to understand |
| --- | --- | --- |
| **Assessment tools** | Tool catalog, adapters, runner, persisted job records, and supported import paths | Tools require separate installation; catalog presence does not imply readiness |
| **Scope and authorization** | Target scope controls and approval-bound execution on supported paths | Application checks do not replace real engagement authorization or network isolation |
| **Findings** | Normalized observations, correlation, severity data, evidence references, and lifecycle tracking | A detected candidate is not automatically verified; verdicts: FIXED, STILL_VULNERABLE, INCONCLUSIVE |
| **Validation and retesting** | Supported deterministic checks, remediation outcomes, and re-queue capabilities | Unsupported cases remain uncertain or inconclusive |
| **Reports** | Assessment outputs including Markdown, HTML, PDF, and JSON evidence bundles with SHA-256 seal verification | Report completeness depends on captured evidence and actual assessment coverage |
| **Interfaces** | CLI, V2 web pages/routes, TUI and desktop shells | Full control wiring, parity, accessibility, and enterprise/PTaaS workflows remain active implementation work |
| **Engine V2** | Durable missions, plans, worker queues, provider routing, budgets, approvals, audit, and recovery controls on implemented paths | Transactional SQLite epochs, per-attempt isolation and egress rules need complete capability coverage and exact-candidate qualification |
| **AI advisory** | Review-only plan suggestions and a durable mission-linked advisory ledger | An MCP relay is **not** model inference; AI cannot authorize or dispatch scans |

## How WHAXON approaches an assessment

```text
     Define engagement and authorized target scope
                         │
                         ▼
             Select supported capabilities
                         │
                         ▼
         Execute approved assessment steps
                         │
                         ▼
            Capture findings and raw evidence
                         │
                         ▼
         Independently validate where supported
                         │
                         ▼
             Report results and coverage gaps
                         │
                         ▼
                Remediate and retest
```

The goal is **traceable security decisions**, not the largest possible number of alerts. WHAXON distinguishes what a tool observed from what a supported check confirmed, and keeps unsupported claims visible rather than silently upgrading them to facts.

## Quick start

### Requirements

- **Python 3.11 or newer**; Linux is the primary supported target. Systemd is required for transient unit sandbox confinement and IP egress filtering.
- Git and a Python virtual environment.
- Any external security utilities you intend to use, installed and configured **separately**.
- Authorization to assess the target system or a controlled lab.

### Install for evaluation

```bash
git clone https://github.com/andreipath26/WHAXON.git
cd WHAXON

python3 -m venv .venv
source .venv/bin/activate
pip install -e ".[web]"

whaxon doctor --json
whaxon init
whaxon scope --show
```

For detailed platform prerequisites and systemd service deployment, see [INSTALL.md](INSTALL.md) and the [operations guide](docs/OPERATIONS_MASTER.md).

### Open the local workspace

```bash
whaxon web
```

Open **[http://127.0.0.1:5001/ui-v2](http://127.0.0.1:5001/ui-v2)** in your browser. Default local credentials: `whaxon` / `whaxon`.

> [!NOTE]
> WHAXON enforces strict loopback listener boundaries (`127.0.0.1:5001`). Exposing WHAXON on external network interfaces requires TLS certificates (`WHAXON_TLS_CERT`, `WHAXON_TLS_KEY`) or explicit `WHAXON_ALLOW_INSECURE_HTTP=1` in isolated container environments.

### Explore the Engine V2 workflow service via CLI

```bash
# Display available registered capabilities and provider readiness
whaxon workflow capabilities
whaxon workflow providers

# Create a mission (does not run a scanner)
whaxon workflow mission create \
  --id lab-assessment \
  --objective "Authorized assessment of a controlled lab"

# Inspect all workflow subcommands
whaxon workflow --help
```

**Execution is deliberately separate from planning.** The V2 service requires persisted plans, appropriate approvals, and an eligible worker. Creating a mission, viewing a provider, or accepting an AI suggestion does not start an assessment.

For workflow details, see [QUICKSTART.md](QUICKSTART.md) and the [Engine V2 architecture](docs/ENGINE_V2_MASTER.md).

## Capabilities

The repository contains a growing Engine V2 capability registry, 25 cataloged security tools, CLI commands, and multiple operator interfaces. Counts and listed implementations are inventory snapshots, not proof of readiness or roadmap completion. Full-scope implementation and acceptance remain active.

### 1. Engine V2 durable orchestration and governance

- **Immutable DAG workflow plans:** SHA-256 content-hashed plans (`workflow.py`, `scheduler.py`, `store.py`) with task dependency graphs, persistent missions, and deterministic plan proposals.
- **Evidence-bound follow-up proposals:** Structured follow-up suggestions linked to observed findings, with cascading cancellation when upstream tasks change or are revoked.
- **Per-task approval binding and revocation:** Approvals bind to `(plan_id, task_key, plan_digest)` plus the active scope authorization epoch, with immediate mid-flight cancellation and process termination on revocation.
- **Durable worker queue and crash recovery:** Persistent SQLite run queue (`claim`, `heartbeat`, fencing tokens, `finish`, `serve-requests` daemon) with recovery from sealed outputs and conservative manual-reconciliation requirements for uncertain side-effecting capabilities (such as `sqlmap`, `commix`, `nemesis`, verification probes, and session operations).
- **Tightening-only execution budgets:** Monotonic micro-USD cost caps, cumulative runtime limits, absolute deadlines, and claim rate-limit spacing.
- **Transactional outbox and tamper-evident audit trail:** Event inbox/outbox with durable acknowledgements (`event-inbox`, `event-ack`) and verifiable append-only audit snapshots (`audit`, `audit-snapshot`, `audit-verify`).

### 2. Registered Engine V2 capabilities (partial implementation inventory)

Every capability is registered in the V2 provider registry (`whaxon workflow capabilities`) with explicit target types, input schemas, impact levels, and scope policies. **WHAXON does not bundle or guarantee every external tool listed in its catalog**—external CLI scanners require separate installation and explicit approval.

#### Admitted CLI providers (16 tools · 32 capability IDs)

Each admitted CLI scanner is registered under both its `tool.<id>` identifier and its semantic operation ID:

| Tool | Semantic Capability ID | Accepted Targets | Network Scope Mode |
| --- | --- | --- | --- |
| `nmap` (`tool.nmap`) | `network.services.discover` | `hostname`, `ip` | `pinned_network` supported |
| `nikto` (`tool.nikto`) | `web.server.audit` | `hostname`, `ip`, `url` | `pinned_network` supported |
| `gobuster` (`tool.gobuster`) | `web.directories.enumerate` | `hostname`, `ip` | `pinned_network` supported |
| `ffuf` (`tool.ffuf`) | `web.paths.fuzz` | `url` | `pinned_network` supported |
| `nuclei` (`tool.nuclei`) | `web.templates.assess` | `url` | `pinned_network` supported |
| `sqlmap` (`tool.sqlmap`) | `web.sql_injection.assess` | `url` | `pinned_network` supported |
| `commix` (`tool.commix`) | `web.command_injection.assess` | `url` | `pinned_network` supported |
| `wpscan` (`tool.wpscan`) | `web.wordpress.audit` | `url` | `pinned_network` supported |
| `arjun` (`tool.arjun`) | `web.parameters.discover` | `url` | `pinned_network` supported |
| `whatweb` (`tool.whatweb`) | `web.technologies.fingerprint` | `url` | `pinned_network` supported |
| `netexec` (`tool.netexec`) | `network.smb.enumerate` | `hostname`, `ip` | `pinned_network` supported |
| `whois` (`tool.whois`) | `domain.registration.lookup` | `hostname`, `ip` | Standard scoped network |
| `dig` (`tool.dig`) | `dns.records.query` | `hostname` | Standard scoped network |
| `dnsrecon` (`tool.dnsrecon`) | `dns.records.enumerate` | `hostname` | Standard scoped network |
| `theharvester` (`tool.theharvester`) | `osint.domain.contacts.search` | `hostname` | Standard scoped network |
| `hydra` (`tool.hydra`) | `credentials.authentication.audit` | `hostname`, `ip` | `pinned_network` supported |

#### Native built-in V2 recon providers (11 capabilities — no external scanner binary required)

| Capability ID | Provider | Accepted Targets | Scope Mode |
| --- | --- | --- | --- |
| `dns.recon.passive` | `whaxon.recon.dns` | `hostname` | `dns_query` |
| `dns.recon.full` | `whaxon.recon.dns_full` | `hostname` | `dns_query` |
| `tls.certificate.inspect` | `whaxon.recon.tls_cert` | `hostname` | `pinned_network` |
| `web.recon.passive` | `whaxon.recon.https` | `hostname`, `ip` | `pinned_network` |
| `web.recon.headers` | `whaxon.recon.headers` | `hostname`, `ip` | `pinned_network` |
| `web.recon.tech` | `whaxon.recon.tech` | `hostname`, `ip` | `pinned_network` |
| `web.recon.cookies` | `whaxon.recon.cookies` | `hostname`, `ip` | `pinned_network` |
| `web.recon.waf` | `whaxon.recon.waf` | `hostname`, `ip` | `pinned_network` |
| `web.recon.redirect_observe` | `whaxon.recon.redirect_observe` | `hostname`, `ip` | `pinned_network` |
| `web.recon.robots` | `whaxon.recon.robots` | `hostname`, `ip` | `pinned_network` |
| `web.recon.security_txt` | `whaxon.recon.security_txt` | `hostname`, `ip` | `pinned_network` |

All 10 standalone `ReconRunner` checks (`dns`, `dns_full`, `ssl`, `headers`, `tech`, `cookies`, `waf`, `redirects`, `robots`, `security_txt`) now have dedicated Engine V2 providers alongside the single-request bundled `web.recon.passive` profile.

#### Independent verification and retest providers (12 capabilities)

- **SQL injection:** `tool.verify_sqli`, `tool.retest_sqli`
- **Cross-site scripting (XSS):** `tool.verify_xss`, `tool.retest_xss` (with executable-context verification)
- **OS command injection:** `tool.verify_cmdi`, `tool.retest_cmdi` (shell-evaluated canary marker proof)
- **HTTP header and cookie observations:** `tool.verify_http_observation`, `tool.retest_http_observation`
- **TCP open-port observations:** `tool.verify_open_port`, `tool.retest_open_port` (IP literal or IP-literal URL)
- **TLS certificate observations:** `tool.verify_tls_observation`, `tool.retest_tls_observation` (IP literal or IP-literal URL)
- **Execution model:** Runs in isolated, killable child processes with per-request parent IPC scope/authorization checks, curated reference payloads (`sql_injection`, `xss`, `command_injection`, `lfi_rfi`, `ssrf`, `crlf`), request-context replay, and explicit verdicts (`verified`, `still_vulnerable`, `fixed`, `candidate` / `inconclusive`). A process exit code, scanner alert label, or AI confidence score alone is never treated as proof.

#### Nemesis packet crafting and injection — implementation active

- **Typed packet workflow:** `network.packet.inject` (`whaxon.nemesis`, `high`) binds a canonical IPv4 target and accepts typed DNS, DHCP, ICMP, IGMP, generic IP, OSPF, RIP, TCP, and UDP fields. Payload, IP-option, TCP-option, and L2 frame fields are validated and task-staged; the CLI accepts a UTF-8 JSON packet spec with a 100 KB input cap.
- **Confinement and evidence:** The branch provisions a task-specific systemd slice and BPF egress boundary with a kernel packet counter for supported exact flow policies. L2 ARP/RARP policies pin interface, MACs, EtherType, ARP target and operation. Per-packet invocation rechecks the approved task immediately before dispatch. Findings record generator activity and never claim target receipt or response.
- **Active implementation gaps:** Source now attaches exact L2 IPv4 protocol/port tuples and ARP/RARP operation rules to the shared kernel packet budget. Reconcile all upstream Nemesis modes and options against typed plans, policy, UI and evidence; target-host BPF/systemd runtime qualification remains open.

#### V2 session providers (8 capabilities)

- **Metasploit fixed session operations (`whaxon.session.msf`):** `session.msf.sysinfo` (`high`, meterpreter), `session.msf.getuid` (`high`), and `session.msf.hashdump` (`critical`, meterpreter). Requires loopback-bound Metasploit RPC, matching live peer host, active scope, exact plan approval, and manual reconciliation.
- **SMB fixed/bounded session operations (`whaxon.session.smb`):** `session.smb.shares` and `session.smb.list` (`high`, strict share-name allowlist regex), plus `session.smb.secretsdump` (`critical`, fixed `default_remote` or `ntds_ntlm` mode). The password stays in `WHAXON_SMB_PASS` and is sent over stdin; the domain stays in `WHAXON_SMB_DOMAIN`; neither appears in plan inputs or argv. Secretsdump is pinned to approved TCP/445 and requires exact critical-impact approval. Sensitive extracted hashes remain task-linked forensic evidence.
- **Plan-bound command sessions (`whaxon.session.command`):** `session.ssh.command` and `session.wmi.command` (`critical`). Commands are immutable plan inputs and require exact task approval; SSH/WMI dispatch is scope-checked and confined to the pinned target through transient systemd egress rules. SSH agent/key configuration and WMI passwords remain operator-managed, never in the plan. Command/output provenance is sealed as remote-command observation evidence.

#### Controlled-lab initial access provider (1 gated capability)

- `lab.initial_access.samba_usermap` (`whaxon.msf.metasploitable-lab`): Disabled by default; strictly gated behind `WHAXON_ENABLE_V2_LAB_INITIAL_ACCESS=1` and pinned to the fixed controlled-lab target `172.28.0.10`.

### 3. Remaining catalog and transport integrations

The packaged `src/whaxon/data/tools.json` contains 25 tool entries. Each registered provider must be separately installed and qualified before it can run; these requirements are not owner-approved exclusions:

- `hydra`: V2 capability `tool.hydra` and semantic operation `credentials.authentication.audit` now include typed service-specific module options, bounded runtime/attempts, secret-source pinning, redaction, and digest evidence. Credential modes include catalog wordlist, single-user/password-list, user/password lists, combo file, generated mask, and SSH private key. Complete upstream module parity and explicit plan-bound HTTP proxy destination scope remain active work.
- `impacket`: `session.smb.secretsdump` is plan-bound with default remote and NTDS NTLM modes, environment-only credentials, TCP/445 scope, encrypted task-linked output, and partial-output evidence. Named SMB share/list operations are also registered. Complete remaining named Impacket operations, including bounded WMI DCOM/RPC port handling, with typed inputs, authorization, confinement, output handling, and evidence.
- `ssh_cmd` and `wmi_exec`: route through `session.ssh.command` and `session.wmi.command` with provider inventory and operator lifecycle controls. WMI plans now carry an explicit bounded DCOM/RPC port range enforced by the per-attempt nft/BPF boundary. Verify the negotiated client traffic and range behavior in end-to-end qualification; cross-client parity remains open.
- `echo`: now admitted as `tool.echo` and `testing.fixture.echo`; its parser records a non-security local fixture result for execution-pipeline qualification.
- Existing import/offline adapters include Burp Suite XML, HAR, offline NTLM cracking, and pivot tracking; each requires an explicit V2 ingestion or analysis workflow if it is part of the advertised product surface.

### 4. Scope enforcement, confinement, and forensic integrity

- **Fail-closed `ScopeManager`:** Defaults to RFC 1918 + loopback rules; supports IP/CIDR, exact and wildcard hostnames, out-of-scope precedence, DNS pinning (`resolve_for_execution`), non-public IP denial for hostname-only rules, canonicalization, authorization epochs, and a tamper-evident override audit log.
- **Linux systemd scanner confinement:** Runs pinned CLI scanners inside transient `systemd-run --system` units with `IPAddressDeny=any`, exact `IPAddressAllow` pinned targets, explicit port-tuple enforcement (`port_filter.py`), `RestrictAddressFamilies=AF_INET AF_INET6`, bind-mounted per-task `/etc/hosts` and `/dev/null:/etc/resolv.conf`, `InaccessiblePaths`, `NoNewPrivileges=yes`, empty `CapabilityBoundingSet`, unprivileged user execution, and sanitized child environments.
- **Isolated AI Provider Egress Broker:** Routes external LLM requests through a Unix domain socket enforcing `SO_PEERCRED` UID checks, single-use HMAC capability tokens backed by a SQLite nonce store, request SHA-256 digests, public-IP pinning, connect-time Core IPC revalidation, 16 MiB payload and wall-clock bounds, and immediate socket termination on revocation.
- **Cryptographic evidence sealing:** Deterministic SHA-256 sealing of job/provider outputs, evidence chain-of-custody verification, and verifiable report manifests.

### 5. AI advisory, operation modes, finding correlation, and vulnerability intelligence

- **3 human-in-the-loop operation modes (persisted globally in `settings.json`, overridable per mission across Core, CLI, Web API, and Web UI V2):**
  - `manual` (**Human-Operated**): Operator drives all workflows directly; AI workflow proposals and supervised AI sessions fail closed.
  - `assisted` (**AI-Assisted Copilot**, default): Operator drives the workflow and may request bounded single-step Engine V2 AI plan proposals on demand (`whaxon ai`, `POST /api/v2/ai/proposals`). Every saved plan requires explicit human review, approval, and run submission.
  - `supervised` (**Supervised AI — Iterative Human-in-the-Loop**): Operator supplies an objective, authorized target, and mission; AI iteratively drafts bounded Engine V2 workflow steps from the prompt and integrity-verified sealed Engine V2 evidence (`whaxon ai --supervised-*`, `/api/v2/missions/<id>/supervised-ai/*`, `/ui-v2/ai`), pausing for explicit human review, approval, and execution before every phase or task.
  - **Hard safety invariant across all 3 modes:** AI never grants approvals (`approval_granted: false`), never submits or dispatches execution (`execution_submitted: false`), never modifies scope or mission budgets, and stays strictly bounded to installed, selected, moderate-impact fixed-argument Engine V2 capabilities.
- **5 AI backends (advisory-only):** Offline deterministic rule-based planner (`rules`) plus broker-authorized LLM backends for OpenAI, Anthropic, Google Gemini, and Ollama.
- **Reviewable kill-chain planning:** Phase-gated planning with `ask_human` checkpoints, token/cost estimation, objective feasibility analysis, prior-run context loading, and conversion into Engine V2 plan proposals (AI cannot authorize or dispatch scans directly).
- **8 deterministic correlation rules:** `web_service`, `exposed_service`, `weak_credential`, `web_vuln`, `weak_tls`, `recon_activity_burst`, `vulnerable_service`, and `web_login_surface`.
- **Enrichment and vulnerability utilities:** CVSS severity resolution with explicit `severity_source`, CWE/remediation/business-impact enrichment, local SQLite VulnDB (`whaxon vulndb`), CVE lookup (`whaxon cve`), `searchsploit` lookup (`whaxon lookup`), tool suggestions (`whaxon suggest`), and the complete **Bug Bounty subsystem** (`whaxon bounty`, `/ui-v2/bug-bounty`): SSRF-hardened YesWeHack/HackerOne/Bugcrowd policy ingestion & activation, append-only `O_APPEND` override log, HAR-based differential session analysis (IDOR/BOLA), AST-safe business-logic invariant engine, observed workflow state-machine inference, redacted override-checked submission reports (`yeswehack`, `hackerone`, `bugcrowd`, `md`, `json`), and HITL-enforced Engine V2 plan proposal gating (`--propose-v2`).

### 6. Forensic reporting and evidence exports

- **Multi-format report generation (`whaxon report`):** Markdown, JSON, self-contained HTML with charts, and PDF (via `pandoc` + `weasyprint`).
- **Granular exports:** Per-job CSV, JSON, and raw stdout/stderr downloads; sealed single-finding JSON export; and evidence-bound V2 plan and multi-stage mission reports.
- **Coverage and chain-of-custody verification:** Explicit coverage gap tracking (`whaxon coverage`) and deterministic SHA-256 report manifest generation and verification (`whaxon evidence`).

### 7. Operator interfaces

- **CLI (30 top-level commands):** `workflow`, `setup`, `doctor`, `install`, `init`, `up`, `down`, `serve`, `web`, `tui`, `gui`, `state`, `scope`, `bounty`, `recon`, `run`, `jobs`, `findings`, `evidence`, `coverage`, `validate`, `retest`, `report`, `burp-import`, `ai`, `suggest`, `msf`, `cve`, `vulndb`, and `lookup`.
- **Web UI V2 (`/ui-v2`, 23 page routes):**
  - *Existing operator workspaces:* `dashboard`, `scope`, `run`, `approvals`, `findings`, `history`, `reports` (`report`), `evidence`, `retest`, `chains`, `diagnostics`, `adapters`, `audit`, `ai`, `settings`, and `bug-bounty`; full control wiring, parity and acceptance remain active.
  - *Current read-only enterprise surfaces; full implementation remains active work:* `monitoring`, `bas`, `compliance`, `ptaas`, and `threat-intel`.
  - *Security posture:* Retired legacy mutation endpoints return HTTP 410/409; fail-closed non-loopback authentication, rate limiting, and optional TLS enforcement.
- **Terminal UI (TUI):** Textual interface (`whaxon tui` / `whaxon-tui`) with V2 workflow management, AI runs viewer, scope confirmation, and report export picker.
- **Desktop GUI:** PySide6 shell (`whaxon gui` / `whaxon-gui`) with embedded server management and legacy direct execution disabled by default.

### 8. Setup, diagnostics, and deployment

- **Environment and tool readiness:** `whaxon doctor --verify`, dependency drift/snapshot auditing, and an approval-gated curated tool installer (`whaxon install` / `whaxon setup`).
- **Production Linux deployment:** Hardened systemd units (`whaxon.service`, `whaxon-workflow-worker.service`, `whaxon-provider-egress.service`) and paired E5 Docker Compose web/worker stack (`docker-compose.e5.yml`).
- **Controlled-lab validation:** Fixed G01 Docker Compose lab harness (`docker-compose.g01-lab.yml`) for end-to-end Engine V2 verification.

## Engine V2

Engine V2 provides a single, durable workflow authority used across all client interfaces and background workers.

**Key foundations include:**

- **Mission and plan lifecycle:** versioned workflow plans, dependency graphs, task progress, and durable queued run requests.
- **Controlled execution & confinement:** systemd `--system` transient units, pinned network policy, port boundary filtering, fail-closed privilege checks, and revocation IPC signals are implemented on selected V2 paths; per-capability and target-host qualification remain open.
- **Recovery and accountability:** persistent attempts, worker leases, transactional SQLite epochs, audit outbox queues, and conservative reconciliation of uncertain provider effects.
- **Reviewable AI boundary:** constrained proposals and mission-linked advisory messages that **cannot authorize or directly execute** a security operation.

See the [Engine V2 master reference](docs/ENGINE_V2_MASTER.md), [product roadmap](ROADMAP.md), and [release decision register](docs/ENGINE_V2_G10_RELEASE_DECISION.md).

### AI and MCP: communication is not inference

WHAXON explores a **model-API-key-free communication path** inspired by the [Zalmoxis MCP bridge](https://github.com/andreipath26/zalmoxis/tree/main/bridge):

- **MCP + OAuth** can let a compatible, authenticated AI agent exchange scoped messages with a service without using a **model API key** for the transport.
- **Inference** still requires an actual model: a supported, signed-in provider application capable of receiving a request and returning a result, or a locally hosted runtime.
- External AI recommendations remain **untrusted advisory input**. They cannot grant scope, approve a workflow, verify a finding, or dispatch security tools.

## Project status

| Milestone | Status |
| --- | --- |
| Core package, CLI and assessment primitives | **Implemented in part; full roadmap acceptance open** |
| Scope canonicalization and approval gates | **Implemented in part; full acceptance open** |
| Findings, reporting, and evidence manifest verification | **Implemented in part; full acceptance open** |
| Shared Engine V2 workflow service | **Implemented in part; full acceptance open** |
| Systemd transient unit confinement and egress filtering | **Implemented in part; full qualification open** |
| V2 operator web workspace | **Pages/routes exist; full wiring and UI acceptance open** |
| Full-scope release decision | **HOLD — implementation and qualification open** |
| Enterprise SaaS / PTaaS / BAS features | **Active implementation work** |

The repository remains on **HOLD for release** while the full roadmap and qualification gates remain open. PR #326 and its passing exact-head CI are implementation evidence, not release acceptance. Consult the current [full-scope roadmap](WHAXON%20ROAD%20MAP%20-%20WHATS%20NEXT%20-%20FULL%20SCOPE.md), [deployment gate ledger](docs/ENGINE_V2_E6_DEPLOYMENT_GATE_LEDGER.md), and [release decision](docs/ENGINE_V2_G10_RELEASE_DECISION.md). For evidence and gate details, consult the [deployment gate ledger](docs/ENGINE_V2_E6_DEPLOYMENT_GATE_LEDGER.md) and [release decision](docs/ENGINE_V2_G10_RELEASE_DECISION.md).

## Documentation

| Resource | Purpose |
| --- | --- |
| [Quick start](QUICKSTART.md) | 5-minute setup and basic usage guide |
| [Installation guide](INSTALL.md) | Platform prerequisites, virtual environments, systemd units, Docker |
| [Product roadmap](ROADMAP.md) | Canonical roadmap summary and delivery trajectory |
| [Operations guide](docs/OPERATIONS_MASTER.md) | Dependencies, local services, hardening, and deployment |
| [Engine V2 master](docs/ENGINE_V2_MASTER.md) | Architecture, lifecycle, safeguards, and integration specifications |
| [Deployment gate ledger](docs/ENGINE_V2_E6_DEPLOYMENT_GATE_LEDGER.md) | G01–G10 non-waivable release gate records |
| [Release decision register](docs/ENGINE_V2_G10_RELEASE_DECISION.md) | Formal release decision and authorization records |
| [Changelog](docs/CHANGELOG.md) | Development history |
| [Contributing](CONTRIBUTING.md) | How to propose and submit changes |
| [Security policy](SECURITY.md) | How to disclose a vulnerability privately |
| [Third-party notices](THIRD_PARTY_NOTICES.md) | External component licensing |

## Contributing and security

Contributions from security engineers, maintainers, researchers, technical writers, and testers are welcome, especially for **correctness, evidence integrity, responsible assessment workflows, integration reliability, accessibility, and reproducible tests**.

Please read [CONTRIBUTING.md](CONTRIBUTING.md) before opening a pull request; the repository uses a contributor license agreement (CLA). Use [GitHub Issues](https://github.com/andreipath26/WHAXON/issues) for bugs or proposals **that do not contain sensitive vulnerability details**.

**Security disclosures:** do not report an exploitable WHAXON vulnerability in a public issue. Follow [SECURITY.md](SECURITY.md) for the private reporting process.

## License and responsible use

WHAXON's source code is licensed under **[AGPL-3.0-or-later](LICENSE)**. Separate commercial licensing may be available; third-party components retain their own licenses and terms. See [third-party notices](THIRD_PARTY_NOTICES.md).

Use WHAXON only against systems you own or have **explicit authorization** to assess. Maintain appropriate network and organizational safeguards. Scope controls, AI-generated suggestions, and validation tools do not replace professional judgment or independently obtained authorization.

---

<div align="center">

**WHAXON — from security observations to defensible evidence.**

[Explore the roadmap](ROADMAP.md) · [Report a bug](https://github.com/andreipath26/WHAXON/issues) · [Read the security policy](SECURITY.md)

</div>
