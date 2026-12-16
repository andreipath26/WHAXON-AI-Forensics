# WHAXON tool selections and scope decisions

**Decision date:** 2026-12-14  
**Purpose:** Turn roadmap tool-category language into a bounded, supportable WHAXON portfolio. This is a product-scope and implementation decision, not a claim that the selected integrations are already complete.

## Product boundary

WHAXON is an authorized security-assessment and evidence platform. It is not a digital-forensics suite, mobile-app laboratory, wireless/SDR/hardware toolkit, malware detonation lab, phishing campaign platform or honeypot management system.

The owner explicitly retired these roadmap areas from implementation scope:

- Wireless, SDR and hardware analysis.
- Digital forensics.
- Mobile-app testing.

This review recommends **no native social-engineering campaign-delivery or honeypot-management integration**. They serve separate campaign and monitoring products, not WHAXON's authorized assessment workflow; keep them unselected until a distinct product need is confirmed. Customer-authorized results from excluded or unselected domains may be retained through a generic evidence-import contract; importing evidence does not create a native scanner or analysis capability.

Reverse engineering and malware analysis are restricted to **offline static capability triage** of an explicitly supplied binary. The purpose is to explain evidence relevant to an assessment, not to reverse engineer arbitrary products or run unknown code. The provider must record the sample hash, file type/architecture, tool and rule versions, scan time, and limitations. It must not execute the sample, detonate it, contact external services, extract credentials, establish C2, unpack for execution, or create a post-exploitation path.

Protocol-attack tooling remains limited to the existing, explicitly authorized Nemesis packet-probe capability. Its parity work does not authorize arbitrary protocol fuzzers, network stress tools, or broad packet crafting.

Commercial scanner integration is vendor-neutral structured-result ingestion (SARIF first), with provenance and finding identity preserved. WHAXON will not add one execution adapter per commercial scanner without validated customer demand and a distinct capability that is not already covered.

## Selected integrations

| Roadmap area | Selected option | Why it fits WHAXON | Planned integration boundary | Current status |
|---|---|---|---|---|
| API/OpenAPI and web assessment | OWASP ZAP Automation Framework and OpenAPI add-on | Mature API automation with OpenAPI, SOAP and GraphQL inputs; supports explicit automation plans and machine-readable results. It complements the existing web adapters instead of replacing their narrow jobs. | Import a reviewed OpenAPI document as a scope-bound input; bind every request to approved origin(s), auth context, budget and timeout; require exact approval for active scan rules; collect ZAP JSON/SARIF, preserve alerts as candidates until WHAXON verification. Do not fetch arbitrary remote specs or follow redirects outside the approved origin set. | Selected; no ZAP adapter is declared integrated yet. |
| Source analysis | Semgrep Community Edition engine with WHAXON-owned or individually license-cleared rules | Gives WHAXON a practical static-analysis engine and source locations without bundling an opaque proprietary service. Its rules are a separate licensing surface, so upstream rule packs are not copied by default. | Run against a caller-approved repository revision in an isolated workspace; allow a pinned, reviewed rule-pack set; record engine/rule versions and commit; normalize SARIF; never upload source by default. | Selected conditionally; licensing and rule-pack governance must be implemented before packaging. |
| Dependencies, container images, secrets, IaC, SBOM, SARIF | Trivy | One maintained scanner covers image/filesystem/repository/config/secret/vulnerability/license cases and emits JSON, SARIF and SBOM output. It reduces overlapping adapters and supports local analysis. | Use explicit image digest, repository commit or workspace snapshot; pin scanner/database versions; network database updates are a separate opt-in preflight; redact secret values; retain component and finding provenance; produce CycloneDX/SPDX only when selected and label the exact source. | Selected; no V2 provider is declared integrated yet. |
| Cloud configuration | Prowler | Read-oriented checks across major cloud providers and Kubernetes can deliver account posture findings without WHAXON building cloud APIs and check catalogs itself. | Use short-lived, read-only audit roles; bind provider, organization/account/subscription/project, region set, role identity and credential reference into approval; reject write-capable IAM permissions; restrict collection to declared services; redact resource secrets; no remediation or privilege changes. | Selected; no V2 provider is declared integrated yet. |
| Kubernetes posture | Kubescape for local manifests/Helm and read-only cluster posture | Kubernetes-specific framework/compliance checks are more direct than forcing all cluster semantics into a generic container scan. | First implementation is offline YAML/Helm input. Cluster mode is a separate capability, strictly read-only, with explicit context/namespace scope and no admission-controller, runtime/eBPF, auto-remediation or cluster mutation. | Selected; no V2 provider is declared integrated yet. |
| AI-system surface testing | NVIDIA Garak | It is designed to probe model endpoints and AI applications and its output can be represented as bounded assessment observations. | Add only after target adapters can bind an approved endpoint, provider/model, probe pack, rate/query budget, data policy and stop conditions. Use a reviewed, versioned probe subset; no training, poisoning, exfiltration or arbitrary remote services. Record prompts and responses with configurable sensitive-data redaction. | Selected for a bounded future provider; no adapter is declared integrated yet. |
| Business-logic and browser assessment | WHAXON-owned workflows using the existing bug-bounty/API/browser evidence services | This is product behavior unique to WHAXON; another scanner would duplicate the state/role/authorization evidence model. | Build deterministic endpoint/role matrices, replayable state transitions, browser/API trace capture, invariant checks and evidence-backed retest inside existing assessment services. Keep AI proposals non-authoritative. | Existing capabilities are partial; this remains roadmap implementation, not a new upstream tool. |
| Reverse engineering and malware triage | Mandiant capa | Capa statically reports program capabilities in supported PE/ELF/.NET/shellcode formats. Its Apache-2.0 license and offline analysis model suit a narrow, explainable triage feature. | Accept an explicit local file, compute and bind SHA-256 before/after, run static analysis without network, preserve the tool/rule version and limitations, and label matches as capability hypotheses requiring human interpretation. No execution/detonation. | Selected; no adapter is declared integrated yet. |
| External/commercial scanner results | SARIF 2.1.0 ingestion first | A common result format avoids a brittle collection of proprietary execution adapters and preserves rule IDs, locations and tool provenance. | Validate schemas and URI roots; reject path traversal; preserve original artifact digest; normalize result fingerprints; redact secret snippets; imported results remain unverified until WHAXON's verification workflow accepts them. | First offline CLI ingestion is implemented in PR #348; upstream scanner execution and UI/API import surfaces remain unimplemented/unqualified. |
| Protocol probes | Existing Nemesis adapter | It is already part of the WHAXON portfolio and roadmap; a second packet-tool family would broaden impact without a demonstrated gap. | Preserve explicit packet schemas, approved destination, L2/L3 mode policy, per-attempt budgets, OS confinement and target-host qualification. | Adapter exists; source-backed parity is in PR #338 and host qualification remains open. |

