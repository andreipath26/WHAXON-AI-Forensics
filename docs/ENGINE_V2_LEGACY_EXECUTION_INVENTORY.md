# Engine V2 execution-path inventory — current main snapshot after PR #331 (2026-12-11)

> **Status — 2026-12-23:** Engine V2 is active and deployed per owner confirmation. Full-roadmap implementation and qualification work remain active. No catalog, adapter, transport, protocol mode, or workflow capability is owner-approved for exclusion or deferral; open gaps do not put the engine on hold. The current execution-boundary slice is reconciled below; broader acceptance remains open.

> **Current source state — reconciled at `109bca9c` (2026-12-23):** The exact migration-slice reconciliation is recorded in [ENGINE_V2_MIGRATION_SLICE_COMPLETION_MATRIX.md](ENGINE_V2_MIGRATION_SLICE_COMPLETION_MATRIX.md). The implementation ledger remains the authority for the wider roadmap and qualification state; this document does not close broader gates.

> **Historical execution-path snapshot — 2026-11-23, PR #268, source 27faf26ecb20f5b22dad33fab031c240fbfcf47e:** The following route and CLI dispositions describe that source snapshot only. At that time, the listed web compatibility endpoints returned HTTP 410, the human-resolution endpoint returned HTTP 409, and legacy CLI dispatch paths were classified as stated below. Preserve these records as historical behavior; do not use them to classify the current source. Current classifications are reconciled below against `109bca9c`.

---

# Engine V2 legacy execution inventory

## Current-source reconciliation for the completed migration slice

The current source no longer treats the AI executor, AI bridge, rules provider,
desktop GUI, or MSF port-forward/pivot HTTP handlers as direct legacy execution
owners. They are proposal or workflow clients, and their external work is
owned by the durable Engine V2 scheduler/provider path. The exact boundary,
source evidence, and remaining limitations are maintained in
[ENGINE_V2_MIGRATION_SLICE_COMPLETION_MATRIX.md](ENGINE_V2_MIGRATION_SLICE_COMPLETION_MATRIX.md).

This correction does **not** mean that all session capabilities, provider
effects, client parity, or release qualification are complete. Unsupported
operations remain unavailable, and all broader roadmap gates remain open.

This inventory records Python callsites that invoke `run_tool` or
`run_in_session` directly. The exact API decorator census is pinned in the same guard; its current expected mapping contains 145 API method/path bindings. It is guarded by
`tests/test_engine_v2_legacy_callsite_inventory.py`: adding, removing, or moving
a callsite requires reviewing its execution path and updating the classification.

> **Historical inventory evidence — main source `f32ce0913d460f046f6d984ec54a1f7f5d775409` (2026-11-21):** the guarded census pins runner calls, recon/validation/retest service calls, API route method/handler pairs, UI route handlers, packaged catalog transports, V2 catalog admission and semantic aliases. PR #226's exact head passed CI (20/20), README freeze, and dashboard acceptance before merge. This census includes the explicit compatibility/disposition ledger and a regression for cancellation after a real provider side effect; focused local tests confirmed the outcome remains uncertain and cannot be replayed. This is source/callsite and bounded-test coverage, not full UI or cross-client acceptance. The 808-control UI inventory is separately recorded in [the UI crosswalk](V2_UI_MANDATORY_CROSSWALK.md).

> **Historical draft-branch inventory extension — 2026-11-20:** all 12 non-admitted catalog entries now have explicit solo-V1.0 dispositions. The inventory guard pins 60 direct process/network callsite locations and verifies their source files are named in this document; the focused inventory suite passes **9/9** locally. Exact-head hosted CI for the draft branch is still running. Dynamic/reflection-based effects and complete per-control/UI workflow acceptance remain outside this static guard.

## V2 release surface and legacy compatibility disposition

For the current solo release scope, a V2 task is one created from a persisted
V2 plan, authorized against current scope and exact task approval, and dispatched
by the supervised workflow worker through the bound provider. Proposal creation
does not dispatch. Provider registration or catalog admission does not mean the
provider is installed, executable, smoke-tested, lab-accepted, or deployment-
ready; those readiness states remain separate.

| Surface | Current disposition for V2 release | Boundary |
| --- | --- | --- |
| V2 catalog tools | The repository catalog contains 26 IDs. The table below records each ID's current V2 implementation state and transport; generic fixed-argument catalog bindings are listed in the semantic-operation crosswalk, while session and specialized providers have their own contracts. | Catalog presence or provider binding does not establish installation, readiness, qualification, or release acceptance. Scope, plan-bound approval, and provider-specific lifecycle checks still apply. |
| V2 verification | `tool.verify_sqli`, `tool.retest_sqli`, `tool.verify_xss`, `tool.retest_xss`, `tool.verify_http_observation`, and `tool.retest_http_observation` are the bounded HTTP verification operations. | V2-sealed source evidence and separate plan approval required. Provider smoke/lab/end-to-end acceptance flags remain false in the provider inventory. |
| V2 recon | Only the fixed, explicitly listed V2 recon proposals/providers are in scope. | No full legacy parity. Aggregated `headers`, `tech`, `cookies`, and `waf` checks bind to the same fixed HTTPS profile task, which emits those observations in one request. Redirect handling is first-hop only. |
| V2 clients | CLI workflow commands, TUI workflow screen, V2 API, and `/ui-v2` are clients of shared Core services. | UI route presence does not close per-control wiring or full client-parity acceptance. |
| Legacy direct execution | Retired at exposed web and CLI entry points; implementation callsites remain inventoried. | Web `/api/run` and `/api/ai/run` return 410; `run --legacy` and `recon --legacy` exit before dispatch; `ai --legacy` and legacy resume exit before state/provider access. None can be presented as V2 workflows. |
| Session transports | Metasploit inspection/network operations, SMB, SSH, and WMI are routed through typed V2 providers. | Provider-specific authorization, scope, confinement, secret handling, evidence, reconnect and recovery requirements apply. The repository-supported MSF surface is fully typed; external qualification remains open. |

This inventory records current implementation but does not limit the requested scope. The repository-supported MSF client surface is now brought through the shared V2 lifecycle with typed plans, current authorization, bounded execution, cancellation, redacted durable evidence, and provider binding. RPC operations outside the explicit catalog/provider surface remain default-denied until separately specified and typed. Documentation alone does not establish live-provider qualification.

| Source | Caller | Classification | Notes |
| --- | --- | --- | --- |
| `interfaces/web/server.py` | `run_tool` compatibility handler | Retired; HTTP 410 | `/api/run` validates the request and scope, then returns 410 without calling `_run_job_blocking`, ToolRunner, or creating a job. |
| `core/ai_bridge.py` | `_V2AIExecutionService` / `build_executor` | Engine V2 proposal boundary | AI actions are converted into immutable, provider-bound workflow plans. The service does not call `ToolRunner`, grant approval, or enqueue execution; the durable V2 workflow lifecycle remains authoritative. |
| `ai/executor.py`, `ai/providers/*` | Executor/provider actions | Engine V2 proposal client | The executor accepts a typed V2 submission service, not runner callables. RulesProvider emits explicit proposal constructors; results stop at `pending_approval` until a human-approved durable workflow run. |
| `interfaces/cli/run_cmd.py` | default proposal path / `main._go` | V2 proposal/submission plus retired legacy flag | `whaxon run <tool> <target>` saves a provider-pinned review plan; `--v2-plan` submits an existing approved plan to the durable worker. `--legacy` and legacy direct-dispatch options exit before Core initialization; this command has no ToolRunner or session-transport fallback. |
| `core/worker.py` | `drain_async` | Retired inert compatibility entry point | `Core.initialize()` does not dispatch legacy JobStore rows. `drain_async` now claims nothing and invokes no runner; the `jobs drain` CLI command is retired even when `WHAXON_LEGACY_QUEUE_DRAIN_ENABLED=true`. V2 work is owned by `Core.drain_workflow_run_requests`. |
| `interfaces/gui/main_window.py` | `_run_tool` | Engine V2 workflow client | The desktop widget creates a provider-bound plan, records explicit approval, queues a durable workflow request and cancels through the durable request boundary. It does not call `ToolRunner`; out-of-scope overrides and free-form arguments are rejected. |
| `interfaces/tui/screens/main.py` | catalog Run handoff / workflow screen | Engine V2 workflow client | Catalog Run opens V2 authoring with tool and target prefilled. The workflow screen proposes fixed-tool and sealed-evidence plans, reviews task bindings, records per-task approval, submits durable requests, reconnects and requests cancellation through shared Core services. No direct ToolRunner call remains in the TUI. |
| `core/providers.py` | `dispatch` | Engine V2 | Canonical provider dispatch after workflow authorization and scheduler checks. |

The migrated AI, GUI, and MSF port-forward/pivot routes now create typed plans
and use the durable V2 request boundary. Their remaining gaps are capability
coverage and qualification, not a legacy execution gate. Other legacy service
families remain separately classified where no complete V2 mapping exists.
Durable session identity, cancellation, reconnect and provider-effect
reconciliation primitives exist, but external recovery and full client parity
remain open. This inventory is evidence of caller coverage, not release
acceptance.

The workflow CLI also provides `plan propose-tool` for supported catalog tools.
It creates a fixed-argument, provider-pinned review proposal only after current
scope and provider readiness checks. Saving remains explicit; approval and
execution are separate commands. The default `whaxon run <tool> <target>` now
uses this proposal path and persists the plan; SSH/WMI command tasks now use typed V2 providers; other session operations are handled by their explicit providers; exposed direct execution via `--legacy` is retired.

`plan propose-verification` similarly prepares V2 verify/retest plans for
supported SQLi and reflected-XSS findings. The selected verifier rechecks the
source job's V2 execution marker, evidence seal, exact finding sequence, target,
and prior verification state for retests. This is a separate route for eligible
V2 evidence. Legacy CLI/API validator entry points now refuse V2-owned evidence
before sending a request or mutating its finding; legacy job behavior remains.
This does not add unsupported validator kinds or finish full validator client
parity.

The V2 Run builder admits the fixed-input, moderate-impact
`dns.recon.passive` provider when it is installed and selected. Its plan is
provider-pinned and remains unapproved and undispatched until the operator
reviews, approves, and submits it. Target preview uses the DNS-query scope
policy and accepts hostnames only; generic target checks retain the stricter
execution policy. The CLI also provides
`whaxon workflow plan propose-dns-recon --mission-id M --id P --target HOST`
with optional `--save`. The recon providers expose fixed-plan proposals for
headers, robots and `security.txt`; `propose-headers-recon` and
`propose-security-txt-recon` create pinned, unapproved plans for one fixed HTTPS
request each. `propose-redirect-recon` creates a pinned, unapproved plan for
one HTTPS GET to `/`; it records response status and a redacted first-hop
Location display and never follows that Location. This is not redirect-chain
parity. Proposal creation never dispatches network work.

Additional execution actions need their own semantic inventory. CLI passive
recon still uses its dedicated service rather than `ToolRunner`. The
`validate` and `retest` commands now accept explicit `--mission-id` and
`--plan-id` context for sealed V2 findings and delegate to the shared
`propose_finding_verification_plan` service. They print an inert proposal;
`--save` persists it without granting approval or submitting execution. Bare
legacy invocations remain blocked. The verifier remains bounded to supported
finding kinds and provider contracts. The legacy validation/retest web routes are retired with HTTP 410; these CLI aliases only create V2 proposals, with review, approval and run submission remaining separate.

## Dedicated network-service entry points

These paths can perform network work without calling `ToolRunner`. The
callsite guard pins their current production entry points separately from the
runner inventory.

