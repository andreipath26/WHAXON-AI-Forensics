# WHAXON competitor capability parity backlog

**Prepared:** 2026-12-11  
**Input:** user-supplied “WHAXON vs. 50 competitors — technical capability matrix” (50 entries, dated 2026-12-11).  
**Current WHAXON status:** Engine V2 is active and deployed per owner confirmation. The bug-bounty module is also active and deployed per owner confirmation. No bug-bounty implementation or PR work is part of this backlog.  
**Baseline caveat:** the matrix pins WHAXON at `178267803968f49b0b4fc35ade1ec4e5ca519f82`; main has since advanced through PR #331 to `87ea42745585a9892642ba6642821d4011378fff`. PR #330 added Stage 1 assessment persistence and PR #331 added reviewed lessons to AI planning. Re-audit the WHAXON side of every comparison against the current source before calling an item a verified gap. The matrix is a prioritized evidence source, not a feature acceptance test.

## How to use this backlog

“Do everything competitors do” spans different kinds of organizations: security-testing products, source-code scanners, API protection platforms, EDR/SIEM/SOAR vendors, bug-bounty marketplaces, and consulting or managed-service firms. WHAXON should provide feature parity through a mix of native capabilities, qualified integrations, and clearly named human-delivered services. A connector or roadmap item does not count as parity until its real workflow is tested end to end.

For each item, record one of: **implemented and accepted**, **implemented but unqualified**, **partial**, **integrated**, **partner/service**, or **not planned with owner approval**. Keep the distinction between an observation, an independently supported verification, and an unresolved result.

## 1. Assessment, exposure, and asset coverage

**Compared with:** A Security, XBOW, Horizon3.ai, Pentera, Fleuret, Escape, Terra, MindFort, RunSybil, Ethiack, Hadrian, Bishop Fox, NetSPI/Synack, Detectify, NCC Group, Tenable, Rapid7, Darktrace.

- [ ] Maintain organization, subsidiary/group-company, partner/fleet, engagement, project, application, API, domain, host, cloud account, and asset records with stable IDs, tags, ownership, business criticality, environment, and change history.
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
- [ ] Provide multi-tenant sharing and partner/MSP operations only with explicit customer boundaries, delegated administration, and verifiable isolation.
- [ ] Add data-retention, deletion, residency, backup, restore, and export controls suitable for customer and regulatory requirements.
- [ ] Maintain a permission and threat model for every API, CLI, UI, worker, integration, and headless operation path.

**Acceptance:** Use adversarial tests for cross-tenant access, stale/revoked credentials, role confusion, report leakage, and audit tampering. No UI-only permission may stand in for server-side enforcement.

## 7. Operations, detection, response, and managed capability

**Compared with:** Sekoia, HarfangLab, TEHTRIS, WithSecure, Darktrace, Rapid7, Orange Cyberdefense, Wavestone, Almond, Lexfo, Synacktiv, Quarkslab, SysDream, SCRT/Telsys, NCC Group.

These vendors include entire SOC, EDR, MDR, incident-response, and consulting businesses. The parity path is tested integrations and partner-delivered services unless WHAXON explicitly funds and staffs a separate product line.

- [ ] Integrate with SIEM/event platforms for normalized event ingestion, CTI, detection-rule and alert-correlation references, retention/search metadata, case timelines, and evidence handoff.
- [ ] Add supported alert/case imports with timelines, assignments, comments, notebook notes, edit attribution, and investigation exports.
- [ ] Integrate with EDR/XDR for endpoint inventory, fleet administration, supported OS coverage, telemetry references, prevention/containment actions and their audit; do not claim WHAXON is an endpoint sensor.
- [ ] Provide connector health, ingestion lag, source coverage, deduplication, retention, and replay visibility.
- [ ] Support approved SOAR playbook triggers only through explicit, scoped approvals and recorded effects; recovery must handle uncertain external outcomes.
- [ ] Add incident-response and forensic case templates, chain-of-custody records, evidence acquisition metadata, and controlled handoff to qualified responders.
- [ ] Define managed assessment, MDR, incident-response, and consulting offerings as separately staffed services with qualifications, service boundaries, regional availability, and customer deliverables.
- [ ] Add engagement dashboards for delivery status, remediation trends, repeated findings, and reviewer workload.
- [ ] Provide control/evidence matrices, limitations, and audit-ready reports for specialist assessments and assurance work.
- [ ] Build partner interfaces for human testing, research, reverse engineering, training, crisis response, and qualified assessment delivery where WHAXON does not provide those services.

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

## 10. Bounty marketplace boundary

The supplied matrix compares WHAXON's deployed operator-side bounty workflow with marketplace operators. This backlog does **not** authorize changes to the bug-bounty subsystem, its tests, or any bug-bounty PR. Any future parity decision for researcher portals, public/private programs, payouts, mediation, triage services, reputation, or challenge competitions must be handled under the separate explicit bug-bounty work authorization. Keep the current module's HITL and scope invariants intact.

## 11. Cross-cutting “much more” improvements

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
4. **Enterprise operations:** identity/tenancy, SIEM/EDR/XDR connectors, remediation projects, partner workflows, deployment options, and compliance deliverables.
5. **AI security and advanced differentiation:** agent inventory/telemetry, prompt/tool policies, risk context, local/offline assurance, and independent benchmarks.

Before scheduling implementation, map every checklist item to an existing A001–A282/roadmap requirement or propose a deduplicated new requirement; record source paths, owner, dependencies, tests, acceptance evidence, and exact-candidate qualification. Re-audit the current main source because the supplied matrix baseline predates PR #330 and #331. Do not mark a workstream complete from a design, adapter name, roadmap checkbox, or single green test.

For assurance and consulting competitors, establish qualified partner/service coverage for formal assessment, control mapping, certification scope, reverse engineering, training, crisis response, and independent review. Describe qualifications, scope, and deliverables accurately; do not present software output as a staffed service.

## Comparator coverage index

- **Assessment/exposure vendors (1–15):** exposure inventory, scheduled testing, business context, asset/finding hierarchy, verification, remediation, managed assessment, and agent visibility.
- **Bounty/PTaaS platforms (16–25):** platform services are separately governed; no bounty code changes are included here.
- **Managed security and consultants (26–39):** SIEM/SOAR, EDR/XDR, MDR, incident response, consulting, specialist testing, training, and audit deliverables.
- **Exposure and AppSec vendors (40–48, 50):** vulnerability/exposure management, DAST/API, CI, SAST, SCA, secrets, container/IaC, SBOM, and remediation.
- **AI security vendor (49):** AI application/tool monitoring, inline policy, governance, and audit.