## Selection notes and licensing

The named products are integration candidates, not dependencies to vendor into the WHAXON distribution. Each remains separately installed/versioned and is invoked through a WHAXON-owned adapter. Before enabling a provider, its installed version, license, platform support, command/API surface and data flows must be pinned in provider metadata and verified against the current upstream project.

- ZAP documentation: https://www.zaproxy.org/docs/automate/automation-framework/ and https://www.zaproxy.org/docs/desktop/addons/openapi-support/
- Trivy documentation: https://trivy.dev/docs/latest/guide/configuration/reporting/ and https://trivy.dev/docs/latest/references/configuration/cli/trivy_filesystem/
- Semgrep Community Edition: https://github.com/semgrep/semgrep; Semgrep Community Rules have a separate license and are not assumed cleared for WHAXON redistribution.
- Prowler documentation: https://docs.prowler.com/
- Kubescape: https://github.com/kubescape/kubescape
- Garak: https://github.com/NVIDIA/garak
- Capa and its rules: https://github.com/mandiant/capa and https://github.com/mandiant/capa-rules

## Shared adapter acceptance contract

A selected tool is not complete because an adapter file exists. Each provider must implement and prove:

1. A versioned typed capability manifest with truthful target type, transport, permission, impact, side effects, timeout, readiness, inputs, outputs and limitations.
2. Exact scope and approval binding to the target or immutable local artifact identity, provider version, option set, rule/probe set, budget, identity and expiry.
3. Secret-safe credential handling. Credentials must not enter argv, logs, reports or untrusted AI context. Missing a managed secret transport blocks credentialed use.
4. Fixed-argv or typed API invocation without shell interpolation; constrained environment; process-tree cancellation; bounded stdout/stderr and output artifacts.
5. Redirect, DNS, proxy, cloud-account, region, namespace and artifact-path boundaries appropriate to that provider. A local firewall must not be described as confining a remote proxy or cloud API call.
6. Versioned parsers with schema validation, redaction, stable fingerprints, raw provenance, explicit partial/unsupported outcomes and no success inference from exit code alone.
7. Deterministic fixtures for valid, malformed, oversized, secret-bearing, path-traversal and partial-result cases, plus cancellation/recovery and end-to-end Engine V2 workflow coverage.
8. Readiness separated into registered, installed, smoke-tested, lab-validated and end-to-end-verified. External target/cloud qualification is recorded against an exact candidate and is never inferred from unit tests.

## Disposition of existing roadmap work

Retiring the excluded areas removes them from new implementation and release-completion denominators. It does not silently delete historical design, evidence or user data. Update other roadmap indexes, capability ledgers, UI controls and tests that still advertise excluded categories; remove only active product claims and executable controls whose sole purpose is excluded scope. Preserve generic evidence import and existing unrelated functionality.

The selected tool integrations must be scheduled in the roadmap's existing dependency order. A tool selection is not authorization to install or run the tool, and it does not mark its roadmap work accepted. The initial `whaxon sarif-import` command is offline, schema-bounded and persistence-backed. It stores source tool/rule, safe relative file location, severity, fingerprint, artifact SHA-256 and explicit unverified state as a completed import job. It performs no network access, scanner execution or verification. Repeated imports create separate jobs; cross-import deduplication and UI/API intake remain open.