| Source | Caller | Service path | Scope/consent boundary | Persistence and V2 status |
| --- | --- | --- | --- | --- |
| `interfaces/cli/recon_cmd.py` | default proposal / `--engine v2 --plan-id` / `--legacy` | Default creates one fixed multi-provider plan and never dispatches; approved saved V2 plans use Core workflow services; `--legacy` returns a workflow-required error before `core.recon.run`. | Each included task is preflighted by its provider proposal and remains unapproved until the operator grants exact task consent. Explicit selections block if any requested provider is unsupported or unavailable. | V2 task attempts and evidence use the shared workflow store. Aggregated `headers`, `tech`, `cookies`, and `waf` checks select the one fixed `web.recon.passive` HTTPS task; it emits all bundled observation kinds and avoids duplicate requests. This remains bounded recon coverage, not full legacy parity. |
| `interfaces/cli/validate_cmd.py` | `main` with explicit `--mission-id` and `--plan-id` | `propose_finding_verification_plan(mode="verify")` | Requires persisted V2 source evidence, current scope, supported finding kind and a ready verifier; without explicit V2 context it refuses without replay. | Prints an unapproved proposal; only `--save` persists the immutable plan. Approval and run submission remain separate. |
| `interfaces/cli/retest_cmd.py` | `main` with explicit `--mission-id` and `--plan-id` | `propose_finding_verification_plan(mode="retest")` | Requires sealed V2 provenance and an exact matching prior V2 verification; the provider rechecks current scope and source eligibility. Without explicit context it refuses without replay. | Prints an unapproved proposal; only `--save` persists the immutable plan. Approval and run submission remain separate. |
| `interfaces/web/server.py` | `create_app.api_validate` | Retired static HTTP 410 response | Always refuses with `legacy_validation_enabled=false`, `approval_granted=false`, and `replay_attempted=false`; points clients to `/api/v2/workflow-proposals`. | No Validator call or JobStore finding mutation; V2 plan review, approval and durable submission remain separate. |
| `interfaces/web/server.py` | `create_app.api_retest` | Retired static HTTP 410 response | Always refuses with `legacy_validation_enabled=false`, `approval_granted=false`, and `replay_attempted=false`; points clients to `/api/v2/workflow-proposals`. | No Validator call or JobStore finding mutation; V2 plan review, approval and durable submission remain separate. |
| `interfaces/web/server.py` | `create_app.msf_run` | Retired; HTTP 410 | Direct MSF module execution is refused. Supported MSF operations must use typed Engine V2 workflow proposals and durable approval/run requests. |
| `interfaces/web/server.py` | `create_app.msf_session_exec` | `MSFClient.session_exec` | Legacy session-command route is hard-disabled with HTTP 410; it does not inspect scope or call the RPC client. | No direct output or legacy job is created; callers must use a typed V2 session plan. |
| `core/runner.py` | `run_in_session` → `_run_msf_session` | `MSFClient.session_exec` | Public dispatch requires a scheduler-owned `WorkflowTask`, matching `session.msf.*` capability, and active plan/attempt identity before the existing persisted/live session and scope checks run. | This is an admission-gated transport primitive for typed V2 execution; bare legacy calls are rejected before RPC. |

The legacy validation/retest web routes are retired (HTTP 410); the CLI aliases call the shared V2 proposal service for sealed V2 evidence. The following validator limitations describe remaining legacy CLI/service behavior only.
For SQLi, the current replay uses three baseline and three injected samples
and verifies only when a specific SQL parser error appears consistently after
the quote probe. Missing proof, network failure and timing-only signals remain
`candidate`; legacy retest reports those as `inconclusive`. The SQLi path has
no `refuted` result, so it cannot currently establish `fixed`. Existing
validator tests use synthetic HTTP fixtures; they do not replace a seeded-lab
validation run for the scheduler-owned provider.

`Validator.revalidate` calling `self.validate` is an internal service delegation,
not a second external dispatch. The dedicated tests currently include
`test_recon.py`, `test_validate_cmd.py`, `test_validator_retest.py`,
`test_validator_security_regressions.py`, and `test_web_trust_layer.py`. UI tests exercise client requests but are not the route-level security evidence cited here.
These prove selected service and route behavior; they do not establish
cross-client V2 parity, durable workflow ownership, operator consent, or
deployment acceptance. Keep the service paths classified as legacy until a
separate capability mapping and migration with rollback evidence is accepted.

## Adapter subprocess ownership

`HashcatAdapter.run_module` and `ImpacketAdapter.run_module` are default-deny compatibility gates; neither adapter can spawn a subprocess. The canonical `core.impacket_v2` contract now enumerates every Impacket operation represented by the repository/catalog surface: the `tool.impacket` secretsdump alias, fixed-mode `session.smb.secretsdump`, SMB share/list, and WMI command execution. Each has a typed manifest, exact workflow proposal path, scope/authorization checks, isolated credentials and evidence handling. Unsupported Impacket modules are explicitly classified in `docs/IMPACKET_ENGINE_V2_COVERAGE.md` and cannot enter the admitted catalog path without a new provider contract.

The public `ToolRunner.run_in_session()` seam is also admission-gated: it requires a scheduler-owned `WorkflowTask`, matching session capability, and active plan/attempt identity before reaching Metasploit, SSH, SMB, or WMI transport code. See `docs/ENGINE_V2_SESSION_TRANSPORT_CONTRACT.md`.

### Direct process and network effect sinks

The runner/service census above is supplemented by
`EXPECTED_EXTERNAL_SINKS` in `test_engine_v2_legacy_callsite_inventory.py`.
It pins 66 direct process, HTTP request, urllib opener, and socket callsites,
including `subprocess`, `create_subprocess_exec`, `urlopen`,
`HTTPConnection.request`, `requests.post`, and pinned numeric `socket.connect`.
These are classified below; their presence is not itself evidence that a route
is supported or authorized.

| Sink family and source paths | Owner and authorization boundary | Persistence and V2 disposition | Regression guard |
| --- | --- | --- | --- |
| Target-tool process: `core/runner.py::run`, reached through `core/providers.py` and the durable worker | V2 provider dispatch follows persisted plan policy, approval, current scope and worker checks. AI, GUI and web proposal clients no longer own direct runner dispatch. | V2 attempts and sealed evidence belong to workflow stores. Explicit legacy flags and retired compatibility routes remain blocked; unsupported operations are not admitted. | AST runner and external-sink inventories; `test_runner.py`, workflow/provider tests, legacy-callsite tests. |
| Session subprocesses: `core/runner.py::_run_smb_session`, `_run_wmi_session`, `_run_ssh_session` | V2 SMB/SSH/WMI providers use typed plan tasks, current target scope, and session-specific checks. | V2 provider output is recorded and sealed; complete API/UI parity and lab qualification remain active. | AST runner and external-sink inventories; runner session/scope regressions. |
| Direct target probes: `core/validator.py`, `core/recon_checks.py`, `core/tls_cert_v2.py`, `core/headers_v2.py`, `core/http_recon_v2.py`, `core/redirect_recon_v2.py`, `core/robots_recon_v2.py`, `core/security_txt_v2.py`, `core/web_recon_checks_v2.py` | Legacy validator/recon callers recheck current scope; V2 verifier/recon operations require fixed provider contracts, validated/pinned destinations, exact-plan approval and dispatch-time scope checks. A provider response remains untrusted observation data. | Legacy job/finding state for old callers; V2 attempt/evidence references for scheduler-owned providers. Redirect and hostname-verification limits remain as stated in the provider entries above. | External-sink and service-call AST guards; `test_validator_security_regressions.py`, V2 recon/verifier scope and transport tests. |
| Metasploit RPC: `core/msf.py` (`requests.post`, socket probe), `core/portfwd.py`, `core/lab_access.py`, `core/session_v2.py`, `core/msf_network_v2.py`, `core/msf_rpc_v2.py`, `adapters/msf.py` | Current MSF routes and supported client operations create typed `session.msf.*` plans; provider dispatch requires loopback RPC, matching live peer host where applicable, active scope, and exact approval. Direct module/session compatibility routes remain retired. | The supported MSF client surface has typed provider ownership, durable attempts, redacted evidence and effect-state reconciliation. External qualification remains open. | Source inventory, provider binding checks, and narrow compile/diff checks. |
| Provider egress broker and authorization IPC: `core/provider_egress_broker.py`, `core/provider_authorization_ipc.py` | External provider requests route strictly through the isolated broker with signed single-request capability validation, destination pinning, and connect-time scope rechecks. Internal capability queries route over dedicated local IPC sockets. | Provider broker exchanges are AI-run/proposal records, not target evidence. Only a later approved V2 plan creates attempts. | External-sink AST guard; provider egress broker and capability tests. |
| Hardened security launcher: `security_launcher.py::run_hardened_entrypoint` | Launches CLI/app entry points under deny-by-default systemd network confinement with scrubbed environment and dropped ambient proxies. | Process execution only; outside target workflow execution. | External-sink AST guard; standalone sandbox regressions. |
| Authorization, ingestion, and metadata network access: `core/scope.py`, `core/bounty_ingest.py`, `core/bounty/invariants.py`, `core/vulndb.py`, `interfaces/cli/cve_cmd.py`, `interfaces/tui/app.py`, `interfaces/tui/screens/main.py` | Scope DNS resolution is part of fail-closed authorization. Bounty ingestion is pinned HTTPS and creates an inert review draft. Bounty invariant execution is gated by both `program_policy` and `ScopeManager`. CVE/VulnDB/TUI requests are lookups or presentation data, not target execution. | Scope decisions, imported drafts, invariant checks, local vulnerability data, or UI state only; no V2 target attempt. | External-sink AST guard; scope fail-closed, bounty-ingest, bounty-full, lookup and TUI regressions. |
| Approved host setup and service control: `core/dependencies.py`, `core/installer.py`, `core/setup_installers.py`, `interfaces/cli/init_cmd.py`, `install_cmd.py`, `up_cmd.py`, `down_cmd.py`, `interfaces/gui/embed.py` | Dependency changes require a current approved install plan and applicable OS elevation; service/container commands are explicit local operator actions. They are not target-scope approvals. The desktop starts only its own foreground `embed.py` child on an exclusive loopback socket; the private startup acknowledgment is required before loading the UI, and stopping uses its own process handle. Busy ports refuse startup before Core initialization. | Dependency operation/history state and local process/container state; outside workflow task attempts. | External-sink AST guard; dependency/installer, CLI setup, GUI entrypoint and ownership/occupied-port regressions, systemd and Docker tests. Installed Qt and Windows lifecycle qualification remains open. |
| Reporting and helper processes: `core/report.py`, `interfaces/cli/lookup_cmd.py`, `report_cmd.py`, `tools/state.py` | SearchSploit lookup, PDF rendering, clipboard/open-file helpers and local state helpers do not authorize target execution. Report inputs remain evidence-bound by their originating stores. | Report bytes and local helper effects; no new target attempt. | External-sink AST guard; report/PDF, CLI helper and state tests. |
| Adapter hooks: `adapters/hashcat.py`, `adapters/impacket.py` | Both legacy adapter execution hooks are default-deny; all currently admitted Impacket operations use separate V2 providers. | Unsupported operations are deliberately not admitted; no untracked adapter dispatch is permitted. Future operations require typed provider contracts. | Default-deny guard; provider, scope, evidence and lifecycle coverage. |

`core/recon.py` temporarily wraps socket connect/receive calls for its legacy
recon context; its public caller and authorization boundary are classified in
the dedicated recon entry above. The direct-sink guard intentionally pins
callable constructors/request/process launches, while the runner and service
inventories pin the higher-level dispatch and recon entry points. A changed sink
must be reviewed at both levels when it can reach a target.

## Packaged catalog and Engine V2 admission

The packaged catalog contains 25 tool IDs across five declared transports:
18 `cli`, three `msf_session`, two `smb`, one `ssh`, and one `wmi`. The V2
catalog bridge admits 15 of the CLI entries. For each admitted entry it creates
both a `tool.<id>` compatibility capability and one stable semantic operation
alias. These aliases share the same local-process provider, fixed catalog argv,
`network.scan` permission, moderate impact, network-traffic/service-log side
effects, scope and approval checks, and ToolRunner dispatch. Dynamic task
arguments are unsupported; a successful tool exit is not independent
verification.

| Catalog IDs | V2 status | Transport and reason |
| --- | --- | --- |
| `arjun`, `commix`, `dig`, `dnsrecon`, `ffuf`, `gobuster`, `netexec`, `nikto`, `nmap`, `nuclei`, `sqlmap`, `theharvester`, `wapiti`, `wapiti_getcookie`, `whatweb`, `whois`, `wpscan` | Admitted | `cli` → `local_process`, provider-bound; target-type allowlist applies. |
| `echo` | Admitted | `cli` → `local_process`, V2 execution-pipeline fixture; emits a non-security finding. |
| `hashcat` | Typed V2 offline credential-audit provider with registered wordlist/rule sources and five attack modes. | `cli`; exact sealed-source NTLM evidence, private tmpfs inputs and encrypted recovery artifacts. |
| `hydra` | Typed V2 credential-audit provider now bound; full credential-source and workflow parity remain active. | `cli`; exact approved target/service/port/runtime, fixed local wordlist, one worker, redaction, wordlist digest and execution deadline. |
| `impacket` | Every Impacket operation represented by the WHAXON catalog/adapter surface is bound to a typed V2 capability; unsupported external Impacket modules remain default-denied. | Exact scope, plan approval, isolated credentials, operation-specific evidence and reconciliation. |
| `msf_getuid`, `msf_hashdump`, `msf_sysinfo` | Fixed V2 operations exist under `session.msf.*` | Session workflow parity is routed through the shared Run/Workflow clients; external qualification remains open. |
| `smb_ls`, `smb_shares` | Complete typed V2 operations | `smb`; CLI, API, TUI and GUI proposal/approval/run parity. |
| `ssh_cmd` | Complete typed V2 operation | `ssh`; CLI, API, TUI and GUI proposal/approval/run parity. |
| `wmi_exec` | Complete typed V2 operation | `wmi`; CLI, API, TUI and GUI proposal/approval/run parity. |

Current session-provider coverage and remaining integration work:

| Catalog IDs | Current V2 status | Active implementation work |
| --- | --- | --- |
| `msf_getuid`, `msf_hashdump`, `msf_sysinfo` | Complete typed V2 operations under `session.msf.*`. | External qualification only. |
| `smb_ls`, `smb_shares` | Complete typed V2 operations under `session.smb.*`. | External qualification only. |
| `ssh_cmd` | Complete typed V2 operation. | External qualification only. |
| `wmi_exec` | Complete typed V2 operation. | External qualification only. |
| `msf_getuid`, `msf_hashdump`, `msf_sysinfo` | Metasploit session catalog bridge entries are not directly bound as generic catalog tools; fixed V2 operations (`session.msf.getuid`, `session.msf.hashdump`, `session.msf.sysinfo`) are provided separately by `MsfSessionCapabilityProvider`. | Separate loopback-only Metasploit session provider requires matching peer host, active scope, exact high/critical plan approval, durable session identity and recovery handling. |
| `smb_ls`, `smb_shares` | SMB catalog bridge entries are not directly bound as generic catalog tools; fixed/bounded V2 operations (`session.smb.shares`, `session.smb.list`) are provided separately by `SmbSessionCapabilityProvider`. | Separate SMB session provider keeps credentials strictly in `WHAXON_SMB_PASS`, enforces share-name regex bounds, active scope, exact high-impact approval, durable session identity and recovery handling. |
| `ssh_cmd`, `wmi_exec` | Typed arbitrary-command SSH and WMI operations use V2 plans and exact approval across clients. | Commands are preserved in immutable task inputs; current scope is rechecked at dispatch, target egress is pinned through systemd, credentials stay out of plans/argv, and output is sealed. External qualification remains separate. |

These are release-surface dispositions, not authorization to perform legacy
execution. Legacy compatibility gates and CLI `--legacy` selection remain
independent; do not enable a legacy gate or use a legacy action as a substitute
for a supported V2 workflow.

Exact V2 operation aliases and declared target types:

| Tool | Compatibility capability | Semantic capability | Target types |
| --- | --- | --- | --- |
| `arjun` | `tool.arjun` | `web.parameters.discover` | URL |
| `commix` | `tool.commix` | `web.command_injection.assess` | URL |
| `dig` | `tool.dig` | `dns.records.query` | Hostname |
| `echo` | `tool.echo` | `testing.fixture.echo` | Hostname, IP, URL |
| `dnsrecon` | `tool.dnsrecon` | `dns.records.enumerate` | Hostname |
| `ffuf` | `tool.ffuf` | `web.paths.fuzz` | URL |
| `gobuster` | `tool.gobuster` | `web.directories.enumerate` | Hostname, IP |
| `hydra` | `tool.hydra` | `credentials.authentication.audit` | Hostname, IP |
| `netexec` | `tool.netexec` | `network.smb.enumerate` | Hostname, IP |
| `nikto` | `tool.nikto` | `web.server.audit` | Hostname, IP, URL |
| `nmap` | `tool.nmap` | `network.services.discover` | Hostname, IP |
| `nuclei` | `tool.nuclei` | `web.templates.assess` | URL |
| `sqlmap` | `tool.sqlmap` | `web.sql_injection.assess` | URL |
| `theharvester` | `tool.theharvester` | `osint.domain.contacts.search` | Hostname |
| `whatweb` | `tool.whatweb` | `web.technologies.fingerprint` | URL |
| `whois` | `tool.whois` | `domain.registration.lookup` | Hostname, IP |
| `wapiti` | `tool.wapiti` | `web.application.scan` | URL |
| `wapiti_getcookie` | `tool.wapiti_getcookie` | `web.cookies.capture` | URL |
| `wpscan` | `tool.wpscan` | `web.wordpress.audit` | URL |

The supplemental direct-effect census contains 69 source locations. Current
V2 additions include `core/hashcat_v2.py`, `core/network_confinement.py`,
`core/network_confinement_service.py`, `core/runner.py` secretsdump capture,
and `core/sensitive_rekey.py`. Session-provider dispatch in
`core/session_v2.py` is also included in the runner-callsite inventory.

The separately bound HTTP verifier adds twelve V2-only operations outside the
local-process catalog table:

| Capability | Provider | Target and permission | Supported contract | Readiness |
| --- | --- | --- | --- | --- |
| `tool.verify_sqli` | `whaxon.verifier.http` (`v2-http-verifier.5`) | IP-literal HTTP(S) URL; `network.verify`; moderate impact | A successful same-target Engine V2 SQLi finding with an intact workflow evidence seal; separate exact-plan approval; fixed quote probe; scope reload before each request; redirects and changed paths blocked; result stored as a separate sealed job. | Registered; smoke, lab and end-to-end flags remain false. |
| `tool.retest_sqli` | `whaxon.verifier.http` (`v2-http-verifier.5`) | IP-literal HTTP(S) URL; `network.verify`; moderate impact | Requires a prior V2 `verified` result from `tool.verify_sqli`; reports `still_vulnerable` or `inconclusive`, never `fixed` when proof is absent; separate exact-plan approval and sealed result job. | Registered; smoke, lab and end-to-end flags remain false. |
| `tool.verify_xss` | `whaxon.verifier.http` (`v2-http-verifier.5`) | IP-literal HTTP(S) URL; `network.verify`; moderate impact | A successful same-target Engine V2 reflected-XSS finding with an intact workflow evidence seal; separate exact-plan approval; unique non-destructive SVG console probe; scope reload before each request; redirects and changed paths blocked; result stored as a separate sealed job. | Registered; smoke, lab and end-to-end flags remain false. |
| `tool.retest_xss` | `whaxon.verifier.http` (`v2-http-verifier.5`) | IP-literal HTTP(S) URL; `network.verify`; moderate impact | Requires a prior V2 `verified` result from `tool.verify_xss`; reports `still_vulnerable` or `inconclusive`, never `fixed` when proof is absent; separate exact-plan approval and sealed result job. | Registered; smoke, lab and end-to-end flags remain false. |
| `tool.verify_http_observation` | `whaxon.verifier.http` (`v2-http-verifier.5`) | IP-literal HTTP(S) URL; `network.verify`; moderate impact | A successful same-target Engine V2 `http_header_missing` or `cookie_insecure` finding with an intact evidence seal; separate exact-plan approval; one bounded GET; exact-path scope recheck before dispatch; redirects blocked; result stored as a separate sealed job. The result verifies current observation only; it is not a retest and never claims a remediation is fixed. | Registered; focused fixture acceptance passes; CI smoke, independent lab, and release end-to-end flags remain false. |
| `tool.retest_http_observation` | `whaxon.verifier.http` (`v2-http-verifier.5`) | IP-literal HTTP(S) URL; `network.verify`; moderate impact | Requires a prior same-target Engine V2 verified header/cookie observation; separate exact-plan approval; one bounded GET; exact-path scope recheck before dispatch; redirects blocked; result stored as a separate sealed job. Reports `fixed` only when the previously missing header is present or the named cookie now includes the previously missing flag; a missing cookie is inconclusive. | Registered; focused fixed/inconclusive fixture acceptance passes; CI smoke, independent lab, and release end-to-end flags remain false. |
| `tool.verify_cmdi` | `whaxon.verifier.http` (`v2-http-verifier.5`) | IP-literal HTTP(S) URL; `network.verify`; moderate impact | A successful same-target Engine V2 `command_injection` finding with an intact workflow evidence seal; separate exact-plan approval; shell-evaluated canary probe (`whaxon_cmdi_<hex>`); scope reload before each request; redirects and changed paths blocked; result stored as a separate sealed job. | Registered; smoke, lab and end-to-end flags remain false. |
| `tool.retest_cmdi` | `whaxon.verifier.http` (`v2-http-verifier.5`) | IP-literal HTTP(S) URL; `network.verify`; moderate impact | Requires a prior V2 `verified` result from `tool.verify_cmdi`; reports `still_vulnerable` or `inconclusive`, never `fixed` when proof is absent; separate exact-plan approval and sealed result job. | Registered; smoke, lab and end-to-end flags remain false. |
| `tool.verify_open_port` | `whaxon.verifier.http` (`v2-http-verifier.5`) | IP literal or IP-literal HTTP(S) URL; `network.verify`; moderate impact | A successful same-target Engine V2 `open_port` finding with an intact workflow evidence seal; separate exact-plan approval; single bounded TCP connect check on the finding's pinned IP and port; scope reload before connecting; result stored as a separate sealed job. | Registered; smoke, lab and end-to-end flags remain false. |
| `tool.retest_open_port` | `whaxon.verifier.http` (`v2-http-verifier.5`) | IP literal or IP-literal HTTP(S) URL; `network.verify`; moderate impact | Requires a prior V2 `verified` result from `tool.verify_open_port`; reports `still_vulnerable` or `inconclusive`; separate exact-plan approval and sealed result job. | Registered; smoke, lab and end-to-end flags remain false. |
| `tool.verify_tls_observation` | `whaxon.verifier.http` (`v2-http-verifier.5`) | IP literal or IP-literal HTTP(S) URL; `network.verify`; moderate impact | A successful same-target Engine V2 `ssl_cert_invalid` finding with an intact workflow evidence seal; separate exact-plan approval; single bounded TLS certificate validation check on the finding's pinned IP and port; scope reload before connecting; result stored as a separate sealed job. | Registered; smoke, lab and end-to-end flags remain false. |
| `tool.retest_tls_observation` | `whaxon.verifier.http` (`v2-http-verifier.5`) | IP literal or IP-literal HTTP(S) URL; `network.verify`; moderate impact | Requires a prior V2 `verified` result from `tool.verify_tls_observation`; reports `still_vulnerable` or `inconclusive`; separate exact-plan approval and sealed result job. | Registered; smoke, lab and end-to-end flags remain false. |

These operations require separate plans because their source job and finding
sequence must already exist when each task is authorized. The provider supports
SQLi, reflected-XSS, command-injection, HTTP header/cookie, TCP open-port, and
TLS certificate verification and retesting; timing validation remains
unsupported. Every outbound observation probe invokes the request authorization
callback before connecting. IP literals avoid DNS rebinding in the current
transport; hostname verification remains unsupported until the transport pins
the validated destination address.

The built-in adapter registry and catalog relationships have since changed: `echo`, `ssh_cmd`, and `wmi_exec` have registered V2 adapter paths; `whatweb` remains cataloged; Nemesis remains separately registered through `NemesisProvider`. Treat the prior adapter-only list and provider counts below as a dated snapshot, not a current implementation inventory. Impacket now has fixed-mode `session.smb.secretsdump`; its legacy adapter execution hook is default-deny and full module parity remains active. Hydra now has a typed V2 credential-audit path; multi-user and alternate credential-source modes remain active work.

### Read-only live snapshot

The earlier local portfolio audit reported 24 catalog entries and 26 discovered
adapters: 12 bound, five not admitted, seven unsupported transports, and four
adapter-only. That snapshot preceded the two verifier operations. The current
Core inventory includes 12 compatibility capabilities, 12 semantic aliases,
and the two registered verifier operations; the verifier's smoke, lab and
end-to-end flags remain false. The earlier snapshot found **zero executable
providers**, with all 12 admitted binaries absent from that environment. These
are environment-specific readiness observations, not claims about a deployment
host. The audit command is read-only and explicitly does not enable execution.
A same-session executable preflight also found no Docker CLI
and none of the 12 admitted binaries (`arjun`, `dig`, `dnsrecon`, `ffuf`,
`gobuster`, `nikto`, `nmap`, `nuclei`, `sqlmap`, `theharvester`, `whois`,
`wpscan`) on this workspace host. No scanner, container or network operation
was attempted. This host therefore cannot supply the required controlled-lab
execution evidence; deployment-host readiness remains unverified.

### Client and service boundary summary

| Client surface | V2 path | Existing legacy path | Durable owner / relevant evidence |
| --- | --- | --- | --- |
| CLI workflow | `whaxon run`, default `whaxon ai`, default `whaxon recon`, and `whaxon workflow` use shared `Core` workflow/proposal/approval/provider services; `recon --engine v2 --plan-id` submits a durable request for an approved fixed recon plan | `run --legacy`, `ai --legacy`/resume, and `recon --legacy` are retired before dispatch; bare `validate` and `retest` do not send requests, while explicit mission/plan flags may create inert V2 proposals from eligible V2 evidence; `whaxon msf` is inspection only | Default recon saves a reviewable plan from ready fixed providers and does not approve or dispatch. Explicit checks fail as a unit if unsupported or unavailable. V2 lifecycle records use `JobStore`/`WorkflowRunQueue`; see `test_run_cmd_v2_bridge.py`, `test_ai_cli_legacy_retired.py`, `test_recon_v2_cli.py`, `test_v2_finding_cli_aliases.py`, and `test_workflow_run_requests.py`. |
| HTTP API and web clients | `/api/v2/ai/proposals`, `/api/v2/workflow-proposals`, workflow lifecycle APIs and V2 AI, Findings, BAS, Retest and Approvals clients use shared Core services | `POST /api/run`, `POST /api/ai/run`, `POST /api/ai/runs/<id>/answer`, `POST /api/validate/<job_id>/<seq>`, and `POST /api/retest/<job_id>/<seq>` are retired compatibility endpoints (HTTP 410). MSF module/session compatibility routes remain retired; port-forward creation/list/removal and pivot detection now create typed V2 plans. | Retired compatibility endpoints do not dispatch or mutate findings. V2 MSF network handlers do not execute RPC or grant approval; they create provider-bound plans for separate review, approval and durable submission. Full API/client parity and external qualification remain open. |
| Headless service | `whaxon serve` plus `whaxon workflow plan serve-requests` | Legacy worker and event-driven Automator execution are retired; V2 follow-ups are compiled from sealed workflow evidence | V2 worker claims durable requests; see `test_workflow_continuous_worker.py`, E5 systemd and Docker tests. Legacy `jobs drain` is retired even with `WHAXON_LEGACY_QUEUE_DRAIN_ENABLED=true`. `Automator` remains only as the persisted V2-origin fence; `Core.propose_workflow_followups` is the sole follow-up planner. |
| Native desktop and terminal | `whaxon-gui` embeds `/ui-v2`; TUI workflow screen, catalog Run handoff and the desktop widget use shared V2 workflow services | `interfaces/gui/main_window.py` now creates provider-bound plans and durable run requests; no direct `Core.runner` execution remains | Clean-wheel desktop launch and broader UI acceptance remain open. |

### Consequential HTTP route ownership

`test_api_route_methods_and_handlers_are_explicit` pins the method, path and
handler binding for all Flask `/api/*` routes, including read/status/export
routes. The matrix below summarizes consequential ownership and authorization
boundaries; it does not claim to guard UI controls.

A static decorator census currently finds 145 `/api/*` method/path bindings,
22 distinct `/ui-v2/*` page handlers with 23 route aliases, and five other
health/root/settings/favicon routes in `interfaces/web/server.py`. The matrix below covers consequential
execution, authorization-state, cancellation and provisioning routes. This census makes every method/path/handler binding reviewable. It does not replace the handler-family semantics, persistence, access-control or test evidence mapped below; those remain bounded and are not inferred from route registration.
The UI page/control inventory is frozen and is not being edited here.

The UI route aliases below are recorded as an Engine V2 caller crosswalk; this
is not UI acceptance or authorization to change the frozen pages.

| Method | Exact route | Handler |
| --- | --- | --- |
| `GET` | `/ui-v2` | `ui_v2_home` |
| `GET` | `/ui-v2/dashboard` | `ui_v2_home` |
| `GET` | `/ui-v2/run` | `ui_v2_run` |
| `GET` | `/ui-v2/findings` | `ui_v2_findings` |
| `GET` | `/ui-v2/scope` | `ui_v2_scope` |
| `GET` | `/ui-v2/report` | `ui_v2_report` |
| `GET` | `/ui-v2/reports` | `ui_v2_reports` |
| `GET` | `/ui-v2/history` | `ui_v2_history` |
| `GET` | `/ui-v2/diagnostics` | `ui_v2_diagnostics` |
| `GET` | `/ui-v2/evidence` | `ui_v2_evidence` |
| `GET` | `/ui-v2/ai` | `ui_v2_ai` |
| `GET` | `/ui-v2/retest` | `ui_v2_retest` |
| `GET` | `/ui-v2/chains` | `ui_v2_chains` |
| `GET` | `/ui-v2/adapters` | `ui_v2_adapters` |
| `GET` | `/ui-v2/settings` | `ui_v2_settings` |
| `GET` | `/ui-v2/audit` | `ui_v2_audit` |
| `GET` | `/ui-v2/monitoring` | `ui_v2_monitoring` |
| `GET` | `/ui-v2/bas` | `ui_v2_bas` |
| `GET` | `/ui-v2/bug-bounty` | `ui_v2_bug_bounty` |
| `GET` | `/ui-v2/compliance` | `ui_v2_compliance` |
| `GET` | `/ui-v2/ptaas` | `ui_v2_ptaas` |
| `GET` | `/ui-v2/threat-intel` | `ui_v2_threat_intel` |
| `GET` | `/ui-v2/approvals` | `ui_v2_approvals` |

#### Exact Flask API method/path/handler census

The following index lists every one of the **145** `/api/*` decorator bindings
from the AST guard. It is a binding census, not a security approval: GET routes
are reads/status/exports; POST and DELETE routes may mutate state or dispatch
work, as classified in the family tables below. Handler source and the cited
test family remain authoritative for side effects and access-control limits.

| Method | Exact path | Handler | Owning state/service |
| --- | --- | --- | --- |
| `GET` | `/api/ai/pending` | `ai_pending_list` | Legacy AI run state/executor |
| `POST` | `/api/ai/run` | `ai_run` | Retired no-dispatch compatibility response (HTTP 410) |
| `GET` | `/api/ai/runs` | `ai_runs_list` | Legacy AI run state/executor |
| `GET` | `/api/ai/runs/<run_id>` | `ai_run_get` | Legacy AI run state/executor |
| `POST` | `/api/ai/runs/<run_id>/answer` | `ai_run_answer` | Retired no-dispatch compatibility response (HTTP 410) |
| `GET` | `/api/ai/runs/<run_id>/stream` | `ai_run_stream` | Legacy AI run state/executor |
| `POST` | `/api/approvals/<job_id>/<int:seq>/resolve` | `api_approval_resolve` | Legacy finding review state; HTTP 409 before mutation for Engine V2 jobs |
| `POST` | `/api/bounty/diff` | `bounty_diff_sessions` | Differential session analysis (§26.2.1) against persisted program policy |
| `POST` | `/api/bounty/import` | `import_bounty_program` | Bounty import/review draft |
| `GET` | `/api/bounty/policies` | `bounty_policies_list` | Persisted bug-bounty program policies |
| `POST` | `/api/bounty/policies` | `bounty_policies_save` | Validate and persist reviewed program policy (HITL enforced) |
| `POST` | `/api/bounty/policies/<slug>/activate` | `bounty_policy_activate` | Explicitly activate/deactivate persisted program policy (HITL enforced) |
| `GET` | `/api/bounty/policies/<slug>/overrides` | `bounty_policy_overrides` | Append-only program override log (§26.1.1) |
| `POST` | `/api/bounty/policies/<slug>/overrides` | `bounty_policy_override_record` | Append attributed override entry (§26.1.1) |
| `POST` | `/api/bounty/report` | `bounty_report_generate` | Redacted, override-checked submission report generator (§26.4) |
| `POST` | `/api/bounty/workflow` | `bounty_workflow_analyze` | Observed HAR workflow state-machine inference (§26.2.3) |
| `GET` | `/api/coverage/<job_id>` | `api_coverage` | Legacy coverage records |
| `GET` | `/api/dependencies` | `api_dependencies_get` | Local dependency/readiness or installer service |
| `GET` | `/api/dependencies/audit` | `api_dependencies_audit_get` | Local dependency/readiness or installer service |
| `GET` | `/api/dependencies/drift` | `api_dependencies_drift_get` | Local dependency/readiness or installer service |
| `GET` | `/api/dependencies/history` | `api_dependencies_history_get` | Local dependency/readiness or installer service |
| `POST` | `/api/dependencies/install` | `api_dependencies_install` | Local dependency/readiness or installer service |
| `POST` | `/api/dependencies/install-batch` | `api_dependencies_install_batch` | Local dependency/readiness or installer service |
| `GET` | `/api/dependencies/install/<operation_id>` | `api_dependencies_install_status` | Local dependency/readiness or installer service |
| `POST` | `/api/dependencies/install/<operation_id>/cancel` | `api_dependencies_install_cancel` | Local dependency/readiness or installer service |
| `POST` | `/api/dependencies/plan` | `api_dependencies_plan` | Local dependency/readiness or installer service |
| `POST` | `/api/dependencies/snapshots` | `api_dependencies_snapshot_post` | Local dependency/readiness or installer service |
| `POST` | `/api/dependencies/verify` | `api_dependencies_verify_post` | Local dependency/readiness or installer service |
| `GET` | `/api/health` | `health_probe` | Runtime diagnostics |
| `GET` | `/api/health/simple` | `health_simple` | Runtime diagnostics |
| `GET` | `/api/history` | `list_history` | Legacy job history |
| `POST` | `/api/import/burp` | `import_burp` | Legacy imported finding/evidence store |
| `GET` | `/api/jobs/<job_id>` | `get_job` | Legacy JobStore, evidence and job registry |
| `POST` | `/api/jobs/<job_id>/cancel` | `cancel_job` | Retired HTTP 410; durable V2 run-request cancellation only |
| `GET` | `/api/jobs/<job_id>/evidence` | `list_evidence` | Legacy JobStore, evidence and job registry |
| `POST` | `/api/jobs/<job_id>/evidence` | `add_evidence` | Legacy JobStore, evidence and job registry |
| `DELETE` | `/api/jobs/<job_id>/evidence/<int:seq>` | `delete_evidence` | Legacy JobStore, evidence and job registry |
| `GET` | `/api/jobs/<job_id>/evidence/<int:seq>/download` | `download_evidence` | Legacy JobStore, evidence and job registry |
| `GET` | `/api/jobs/<job_id>/findings` | `get_job_findings` | Legacy JobStore, evidence and job registry |
| `GET` | `/api/jobs/<job_id>/findings.csv` | `download_findings_csv` | Legacy JobStore, evidence and job registry |
| `GET` | `/api/jobs/<job_id>/findings.json` | `download_findings_json` | Legacy JobStore, evidence and job registry |
| `GET` | `/api/jobs/<job_id>/output.txt` | `download_output_txt` | Legacy JobStore, evidence and job registry |
| `GET` | `/api/jobs/<job_id>/report` | `get_report` | Legacy JobStore, evidence and job registry |
| `GET` | `/api/jobs/<job_id>/stream` | `stream_job` | Legacy JobStore, evidence and job registry |
| `GET` | `/api/jobs/active` | `list_active_jobs` | Legacy JobStore, evidence and job registry |
| `GET` | `/api/loot` | `api_loot` | Legacy report, finding or loot view |
| `GET` | `/api/msf/modules/<module_type>` | `msf_list_modules` | Legacy Metasploit RPC/session service |
| `POST` | `/api/msf/run` | `msf_run` | Legacy Metasploit RPC/session service |
| `GET` | `/api/msf/sessions` | `msf_sessions` | Legacy Metasploit RPC/session service |
| `GET` | `/api/msf/sessions/<session_id>` | `msf_session_info` | Legacy Metasploit RPC/session service |
| `POST` | `/api/msf/sessions/<session_id>/exec` | `msf_session_exec` | Legacy Metasploit RPC/session service |
| `DELETE` | `/api/msf/sessions/<session_id>/portfwd` | `pf_del` | Typed MSF Engine V2 proposal; approval and durable run request required |
| `GET` | `/api/msf/sessions/<session_id>/portfwd` | `pf_list` | Typed MSF Engine V2 proposal; approval and durable run request required |
| `POST` | `/api/msf/sessions/<session_id>/portfwd` | `pf_add` | Typed MSF Engine V2 proposal; approval and durable run request required |
| `GET` | `/api/msf/status` | `msf_status` | Legacy Metasploit RPC/session service |
| `GET` | `/api/pivot/candidates` | `api_pivot_candidates` | Typed MSF Engine V2 pivot proposal; approval and durable run request required |
| `GET` | `/api/pivot/graph` | `api_pivot_graph` | Legacy pivot/session graph |
| `GET` | `/api/pivot/sessions/<session_id>/chain` | `api_pivot_chain` | Legacy pivot/session graph |
| `GET` | `/api/report` | `api_report` | Legacy report, finding or loot view |
| `POST` | `/api/retest/<job_id>/<int:seq>` | `api_retest` | Retired static HTTP 410; no replay, approval, Validator call, or finding mutation; points to `/api/v2/workflow-proposals` |
| `POST` | `/api/run` | `run_tool` | Retired no-dispatch compatibility response (HTTP 410) |
| `GET` | `/api/scope` | `get_scope` | Scope policy service/configuration |
| `POST` | `/api/scope` | `save_scope` | Scope policy service/configuration |
| `POST` | `/api/scope/check` | `check_scope` | Scope policy service/configuration |
| `POST` | `/api/scope/override` | `log_override` | Scope policy service/configuration |
| `POST` | `/api/v2/scope/check` | `check_v2_authoring_scope` | Capability-aware authoring scope preview; scheduler rechecks before execution |
| `GET` | `/api/settings` | `api_settings_get` | Application settings store |
| `POST` | `/api/settings` | `api_settings_post` | Application settings store |
| `GET` | `/api/status` | `api_status` | Runtime diagnostics |
| `GET` | `/api/tools` | `list_tools` | Packaged catalog advertisement |
| `GET` | `/api/tree` | `get_tree` | Legacy report, finding or loot view |
| `GET` | `/api/ui-v2/findings` | `api_ui_v2_findings` | Legacy finding/evidence API adapter |
| `GET` | `/api/v2/findings` | `api_ui_v2_findings` | Engine V2 finding/evidence API adapter |
| `GET` | `/api/v2/capabilities` | `workflow_v2_capabilities` | Core workflow registry, stores and lifecycle services |
| `POST` | `/api/v2/ai/proposals` | `workflow_v2_ai_proposal` | AI Action to V2 workflow proposal; optional immutable plan persistence; no approval or execution |
| `POST` | `/api/v2/workflow-proposals` | `workflow_v2_workflow_proposal` | Fixed-argument tool or evidence-bound verification plan proposal; optional immutable plan persistence; no approval or execution |
| `GET` | `/api/v2/missions` | `workflow_v2_missions` | Core workflow registry, stores and lifecycle services |
| `POST` | `/api/v2/missions` | `workflow_v2_missions` | Core workflow registry, stores and lifecycle services |
| `GET` | `/api/v2/missions/<mission_id>/budget` | `workflow_v2_mission_budget` | Core workflow registry, stores and lifecycle services |
| `POST` | `/api/v2/missions/<mission_id>/budget` | `workflow_v2_mission_budget` | Core workflow registry, stores and lifecycle services |
| `GET` | `/api/v2/missions/<mission_id>/cost` | `workflow_v2_mission_cost` | Core workflow registry, stores and lifecycle services |
| `POST` | `/api/v2/missions/<mission_id>/cost` | `workflow_v2_mission_cost` | Core workflow registry, stores and lifecycle services |
| `POST` | `/api/v2/missions/<mission_id>/deadline` | `workflow_v2_mission_deadline` | Core workflow registry, stores and lifecycle services |
| `GET` | `/api/v2/missions/<mission_id>/plans` | `workflow_v2_mission_plans` | Core workflow registry, stores and lifecycle services |
| `GET` | `/api/v2/missions/<mission_id>/report` | `workflow_v2_mission_report` | Ordered mission-level, evidence-bound report; partial status is preserved |
| `GET` | `/api/v2/missions/<mission_id>/rate-limit` | `workflow_v2_mission_rate_limit` | Core workflow registry, stores and lifecycle services |
| `POST` | `/api/v2/missions/<mission_id>/rate-limit` | `workflow_v2_mission_rate_limit` | Core workflow registry, stores and lifecycle services |
| `GET` | `/api/v2/missions/<mission_id>/runtime-budget` | `workflow_v2_mission_runtime_budget` | Durable cumulative runtime budget across all plans in the mission |
| `POST` | `/api/v2/missions/<mission_id>/runtime-budget` | `workflow_v2_mission_runtime_budget` | Tightening-only durable runtime cap; dispatch and active async work recheck the barrier |
| `GET` | `/api/v2/missions/<mission_id>/mode` | `workflow_v2_mission_mode` | Read effective operation mode (per-mission override or global setting) |
| `GET` | `/api/v2/missions/<mission_id>/supervised-ai` | `workflow_v2_mission_supervised_ai` | Read durable iterative supervised AI session status and awaiting-plan evidence readiness |
| `GET` | `/api/v2/operation-mode` | `workflow_v2_operation_mode` | Read global human-in-the-loop operation mode (`manual`, `assisted`, `supervised`) and policy catalog |
| `POST` | `/api/v2/missions/<mission_id>/mode` | `workflow_v2_mission_mode` | Set or clear per-mission operation mode override; never approves or executes |
| `POST` | `/api/v2/missions/<mission_id>/supervised-ai/advance` | `workflow_v2_mission_supervised_ai_advance` | Draft the next bounded V2 plan from sealed evidence; requires explicit human approval before execution |
| `POST` | `/api/v2/missions/<mission_id>/supervised-ai/start` | `workflow_v2_mission_supervised_ai_start` | Start iterative supervised AI session in `supervised` mode; saves Step 1 plan without approval or execution |
| `POST` | `/api/v2/missions/<mission_id>/supervised-ai/stop` | `workflow_v2_mission_supervised_ai_stop` | Stop an active supervised AI session without mutating approved plans |
| `POST` | `/api/v2/operation-mode` | `workflow_v2_operation_mode` | Persist global human-in-the-loop operation mode in `settings.json`; never approves or executes |
| `GET` | `/api/v2/providers` | `workflow_v2_providers` | Core workflow registry, stores and lifecycle services |
| `GET` | `/api/v2/providers/portfolio-audit` | `workflow_v2_portfolio_audit` | Core workflow registry, stores and lifecycle services |
| `POST` | `/api/v2/providers/select` | `workflow_v2_provider_select` | Durable provider selection; existing plans stay pinned and require reproposal/reapproval after a change |
| `GET` | `/api/v2/workflow-runs/<request_id>` | `workflow_v2_run_request_status` | Core workflow registry, stores and lifecycle services |
| `POST` | `/api/v2/workflow-runs/<request_id>/cancel` | `workflow_v2_cancel_run_request` | Core workflow registry, stores and lifecycle services |
| `GET` | `/api/v2/workflow-runs/<request_id>/snapshot` | `workflow_v2_run_snapshot` | Core workflow registry, stores and lifecycle services |
| `GET` | `/api/v2/workflow-runs/summary` | `workflow_v2_run_queue_summary` | Core workflow registry, stores and lifecycle services |
| `POST` | `/api/v2/workflows` | `workflow_v2_save_plan` | Core workflow registry, stores and lifecycle services |
| `GET` | `/api/v2/workflows/<plan_id>` | `workflow_v2_plan_details` | Core workflow registry, stores and lifecycle services |
| `GET` | `/api/v2/workflows/<plan_id>/approvals` | `workflow_v2_approvals` | Core workflow registry, stores and lifecycle services |
| `POST` | `/api/v2/workflows/<plan_id>/approvals` | `workflow_v2_approvals` | Core workflow registry, stores and lifecycle services |
| `GET` | `/api/v2/approval-queue` | `workflow_v2_approval_queue` | Bounded pending/blocked moderate+ V2 tasks with exact approval state for the V2 Approvals UI |
| `POST` | `/api/v2/workflows/<plan_id>/approvals/<approval_id>/revoke` | `workflow_v2_revoke_approval` | Core workflow registry, stores and lifecycle services |
| `GET` | `/api/v2/workflows/<plan_id>/attempts` | `workflow_v2_attempts` | Core workflow registry, stores and lifecycle services |
| `GET` | `/api/v2/workflows/<plan_id>/audit` | `workflow_v2_audit` | Core workflow registry, stores and lifecycle services |
| `POST` | `/api/v2/workflows/<plan_id>/cancel` | `workflow_v2_cancel` | Core workflow registry, stores and lifecycle services |
| `POST` | `/api/v2/workflows/<plan_id>/followups` | `workflow_v2_followups` | Evidence-sealed, scope-checked follow-up proposal; optional plan persistence without approval or execution |
| `POST` | `/api/v2/workflows/<plan_id>/deadline` | `workflow_v2_set_deadline` | Core workflow registry, stores and lifecycle services |
| `POST` | `/api/v2/workflows/<plan_id>/event-ack` | `workflow_v2_event_ack` | Core workflow registry, stores and lifecycle services |
| `GET` | `/api/v2/workflows/<plan_id>/event-inbox` | `workflow_v2_event_inbox` | Core workflow registry, stores and lifecycle services |
| `GET` | `/api/v2/workflows/<plan_id>/events` | `workflow_v2_events` | Core workflow registry, stores and lifecycle services |
| `GET` | `/api/v2/workflows/<plan_id>/evidence` | `workflow_v2_evidence` | Core workflow registry, stores and lifecycle services |
| `GET` | `/api/v2/workflows/<plan_id>/limits` | `workflow_v2_limits` | Core workflow registry, stores and lifecycle services |
| `POST` | `/api/v2/workflows/<plan_id>/limits` | `workflow_v2_set_limits` | Core workflow registry, stores and lifecycle services |
| `GET` | `/api/v2/workflows/<plan_id>/progress` | `workflow_v2_progress` | Core workflow registry, stores and lifecycle services |
| `POST` | `/api/v2/workflows/<plan_id>/rate-limit` | `workflow_v2_set_rate_limit` | Core workflow registry, stores and lifecycle services |
| `GET` | `/api/v2/workflows/<plan_id>/report` | `workflow_v2_plan_report` | Evidence-scoped persisted plan report; never implies release approval |
| `GET` | `/api/v2/workflows/<plan_id>/audit-snapshot` | `workflow_v2_audit_snapshot` | Read-only lifecycle digest; not an independent anchor |
| `GET` | `/api/v2/workflows/<plan_id>/readiness` | `workflow_v2_readiness` | Core workflow registry, stores and lifecycle services |
| `POST` | `/api/v2/workflows/<plan_id>/audit-verify` | `workflow_v2_audit_verify` | Compare caller-retained digest without claiming third-party anchoring |
| `POST` | `/api/v2/workflows/<plan_id>/reconcile` | `workflow_v2_reconcile` | Core workflow registry, stores and lifecycle services |
| `POST` | `/api/v2/workflows/<plan_id>/attempts/<attempt_id>/recover-provider-result` | `workflow_v2_recover_provider_result` | Exact attempt-scoped recovery from a sealed durable provider job |
| `GET` | `/api/v2/workflows/<plan_id>/reconciliation` | `workflow_v2_reconciliation` | Core workflow registry, stores and lifecycle services |
| `GET` | `/api/v2/provider-effects/reconciliation` | `provider_effects_v2_reconciliation` | Read-only provider-effect ledger; includes missing jobs, lost leases, in-flight effects and operator resolutions; automatic replay is always disabled |
| `GET` | `/api/v2/workflows/<plan_id>/resources` | `workflow_v2_resources` | Core workflow registry, stores and lifecycle services |
| `POST` | `/api/v2/workflows/<plan_id>/run` | `workflow_v2_run` | Core workflow registry, stores and lifecycle services |
| `POST` | `/api/v2/workflows/attempts/<attempt_id>/cost` | `workflow_v2_attempt_cost` | Core workflow registry, stores and lifecycle services |
| `GET` | `/api/v2/approval-history` | `workflow_v2_approval_history` | Historical V2 approval decision records for the V2 Approvals UI |
| `GET` | `/api/v2/approval-stats` | `workflow_v2_approval_stats` | Aggregate V2 approval statistics for the V2 Approvals UI |
| `GET` | `/api/v2/dashboard/summary` | `workflow_v2_dashboard_summary` | Read-only V2 dashboard KPIs aggregated from Core stores |
| `GET` | `/api/v2/findings/<job_id>/<int:seq>/export` | `api_v2_finding_export` | Evidence-sealed finding JSON export with SHA-256 integrity metadata |
| `POST` | `/api/v2/findings/<job_id>/<int:seq>/triage` | `api_v2_finding_triage` | Triage status mutation for persisted finding without execution side effects |
| `POST` | `/api/v2/findings/<job_id>/<int:seq>/verify-evidence` | `api_v2_finding_verify_evidence` | Read-only SHA-256 evidence seal verification for persisted findings |
| `POST` | `/api/v2/jobs/<job_id>/requeue` | `api_v2_job_requeue` | Converts the historical job into a persisted, provider-pinned, unapproved V2 plan; no ToolRunner dispatch occurs before separate approval and durable run submission. Batch 2 qualification: `tests/test_batch2_requeue_v2.py`. |
| `POST` | `/api/v2/jobs/<job_id>/verify-integrity` | `api_v2_job_verify_integrity` | Read-only SHA-256 integrity verification for persisted job evidence |
| `POST` | `/api/v2/reports/generate` | `api_v2_reports_generate` | Deterministic evidence-bound report generation and SHA-256 manifest emission |
| `POST` | `/api/v2/reports/verify-manifest` | `api_v2_reports_verify_manifest` | Deterministic SHA-256 manifest verification for generated reports |
| `GET` | `/api/v2/scope/authorization` | `get_scope_authorization` | Read-only scope authorization epoch and persisted rule snapshot |
| `POST` | `/api/v2/scope/authorization/epoch/advance` | `advance_scope_authorization_epoch` | Advance scope authorization epoch to invalidate stale approvals |
| `POST` | `/api/v2/scope/canonicalize` | `canonicalize_scope_target` | Pure canonicalization helper for scope authoring without execution |
| `POST` | `/api/validate/<job_id>/<int:seq>` | `api_validate` | Retired static HTTP 410; no replay, approval, Validator call, or finding mutation; points to `/api/v2/workflow-proposals` |

| Route group | Paths and owner | Authorization/effect boundary | V2 ownership and evidence |
| --- | --- | --- | --- |
| V2 capability and lifecycle | `GET /api/v2/capabilities`, `/providers`, `/providers/portfolio-audit`; `POST /api/v2/workflows`; `POST /api/v2/workflows/<plan_id>/run`; `POST /api/v2/workflow-runs/<request_id>/cancel` | Core capability registry, workflow contracts, approvals and durable request queue. A run submission is persisted work, not a success result. | Shared Core path; see `test_server_workflow_v2.py`, `test_workflow_run_requests.py`, and `test_workflow.py`. |
| Retired web tool and AI compatibility routes | `POST /api/run`, `POST /api/ai/run`, `POST /api/ai/runs/<run_id>/answer` | Each returns HTTP 410 without dispatch, approval, answer persistence, or resume; request-shape and relevant scope checks remain fail-closed before retirement responses. | No separate web execution authority remains on these routes. V2 proposal, approval, and durable submission are separate; see `test_server.py`, `test_server_ai.py`, and V2 workflow tests. |
| Legacy Metasploit | `POST /api/msf/run`; `POST /api/msf/sessions/<session_id>/exec` | Execution gate is hard-disabled, independent of environment flags; no module/session command dispatch occurs. | Legacy route inventory only; no V2 task/attempt lifecycle. |
| Metasploit pivot forwarding | `GET`, `POST`, and `DELETE /api/msf/sessions/<session_id>/portfwd` | All three routes create typed `session.msf.portfwd.*` plans; no Flask handler executes RPC or grants approval. | Network/pivot operations are owned by the V2 provider, durable task lifecycle and reconciliation. External qualification remains open. |
| Verification and human resolution | `POST /api/validate/<job_id>/<seq>`; `POST /api/retest/<job_id>/<seq>`; `POST /api/approvals/<job_id>/<seq>/resolve` | Validation/retest endpoints return HTTP 410 without replay or mutation. Human resolution now returns HTTP 409 for all jobs, before lookup or mutation. | V2 proposal/workflow paths remain scheduler-owned. Route evidence includes the CLI alias tests, the route no-replay tests, and `test_human_resolution_route_is_retired_for_all_findings`. |
| V2 authoring scope preview | `POST /api/v2/scope/check` | Uses the selected capability's target policy for authoring feedback; passive DNS requires a hostname and DNS-query scope. This preview does not authorize or dispatch a task. | Core scheduler and the supervised DNS child recheck current scope before execution. |
| Scope policy | `GET`, `POST /api/scope`; `POST /api/scope/check`; `POST /api/scope/override` | Scope POST persists rules and requires explicit confirmation to disable enforcement. Scope check evaluates a target. Override only writes a legacy audit-style record; it does not authorize dispatch. | Scope configuration feeds shared Core checks, but the legacy override record is not a V2 approval. See `test_web_scope.py`, `test_scope_failclosed.py`, and `test_server.py`. |
| Legacy job cancellation | `POST /api/jobs/<job_id>/cancel` | Calls `_cancel_job_blocking` for a legacy job process/event state. | Separate from durable V2 run-request and plan cancellation endpoints. Route-level lifecycle parity remains open under G05. |
| Dependency provisioning | `POST /api/dependencies/install`, `/install-batch`; `POST /api/dependencies/install/<operation_id>/cancel` | Runs only from a current approved install plan and uses separate OS/package-manager authority; this is system provisioning, not target assessment. | Outside workflow task dispatch. See `test_dependencies.py`, `test_dependency_installer.py`, and dependency server tests. |

The legacy `/api/tools` catalog and `/api/v2/capabilities` registry are different
advertisements: catalog presence is not V2 admission, and provider installation
does not prove smoke, lab, end-to-end or authorization acceptance.

### Read, status and export API semantics

The remaining HTTP GET surfaces are mapped by handler class below. Exact route
and handler names are pinned by the 106-binding AST guard; this table records
which state each family reads and what it cannot establish.

| API family | Handlers/routes | Data owner and truth limit | Existing evidence |
| --- | --- | --- | --- |
| V2 capabilities and providers | `/api/v2/capabilities`, `/providers`, `/portfolio-audit` | Core registries and inventory; registered, bound, installed and executable are distinct from smoke/lab/end-to-end acceptance. | `test_server_workflow_v2.py`, `test_providers.py` |
| V2 mission state | `/api/v2/missions`, `/missions/<id>/budget`, `/cost`, `/plans`, `/rate-limit`, `/runtime-budget` | Core mission, plan, budget, rate-limit and cumulative runtime records. Configuration/readiness is not execution. | `test_server_workflow_v2.py`, `test_workflow.py` |
| V2 run and plan state | `/api/v2/workflow-runs/summary`, `/workflow-runs/<id>`, `/snapshot`, `/workflows/<id>` | Durable run request, queue and workflow store. Queued, active, terminal and successful remain distinct; snapshots are not atomic cross-table reads. | `test_workflow_run_requests.py`, `test_server_workflow_v2.py` |
| V2 approval, attempts and proof | `/api/v2/workflows/<id>/approvals`, `/attempts`, `/audit`, `/event-inbox`, `/events`, `/evidence`, `/limits`, `/progress`, `/readiness`, `/reconciliation`, `/resources` | Core store and workflow integrity/readiness services; only persisted attempts/evidence count, unavailable cost/worker signals are not inferred. | `test_server_workflow_v2.py`, `test_workflow.py`, `test_engine_v2_e3_audit_semantic_integrity.py` |
| Health and advertised tools | `/api/health`, `/api/health/simple`, `/api/status`, `/api/tools` | Health checks database/data-dir writability and optional MSF status. When `WHAXON_V2_EXTERNAL_WORKER=1`, health also requires a fresh V2 worker heartbeat. Catalog rows and health do not prove V2 admission or assessment success. | `test_server.py`, `test_server_workflow_v2.py`, `test_engine_v2_e5_core_readiness.py` |
| Legacy AI, jobs and history | `/api/ai/pending`, `/api/ai/runs*`, `/api/jobs/active`, `/api/jobs/<id>`, `/history`, `/jobs/<id>/stream` | Legacy AI run records, JobRegistry, event bus and JobStore. These are not V2 plan/request status. | `test_server_ai.py`, `test_server.py` |
| Legacy findings, evidence and exports | `/api/coverage/<id>`, `/api/jobs/<id>/evidence*`, `/findings`, `/findings.csv`, `/findings.json`, `/output.txt`, `/report`, `/api/report`, `/api/loot`, `/api/tree`, `/api/ui-v2/findings` | Legacy finding/evidence/report stores and export serializers. Their presence does not establish V2 evidence-seal provenance or complete coverage. | `test_server.py`, `test_coverage.py`, `test_report.py`, `test_engine_v2_e3_audit_semantic_integrity.py` |
| MSF and pivot inspection | `/api/msf/status`, `/sessions`, `/sessions/<id>`, `/modules/<type>`, `/api/pivot/graph`, `/pivot/candidates`, `/pivot/sessions/<id>/chain` | Live RPC inventory and stored pivot graph. Session/module visibility is legacy capability discovery; derived pivot edges are not proof a path is executable or authorized. | `test_server_msf.py`, `test_server_portfwd.py`, `test_server.py` |
| Dependency readiness | `/api/dependencies`, `/audit`, `/history`, `/drift`, `/install/<operation_id>` | Local dependency report, snapshots and install-operation records. They do not establish target capability or Engine V2 workflow readiness. | `test_dependencies.py`, `test_dependency_installer.py`, dependency server tests |
| Scope and settings | `/api/scope`, `/api/settings` | Core scope and settings records. Scope configuration is policy input; settings output must preserve secret redaction. | `test_web_scope.py`, `test_scope_failclosed.py`, `test_server.py` |

The static inventory contains 40 V2 and 64 legacy `/api/*` method/path
bindings. The API remains mixed during migration: route presence does not imply
that the route delegates to V2, and legacy exports must not be presented as
V2-owned evidence.

### Remaining API mutations

| Mutation group | Paths and persisted state | Authority/truth limitation | Evidence |
| --- | --- | --- | --- |
| V2 mission and plan controls | Mission create, budget/cost/rate/deadline writes; plan approval grant/revoke, cancellation, reconciliation, event acknowledgement, attempt cost and plan limit/deadline/rate writes all delegate to Core workflow services and durable stores. | Approval/revocation/reconciliation actors are derived by `_request_actor()` from loopback or the authenticated request; a body-supplied `actor` is ignored. Attempt-cost `source` remains caller-supplied metadata and is not provider-origin proof. Reconciliation fences stale attempts as uncertain; it does not prove external work stopped or recovered. | `test_server_workflow_v2.py`, `test_workflow_run_requests.py`, `test_workflow.py` |
| Retired legacy AI answer | `POST /api/ai/runs/<run_id>/answer` returns HTTP 410 and does not write an answer or resume a run. | Not a V2 plan/task approval; V2 exact-task approval and run submission use separate workflow endpoints. | `test_server_ai.py` retirement/no-resume cases |
| Legacy evidence mutation | `POST`/`DELETE /api/jobs/<job_id>/evidence[/<seq>]` writes/removes files and JobStore evidence rows. | Legacy job evidence, not V2 attempt-sealed evidence. | `test_server.py`, `test_server_ai.py` evidence note/delete cases |
| Bounty program import | `POST /api/bounty/import` fetches or parses source and returns a disabled review-required draft. | Ingestion only; draft is not persisted as authorization and does not activate testing. | `test_web_bounty_ingest.py`, `test_bounty_ingest.py` |
| Burp report import | `POST /api/import/burp` parses uploaded XML, creates a legacy job and persists imported findings. | User-supplied evidence import; no target dispatch and no V2 attempt/evidence seal. | `test_server.py::test_burp_import_route_persists_imported_findings`, plus invalid-upload cases |
| Dependency checks and local config | `POST /api/dependencies/verify`, `/snapshots`, `/plan` run bounded local checks, save a local snapshot, or create a remediation preview; `POST /api/settings` persists application settings. | Not target assessment or V2 capability execution. Settings are configuration state, not target authorization. | `test_dependencies.py`, `test_dependency_installer.py`, `test_server.py` settings/dependency cases |

The V2 and legacy mutations above have different actor, persistence and
evidence contracts. V2 approval and attempt-reconciliation routes derive their
audit actor from the local peer identity or the username on a Basic-auth request
that has passed the shared request gate; legacy `actor` body fields are ignored
for compatibility. A remote username identifies the configured authenticated
account, not a distinct role or independent approver. Attempt-cost `source`
remains caller-supplied metadata and is not provider-origin proof. The route map
is source/test traceability; unresolved trust and authorization acceptance
remains open under the relevant later gates and must not be inferred from route
registration alone.

### Deployment entry points and readiness semantics

| Entry point or report | Current source behavior | G01 limit |
| --- | --- | --- |
| `whaxon web` | `server.main` starts Flask's development server. | Development path; not the production serving mode. |
| `whaxon serve` | `interfaces/web/serve.py` starts Waitress in foreground; `--daemon` uses `os.fork` double-fork. | Daemon mode is Unix-specific in source; do not infer native Windows support from OS documentation. |
| systemd | `whaxon.service` uses Gunicorn with `create_app_factory()`; paired worker unit runs durable request polling. | Unit contract and CI are not a successful supported-host install or live worker verification. |
| `docker-compose.e5.yml` | Repository-source web and dedicated worker share `/data`; host-published port `5001` is bound to `127.0.0.1` (the app listens on `0.0.0.0` inside the container). | Distinct from root `docker-compose.yml`, which is the vulnerable lab target. Docker assets are excluded from sdist; this is a checkout/source deployment path. |
| Wheel/package | `pyproject.toml` exposes `whaxon`, `whaxon-tui`, and `whaxon-gui` and packages systemd units. | Installed TUI/GUI data directory behavior has not been reconciled with `WHAXON_DATA`; GUI startup also launches `whaxon serve --daemon`. Installed-wheel GUI/TUI acceptance remains unverified. |
| `/api/health` | `core_ready` means SQLite responds and the data directory is writable; Metasploit is reported as optional degraded state. With an external V2 worker configured, a fresh heartbeat after startup recovery is also required. | Does not prove scanner readiness, workflow approval, or assessment success. |
| `whaxon workflow providers`, `/api/v2/providers` | `executable=true` means local manifest/catalog binding plus installed binary. `smoke_tested`, `lab_validated`, and `end_to_end_verified` remain separate fields and currently false. | “Executable” does not mean authorized, smoke-tested, lab-validated, end-to-end verified, or production-ready. |
| `whaxon doctor` | `overall_status=READY` means required dependency checks are ready. | Does not establish service, worker, workflow or deployment acceptance. |

Top-level CLI modes from `src/whaxon/cli.py` are `setup`, `doctor`, `init`,
`up`, `down`, `serve`, `web`, `tui`, `gui`, `msf`, `bounty`, `scope`,
`install`, `suggest`, `burp-import`, `sarif-import`, `evidence`, `sensitive-vault-key`, `report`, `jobs`, `ai`,
`cve`, `vulndb`, `lookup`, `validate`, `retest`, `coverage`, `recon`,
`findings`, `run`, `workflow`, and `state`. `sarif-import` parses bounded offline SARIF 2.1.0 and stores its results as unverified legacy observations with the source artifact digest; it creates no V2 plan or sealed evidence. `workflow` and the default `recon`
proposal path use Engine V2 capability and plan services. Of the assessment
commands, `run` and `ai` default to reviewable V2 plans; `recon` defaults to a
reviewable multi-provider plan containing ready fixed checks. Legacy recon
implementation remains in the repository, but `--legacy` is retired before
`core.recon.run`. `validate` and `retest` remain conservative
legacy compatibility commands and do not dispatch for Engine V2 evidence;
`msf` is an inspection CLI, while module/session execution remains behind
web/runner legacy gates. Environment/bootstrap commands and read/report
commands do not become V2 assessment dispatch merely because they share the
`whaxon` binary. `bounty run` is also not an execution path today: it validates
the stored program policy and prints a gate result, then explicitly reports
that dispatch is not wired. Bounty execution remains an active V2 integration requirement outside the current solo-path slice;
V1.0/V2 release surface.

Installed terminal and desktop paths need a separate packaging check: `WhaxonApp`
and `EmbeddedServer` derive their data directory from the checkout-relative
package path rather than `WHAXON_DATA`; GUI starts `serve --daemon`. Their source
checkout behavior therefore does not establish installed-wheel data-path or
daemon support.

All `whaxon workflow` verbs call shared `Core` capability, policy, store,
scheduler or queue methods; only `plan run` and the durable request worker
dispatch providers. The remaining verbs are read or control-plane operations.
CLI `plan approval grant --actor` accepts a caller-supplied actor label, so that
label is not authenticated-principal evidence.

| Workflow command group | Ownership and effect | Existing CLI/domain evidence |
| --- | --- | --- |
| `capabilities`, `providers`, `portfolio-audit` | Read-only registry, live provider and catalog/adapter portfolio views. | `test_workflow_cli.py`, `test_providers.py` |
| `mission create/list/plans`, `cost`, `cost-limit`, `rate`, `rate-limit`, `deadline`, `limits`, `budget` | Shared Core mission state and policy limits; no target dispatch. | `test_workflow_cli.py`, mission enforcement cases in `test_workflow.py` |
| `plan save`, `followups`, `show` | Validate/persist a plan, propose followups, or inspect state; no provider dispatch. `followups --save` only persists a new unapproved plan. | CLI coverage in `test_workflow_cli.py`; `test_engine_v2_followups.py`; core plan tests in `test_workflow.py`. |
| `plan approval list/grant/revoke`, `record-cost`, `cancel`, `reconcile`, `rate-limit`, `deadline`, `limits` | Consent, accounting and lifecycle control-plane mutations. Approval actor identity supplied as CLI text is not authenticated identity. | Approval, cancel, recovery and limit tests in `test_workflow_cli.py` and `test_workflow.py`. |
| `plan readiness`, `evidence`, `report`, `resources`, `audit`, `audit-snapshot`, `audit-verify`, `attempts`, `progress`, `events`, `event-inbox`, `event-ack`, `reconciliation-report` | Persisted diagnostics and evidence views; `report` renders only attempts linked to its named plan and marks failed, incomplete or unsealed evidence partial. It does not collect arbitrary job IDs or call the legacy engagement report. `event-ack` advances a consumer cursor but does not dispatch. | `test_workflow_report.py`, `test_workflow_cli.py`, `test_engine_v2_e3_audit_cli.py`, `test_workflow.py`. |
| `plan submit-run`, `serve-requests`, `drain-requests`, `queue-summary`, `run-request`, `run-snapshot`, `cancel-request` | Durable request queue and supervised worker lifecycle; submit returns queued state and does not assert completion. | `test_workflow_run_requests.py`, `test_workflow_continuous_worker.py`, `test_workflow_cli.py`. |
| `plan run` | Persists a durable V2 run request and returns queued state; the supervised worker owns provider execution and lease lifecycle. | `test_workflow_cli.py::test_workflow_cli_runs_headless_without_draining_legacy_jobs`, `test_workflow_run_requests.py`, `test_workflow_continuous_worker.py`. |

The CLI routes both `workflow plan run` and `whaxon run --v2-plan <id>`
through the durable request queue and supervised worker. `whaxon run <tool>
<target>` and default `whaxon recon <target>` create saved plans but do not
execute. Explicit `whaxon run --legacy`, `ai --legacy`/resume, and
`recon --legacy` stop before legacy dispatch. The CLI regressions include
`test_run_cmd_v2_bridge.py`, `test_ai_cli_legacy_retired.py`,
`test_recon_v2_cli.py`, and `test_engine_v2_recon_plan_proposal.py`.

### G01 controlled solo-chain crosswalk

The release chain is scope → recon → enumeration → supported initial access →
independent verification → evidence/report → retest. Current source maps as
follows; the gaps below prevent a G01 pass.

| Stage | Current V2 path/evidence | G01 result |
| --- | --- | --- |
| Scope and bounded plan | Mission, typed plan/task, scope authorization, exact approval, limits and scheduler path in `Core`; see `test_workflow.py`, `test_providers.py`, and `test_engine_v2_e1_boundary.py`. | Implemented components; full cross-client and controlled-target acceptance is open under G02/G05. |
| Recon and enumeration | Admitted local-process providers listed above; fixed catalog argv goes through `ToolRunner`. | Provider contracts exist, but this local environment has no installed V2 binaries and none is smoke/lab/E2E verified. |
| Supported initial access | `lab.initial_access.samba_usermap` is a registered critical-impact provider restricted to the checked-in Metasploitable2 target `172.28.0.10`, fixed module `exploit/multi/samba/usermap_script`, fixed payload `cmd/unix/reverse_netcat`, and callback `172.28.0.11:4444`. It accepts no dynamic task inputs; requires `WHAXON_ENABLE_V2_LAB_INITIAL_ACCESS=1`, a scope reload/check, and exact plan-bound critical approval. It creates local evidence before dispatch, records the remote MSF job ID, accepts only a newly created matching session and stops that session if local evidence persistence fails. Normal success leaves the session open for operator follow-up; the G01 CI harness closes its session in `finally`. | **Implemented, not accepted.** Fake-client contract tests cover fixed options, opt-in, target, scope reload, RPC binding, non-reuse of pre-existing sessions, and evidence-failure cleanup. The isolated `docker-compose.g01-lab.yml` pins the target image and Rapid7 Metasploit Framework 6.5.4 image, places the RPC runner at `.11` with MSF RPC bound to loopback, and places the seeded boolean SQLi fixture in the `.10` target's network namespace, so recon, enumeration, initial access, verification and retest share the same IP. The mission aggregate now normalizes and requires one target identity across all stage plans. CI checks and retains the mission JSON plus a SHA-256 sidecar. Rapid7 source review checked the selected module, payload, session metadata/stop RPC and daemon flags. Exact-head CI #2157 exposed Compose credential ordering, SQLmap final confirmation and report typing issues; those are fixed. The exact-source candidate tree `75880425cdaf4857989f229638e59c5b65de099f` then passed the full isolated chain in CI run #43624338670: the G01 job built and started the fixed .10 target, .11 RPC runner, and .12 seeded fixture, ran scope through retest with persisted seals and mission report, and retained artifact `engine-v2-g01-controlled-lab-evidence` (artifact ID 14125401711, SHA-256 `cc11c73e2d5b3f59617047cec68a8cba20c5d4c15802f1feb729d095e98ea265`). This is repeatable isolated CI evidence, not independent external target qualification or production readiness; exhaustive caller/path inventory and the broader release scope remain open. |
| Independent verification | `tool.verify_sqli`/`tool.retest_sqli`, `tool.verify_xss`/`tool.retest_xss`, and `tool.verify_http_observation`/`tool.retest_http_observation` run bounded probes as approved V2 scheduler tasks, require a successful same-target V2 finding of the matching kind with a valid evidence seal, and write separate sealed result jobs. HTTP observations recheck scope and exact URL path before connecting; only IP-literal targets are accepted to avoid DNS rebinding. | **Partial.** Fixed SQLi/XSS probes, header/cookie verification and retest, and scope-denial-before-request behavior have focused local fixtures. Timing-based verification, full lab/provider matrix, and release E2E acceptance remain open; provider acceptance flags remain false. G03 remains open. |
| Evidence, report, retest | `Core.workflow_report` and `whaxon workflow plan report --id PLAN` render only persisted evidence linked to one named plan, excluding unsealed findings and marking failed, incomplete or truncated attempts partial. Scheduler-owned SQLi/XSS verification and retests plus header/cookie observation verification produce separate sealed jobs. | Component paths are implemented, but no accepted end-to-end chain/report/retest proof exists; legacy export/report parity also remains open under G04/G05. |

`Core.workflow_mission_report` and `whaxon workflow mission report --id MISSION`
aggregate only plan IDs persisted under that mission (or an explicitly
selected subset of those plans). Required order is scope → recon → enumeration
→ initial access → verification → report → retest. Scope is rechecked against
each immutable plan's exact task authorization and readiness; stage plans must
have complete reports with recorded, integrity-verified attempts. The aggregate
itself supplies the report stage after sealed verification evidence, so no
synthetic report plan or arbitrary job ID is accepted. A partial/missing stage,
failed authorization/readiness check, truncated report, or unsealed attempt
keeps the result partial. This is chain-report evidence only, not G01 acceptance
or production deployment approval. See `tests/test_workflow_mission_report.py`.

Existing tests establish component and client behavior; none is the required
controlled full solo-chain run with retained, independently verified proof.
The opt-in provider is limited to the repository's exact lab target and plan
approval; its presence does not establish working target compatibility or
authorize any other target. G01 remains open until its topology, execution,
evidence retention and complete chain satisfy controlled-lab acceptance.

This matrix is not G01 closeout. It records source mappings and a local
readiness snapshot; the required controlled full solo chain has not been
executed. The initial-access provider is not accepted based on fake-client
tests; the `.11` callback and loopback MSF RPC endpoint must be reachable in
the deployed lab topology, and the fixed Samba module must open a matching
session on the actual `.10` image. Catalog/admission/transport changes are guarded by
`test_catalog_transports_and_v2_admission_are_explicit` in addition to the
runner and service callsite guards.

## Migration constraint

Direct web, GUI and AI execution authority is retired for the migrated slices.
`/api/run`, `/api/ai/run`, `/api/msf/run`, direct MSF session execution and the
legacy job-cancel endpoint refuse with compatibility errors. New work must use
typed provider-bound plans, explicit approval and durable workflow requests.
Remaining catalog, recon and adapter parity gaps still require their own typed
capability mappings and qualification; UI-10 and broader E6 acceptance remain
open.

## AI-to-V2 proposal boundary

`whaxon workflow plan ai-propose` and `POST /api/v2/ai/proposals` convert one
legacy AI `Action` into a reviewable, single-task V2 plan. They reject
out-of-scope targets before invoking the provider and expose only installed
and selected moderate-impact catalog providers, and pin the current manifest
fingerprint. The proposal requires the AI target to exactly match the
operator-supplied target and rejects session actions or dynamic arguments.
`--save` or API `save: true` persists the immutable plan; neither grants
approval, submits a run request, or dispatches work. Operators use the existing
plan approval and run-request commands separately.

The AI Gate page now uses the V2 proposal endpoint and hands saved plans to the
Run page. Default `whaxon ai "<goal>"` now creates and saves a scope-checked V2
proposal, then prints separate review, approval and submission commands. It
does not grant approval or submit a run. The old autonomous executor and
`--resume` path are retired before state/provider access; `/api/ai/run` is a
retired HTTP 410 compatibility endpoint for existing clients. V2 AI action generation is still bounded to one
moderate-impact catalog action with an exact target and no dynamic arguments;
multi-step autonomous planning remains outside this migration slice.

The V2 Approvals page now reads `GET /api/v2/approval-queue` and grants
plan/task-bound, expiring consent through
`POST /api/v2/workflows/<plan_id>/approvals`. It never resumes a legacy AI
run: `/api/ai/pending` is displayed read-only, and
`POST /api/ai/runs/<id>/answer` is retired with HTTP 410 for older clients.
Granting consent does not submit the separate V2 run request; blocked tasks
remain blocked and must be replanned.

The V2 Findings, BAS and Retest pages no longer call the retired validation or
retest mutation routes. They hand off candidate findings for V2 verification
plans and verified findings for V2 retest plans. The server requires sealed V2
evidence and current scope before saving either plan. Legacy validation/retest
web APIs return HTTP 410; CLI aliases only create inert V2 proposals. Saved
plans still require review, approval, and separate run submission.

## Cancellation ownership boundary — 2026-11-11

`GET /api/jobs/active` now marks each row with its durable Engine V2 ownership.
All execution cancellation uses
`POST /api/v2/workflow-runs/<request_id>/cancel`; the legacy job-cancel route is
retired with HTTP 410, so a client cannot bypass the workflow plan's persisted
stop barrier. Durable cancellation records a request to stop; it does not prove
that an already-dispatched external effect stopped.
The V2 request and its task outcomes may require reconciliation. This boundary
covers cancellation ownership; it does not migrate the remaining legacy
execution routes listed above.

## Recon capability parity ledger — 2026-11-12

The legacy `ReconRunner` implementation runs named protocol checks directly
and publishes legacy `JobStarted`/`JobFindings` events, but the exposed CLI
`--legacy` route is retired before invoking it. The default CLI proposes a reviewable V2
plan from ready fixed providers. `--engine v2 --plan-id` validates fixed task
bindings and submits a durable request; only the supervised worker dispatches
an approved plan. V2 providers are migrated individually; wrapping
`ReconRunner.run()` as a single V2 provider would preserve internal threads and
legacy event writes outside scheduler attempt ownership.

| Legacy check | Current behavior / output contract | V2 capability overlap | Parity |
| --- | --- | --- | --- |
| `dns` | Queries A, AAAA, MX, NS, TXT and SOA through dnspython; emits `dns_record` findings and per-query errors. | `dns.records.query` (`dig`) and `dns.records.enumerate` (`dnsrecon`) are admitted fixed-argv catalog providers. Dedicated `dns.recon.passive` provider implemented with fixed inputs and a supervised child process. | Catalog tools remain partial. The dedicated provider preserves the query/finding contract in source, but is not yet test-qualified or wired into the legacy CLI; no recon parity is claimed. |
| `ssl` | Connects to port 443, checks certificate validity, SANs and expiry; emits certificate/error findings. | `tls.certificate.inspect` (`whaxon.recon.tls_cert`) uses a supervised child, scope-pinned numeric socket addresses, fixed port 443, and certificate verification before any bounded invalid-certificate detail retry. Focused provider tests cover scope denial, socket pinning, findings, output bounds, and registration. | The V2 provider covers bounded certificate inspection and is runtime-tested at the provider boundary; exact legacy finding/output parity and full recon release qualification remain open. |
| `headers` | Fetches the target (HTTPS first, HTTP fallback) and reports configured security headers missing from the response. | Aggregated plans bind `headers` to `web.recon.passive`, which emits the same bounded missing-header observations alongside technology, cookie, and WAF observations from one root GET. The separately registered `web.recon.headers` provider remains fixed to header observations only. | Bounded HTTPS header observations are implemented and covered by focused tests; HTTP fallback and complete legacy parity/release qualification remain open. |
| `tech` | Detects server/framework markers from HTTP headers and emits technology/port findings. | Fixed `web.recon.passive` HTTPS profile emits `tech_detected` and `open_port` observations in one root GET. | Implemented as a bundled check alias; findings are tied to the same fixed HTTPS task and request. |
| `robots` | Fetches at most 64 KiB from `robots.txt` and `sitemap.xml` without following redirects; emits disallowed paths, sitemap references and up to 100 sitemap URLs. | Dedicated `web.recon.robots` V2 provider makes only two fixed HTTPS GETs, checks pinned scope inside a supervised child, bounds parsing/output, and persists attempt-linked evidence. | Bounded provider is implemented and covered by source/tests; full legacy parity/release qualification remains open. |
| `security_txt` | Fetches `/.well-known/security.txt`, parses recognized RFC 9116 fields, and emits field observations or an informational missing/no-recognized-fields finding; it does not validate `Expires`. | Dedicated `web.recon.security_txt` V2 provider makes one fixed HTTPS GET, checks pinned scope inside a supervised child, bounds headers/body/output, and persists attempt-linked evidence. | Bounded provider is implemented and covered by focused tests; full legacy parity/release qualification remains open. |
| `cookies` | Fetches the target and audits `Set-Cookie` flags (`Secure`, `HttpOnly`, `SameSite`). | Fixed `web.recon.passive` HTTPS profile emits `cookie_insecure` observations from its root GET. | Implemented as a bundled check alias; no separate cookie-only request or contract. |
| `redirects` | Manually follows at most 10 hops, records HTTPS-to-HTTP and cross-origin hops, and stops before contacting a new cross-origin destination. | Dedicated `web.recon.redirect_observe` provider makes exactly one scope-pinned HTTPS GET to `/`, records status and a credential/query/fragment-redacted Location display, classifies HTTP(S) downgrade/cross-origin, and never follows Location. Other schemes are displayed as unsupported destinations, not classified as web origins. Hostname scope resolution may also produce a DNS query and resolver log. | Bounded first-hop observation only; not redirect-chain parity. |
| `waf` | Fingerprints known WAF/CDN signatures from response headers and cookies. | Fixed `web.recon.passive` HTTPS profile emits `waf_detected` observations from its root GET. | Implemented as a bundled check alias; fingerprint coverage remains limited to the provider's fixed signature set. |
| `dns_full` | Checks CAA, DMARC and SPF posture and emits dedicated policy findings. | Dedicated `dns.recon.full` V2 provider makes only fixed CAA(host), TXT(_dmarc.host), and TXT(host) queries with DNS-query scope checks and bounded child execution. | Bounded provider is implemented and covered by focused tests; complete legacy parity/release qualification remains open. |

The legacy HTTP helpers use short per-request socket timeouts, and the DNS
resolver has a timeout setting. However, `ReconRunner` waits for its
`ThreadPoolExecutor` context to close; a scheduler timeout cannot guarantee
that a stuck Python thread has stopped. A V2 implementation therefore needs
hard-bounded execution ownership (for example, a supervised worker process)
before it can claim durable cancellation. The implemented TLS, headers, robots, security.txt, and dns_full providers select fixed inputs, recheck scope in supervised workers, and record results in attempt-linked evidence. Their broader release qualification remains open; absent checks still require separate migrations. The two DNS catalog capabilities are partial overlap, not recon parity. The first
`dns.recon.passive` implementation requires an explicit hostname scope rule
when IP/CIDR rules are configured; Core preflight avoids uncancellable DNS
resolution, then the provider repeats the full scope decision in its supervised
child before querying. Static syntax checks passed; tests were not run, so
runtime readiness, cancellation and evidence-seal behavior remain unqualified.

The `web.recon.redirect_observe` provider and
`workflow plan propose-redirect-recon` authoring path add one fixed root GET.
The response status and first Location value are recorded with credentials,
query and fragment omitted; the provider never follows the Location. This is
first-hop observation only, not full legacy redirect-chain parity. Approval and
submission remain separate steps, and no runtime or release acceptance is
claimed by this source inventory.
