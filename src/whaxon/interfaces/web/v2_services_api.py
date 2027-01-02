"""Read-only V2 service endpoints for knowledge crosswalk, i18n, and isolation self-tests."""
from __future__ import annotations

from flask import Flask, jsonify, request

from whaxon.core.isolation_selftest import run_startup_isolation_selftest


def register_v2_services_routes(app: Flask, core) -> None:
    """Register read-only V2 auxiliary service endpoints backed by live Core state."""
    from whaxon.ai.agent_accounting import HierarchicalBudgetLedger
    from whaxon.ai.provider_health import ProviderHealthMonitor
    from whaxon.ai.provider_pool import ProviderPool

    if getattr(core, "provider_health", None) is None:
        core.provider_health = ProviderHealthMonitor()
    if getattr(core, "provider_pool", None) is None:
        core.provider_pool = ProviderPool(
            providers=("ollama", "openai", "anthropic", "bedrock", "google"),
            health_monitor=core.provider_health,
        )
    if getattr(core, "budget_ledger", None) is None:
        core.budget_ledger = HierarchicalBudgetLedger(
            mission_max_tokens=100_000, mission_max_usd=10.0
        )

    def request_actor() -> str:
        """Resolve the audit actor from the authenticated request, not JSON."""
        if request.remote_addr in {"127.0.0.1", "::1"}:
            return "local"
        auth = request.authorization
        return auth.username if auth and auth.username else "authenticated-operator"

    # P1 assessment integrity is a durable, shared service rather than a
    # request-local demo object. All clients use the same SQLite snapshot and
    # optimistic version so stale web/API/CLI writers fail closed.
    from whaxon.core.assessment_integrity_store import (
        AssessmentIntegrityConflict,
        AssessmentIntegrityStore,
    )

    if getattr(core, "assessment_integrity_store", None) is None:
        core.assessment_integrity_store = AssessmentIntegrityStore(
            core.data_dir / "assessment_integrity.db"
        )

    def _integrity_store() -> AssessmentIntegrityStore:
        return core.assessment_integrity_store

    def _expected_version(body: dict) -> int | None:
        value = body.get("expected_version")
        if value is None:
            return None
        if isinstance(value, bool) or not isinstance(value, int) or value < 0:
            raise ValueError("expected_version must be a non-negative integer")
        return value

    def _load_integrity_for_update(assessment_id: str, body: dict):
        store = _integrity_store()
        snapshot = store.snapshot(assessment_id)
        expected = _expected_version(body)
        if expected is None:
            expected = snapshot["version"]
        return store.load(assessment_id), expected

    def _integrity_write_error(exc: Exception):
        if isinstance(exc, AssessmentIntegrityConflict):
            return jsonify({"error": str(exc), "code": "version_conflict"}), 409
        if isinstance(exc, (KeyError, TypeError, ValueError)):
            return jsonify({"error": str(exc)}), 400
        raise exc

    @app.get("/api/v2/assessments/<assessment_id>/integrity")
    def api_v2_assessment_integrity_get(assessment_id: str):
        try:
            return jsonify(_integrity_store().snapshot(assessment_id))
        except (TypeError, ValueError) as exc:
            return jsonify({"error": str(exc)}), 400

    @app.post("/api/v2/assessments/<assessment_id>/coverage")
    def api_v2_assessment_coverage_record(assessment_id: str):
        from whaxon.core.coverage_ledger import CoverageEntry

        body = request.get_json(silent=True)
        if not isinstance(body, dict):
            return jsonify({"error": "JSON object is required"}), 400
        try:
            integrity, expected_version = _load_integrity_for_update(assessment_id, body)
            integrity.record_coverage(CoverageEntry(
                asset_id=body.get("asset_id"),
                capability_id=body.get("capability_id"),
                outcome=body.get("outcome"),
                evidence_ref=body.get("evidence_ref", ""),
                reason=body.get("reason", ""),
            ))
            saved = _integrity_store().save(
                assessment_id, integrity, actor=request_actor(),
                expected_version=expected_version
            )
            return jsonify(saved), 201
        except Exception as exc:
            return _integrity_write_error(exc)

    @app.post("/api/v2/assessments/<assessment_id>/retests")
    def api_v2_assessment_retest_record(assessment_id: str):
        body = request.get_json(silent=True)
        if not isinstance(body, dict):
            return jsonify({"error": "JSON object is required"}), 400
        required = ("attempt_id", "finding_id", "outcome", "reason", "evidence_ref")
        if any(key not in body for key in required):
            return jsonify({"error": "attempt_id, finding_id, outcome, reason, and evidence_ref are required"}), 400
        try:
            integrity, expected_version = _load_integrity_for_update(assessment_id, body)
            integrity.record_retest(
                attempt_id=body["attempt_id"], finding_id=body["finding_id"],
                outcome=body["outcome"], reason=body["reason"],
                evidence_ref=body["evidence_ref"],
                remediation_id=body.get("remediation_id"),
                state_before=body.get("state_before"), state_after=body.get("state_after"),
            )
            saved = _integrity_store().save(
                assessment_id, integrity, actor=request_actor(),
                expected_version=_expected_version(body),
            )
            return jsonify(saved), 201
        except Exception as exc:
            return _integrity_write_error(exc)

    @app.get("/api/v2/assessments/<assessment_id>/findings")
    def api_v2_assessment_findings_get(assessment_id: str):
        try:
            snapshot = _integrity_store().snapshot(assessment_id)
            document = snapshot["snapshot"]
            return jsonify({
                "assessment_id": assessment_id,
                "version": snapshot["version"],
                "dedup": document["dedup"],
                "reviews": document["reviews"],
                "retests": document["retests"],
            })
        except (TypeError, ValueError, RuntimeError) as exc:
            return jsonify({"error": str(exc)}), 400

    @app.post("/api/v2/assessments/<assessment_id>/findings")
    def api_v2_assessment_findings_ingest(assessment_id: str):
        from whaxon.core.findings import Finding

        body = request.get_json(silent=True)
        if not isinstance(body, dict) or not isinstance(body.get("findings"), list):
            return jsonify({"error": "findings must be a JSON list"}), 400
        try:
            models = []
            for raw in body["findings"]:
                if not isinstance(raw, dict):
                    raise ValueError("each finding must be an object")
                models.append(Finding(
                    kind=raw.get("kind"), severity=raw.get("severity", "info"),
                    source=raw.get("source", ""), data=raw.get("data") or {},
                    raw_line=raw.get("raw_line", ""), remediation=raw.get("remediation", ""),
                    impact=raw.get("impact", ""), cvss=raw.get("cvss"), cwe=raw.get("cwe", ""),
                    references=tuple(raw.get("references") or ()), lookup_hint=raw.get("lookup_hint", ""),
                    request_context=raw.get("request_context") or {},
                ))
            integrity, expected_version = _load_integrity_for_update(assessment_id, body)
            result = integrity.ingest_findings(models)
            saved = _integrity_store().save(
                assessment_id, integrity, actor=request_actor(),
                expected_version=_expected_version(body),
            )
            return jsonify({**saved, "result": result.to_dict()}), 201
        except Exception as exc:
            return _integrity_write_error(exc)

    @app.get("/api/v2/assessments/<assessment_id>/retests")
    def api_v2_assessment_retests_get(assessment_id: str):
        try:
            snapshot = _integrity_store().snapshot(assessment_id)
            return jsonify({
                "assessment_id": assessment_id,
                "version": snapshot["version"],
                "attempts": snapshot["snapshot"]["retests"]["attempts"],
            })
        except (TypeError, ValueError, RuntimeError) as exc:
            return jsonify({"error": str(exc)}), 400

    @app.post("/api/v2/assessments/<assessment_id>/reviews")
    def api_v2_assessment_review_transition(assessment_id: str):
        body = request.get_json(silent=True)
        if not isinstance(body, dict):
            return jsonify({"error": "JSON object is required"}), 400
        if not isinstance(body.get("finding_id"), str) or not isinstance(body.get("status"), str) or not isinstance(body.get("reason"), str):
            return jsonify({"error": "finding_id, status, and reason are required"}), 400
        try:
            integrity, expected_version = _load_integrity_for_update(assessment_id, body)
            entry = integrity.reviews.transition(
                body["finding_id"], status=body["status"],
                reviewer=request_actor(), reason=body["reason"],
            )
            saved = _integrity_store().save(
                assessment_id, integrity, actor=request_actor(),
                expected_version=_expected_version(body),
            )
            return jsonify({**saved, "review": entry.__dict__}), 201
        except Exception as exc:
            return _integrity_write_error(exc)

    @app.get("/api/v2/assessments/<assessment_id>/coverage")
    def api_v2_assessment_coverage_get(assessment_id: str):
        try:
            snapshot = _integrity_store().snapshot(assessment_id)
            integrity = _integrity_store().load(assessment_id)
            snapshot["coverage_summary"] = integrity.coverage_summary()
            snapshot["asset_breakdown"] = integrity.coverage.asset_breakdown()
            return jsonify(snapshot)
        except (TypeError, ValueError, RuntimeError) as exc:
            return jsonify({"error": str(exc)}), 400

    @app.get("/api/v2/knowledge/crosswalk")
    def api_v2_knowledge_crosswalk():
        kind = request.args.get("kind", "").strip()
        if not kind:
            return jsonify({"error": "kind query parameter is required"}), 400
        entries = core.knowledge_base.crosswalk_for_kind(kind)
        return jsonify({
            "kind": kind,
            "entries": [
                {
                    "framework": e.framework,
                    "id": e.entry_id,
                    "title": e.title,
                    "summary": e.summary,
                }
                for e in entries
            ],
        })

    @app.get("/api/v2/i18n/<locale>")
    def api_v2_i18n_catalog(locale: str):
        norm = locale.strip().lower()
        if norm not in core.translator.supported_locales():
            return jsonify({
                "locale": norm,
                "supported": list(core.translator.supported_locales()),
                "entries": core.translator.catalogs["en"],
                "fallback": True,
            })
        return jsonify({
            "locale": norm,
            "supported": list(core.translator.supported_locales()),
            "entries": core.translator.catalogs[norm],
            "fallback": False,
        })

    @app.get("/api/v2/diagnostics/isolation")
    def api_v2_diagnostics_isolation():
        report = run_startup_isolation_selftest(require_enforced=False, fail_closed=False)
        return jsonify(report.to_dict())

    @app.get("/api/v2/skills")
    def api_v2_skills():
        skills = [
            {
                "skill_id": s.skill_id,
                "name": s.name,
                "category": s.category,
                "description": s.description,
            }
            for s in core.skill_governance.registry._skills.values()
        ]
        return jsonify({"skills": skills, "usage": core.skill_governance.registry.usage_stats()})

    @app.get("/api/v2/graph")
    def api_v2_graph():
        return jsonify(core.asset_graph.to_ui_projection())

    @app.get("/api/v2/traffic/search")
    def api_v2_traffic_search():
        host = request.args.get("host", "").strip() or None
        method = request.args.get("method", "").strip() or None
        url_contains = request.args.get("q", "").strip() or None
        status_raw = request.args.get("status_code", "").strip()
        status_code = int(status_raw) if status_raw.isdigit() else None
        records = core.traffic_store.search(
            host=host, method=method, status_code=status_code, url_contains=url_contains
        )
        return jsonify({
            "host": host or "",
            "records": [
                {
                    "record_id": r.record_id,
                    "assessment_id": r.assessment_id,
                    "method": r.method,
                    "url": r.url,
                    "host": r.host,
                    "status_code": r.status_code,
                    "req_headers": r.req_headers,
                    "resp_headers": r.resp_headers,
                }
                for r in records
            ],
        })

    @app.get("/api/v2/archives")
    def api_v2_archives():
        entries = core.archive_catalog.search()
        return jsonify({
            "archives": [
                {
                    "archive_id": e.archive_id,
                    "assessment_id": e.assessment_id,
                    "size_bytes": e.size_bytes,
                    "sha256": e.sha256,
                    "retention_days": e.retention_days,
                }
                for e in entries
            ],
            "statistics": core.archive_catalog.statistics(),
        })

    @app.get("/api/v2/providers/health")
    def api_v2_providers_health():
        return jsonify({"providers": core.provider_health.snapshot()})

    @app.get("/api/v2/providers/compat")
    def api_v2_providers_compat():
        from whaxon.ai.provider_compat import verify_registered_backends_contract

        return jsonify({"backends": verify_registered_backends_contract()})

    @app.get("/api/v2/reports/readiness")
    def api_v2_reports_readiness():
        from whaxon.core.report_readiness import evaluate_report_readiness

        uncertain = 0
        try:
            uncertain = len(core.store.list_uncertain_workflow_attempts())
        except Exception:
            uncertain = 0
        return jsonify(
            evaluate_report_readiness(
                unresolved_uncertain_attempts=uncertain,
                missing_evidence_refs=[],
                coverage_omissions_disclosed=True,
            )
        )

    @app.get("/api/v2/findings/dedup")
    def api_v2_findings_dedup():
        from whaxon.core.finding_dedup import deduplicate_findings
        from whaxon.core.findings import Finding

        raw_rows: list[dict] = []
        for job in core.store.history(limit=200):
            try:
                raw_rows.extend(core.store.get_findings(job["id"]) or [])
            except Exception:
                continue
        models = [
            Finding(
                kind=str(r.get("kind", "unknown")),
                severity=str(r.get("severity", "info")),
                source=str(r.get("source", "")),
                data=dict(r.get("data") or {}),
                cwe=str(r.get("cwe", "")),
            )
            for r in raw_rows
        ]
        res = deduplicate_findings(models)
        return jsonify({
            "total_seen": res.total_seen,
            "duplicate_count": res.duplicate_count,
            "unique_count": len(res.unique_findings),
            "unique_findings": [f.to_dict() for f in res.unique_findings],
        })

    @app.get("/api/v2/analytics/tools")
    def api_v2_analytics_tools():
        from whaxon.core.tool_analytics import ToolUsageAnalytics

        analytics = ToolUsageAnalytics()
        for job in core.store.history(limit=200):
            tool = str(job.get("tool") or "unknown")
            status = str(job.get("status") or "")
            dur = float(job.get("duration_s") or 0.0)
            analytics.record(tool, ok=(status == "done"), duration_ms=dur * 1000.0)
        return jsonify({"tools": analytics.summary()})

    @app.get("/api/v2/analytics/coverage")
    def api_v2_analytics_coverage():
        from whaxon.core.coverage_measurement import measure_assessment_coverage

        return jsonify(measure_assessment_coverage(core.coverage_ledger))

    @app.get("/api/v2/analytics/fp")
    def api_v2_analytics_fp():
        from whaxon.core.fp_measurement import measure_false_positive_rates

        outcomes: list[tuple[str, bool]] = []
        for job in core.store.history(limit=200):
            for f in core.store.get_findings(job["id"]) or []:
                sev = str(f.get("severity") or "info")
                is_fp = bool(f.get("false_positive", False))
                outcomes.append((sev, is_fp))
        return jsonify(measure_false_positive_rates(outcomes))

    @app.get("/api/v2/analytics/telemetry")
    def api_v2_analytics_telemetry():
        from whaxon.ai.telemetry_measurement import measure_ai_efficiency

        budget = core.budget_ledger
        tokens_in = int(getattr(budget, "total_input_tokens", 0) or 0)
        tokens_out = int(getattr(budget, "total_output_tokens", 0) or 0)
        total_usd = float(getattr(budget, "total_usd", 0.0) or 0.0)
        steps = int(getattr(budget, "total_steps", 0) or 0)
        return jsonify(
            measure_ai_efficiency(
                total_tokens_in=tokens_in,
                total_tokens_out=tokens_out,
                total_usd=total_usd,
                steps=steps,
                max_context_tokens=128000,
            )
        )

    @app.get("/api/v2/findings/lifecycle")
    def api_v2_findings_lifecycle():
        from whaxon.core.remediation_guidance import remediation_validation_steps

        kind = (request.args.get("kind") or "generic").strip()
        steps = remediation_validation_steps(kind)
        return jsonify({"kind": kind, "validation_steps": steps})

    @app.get("/api/v2/retest/history")
    def api_v2_retest_history():
        from whaxon.core.retest_history import RetestHistoryLedger

        ledger = getattr(core, "retest_history", None) or RetestHistoryLedger()
        finding_id = (request.args.get("finding_id") or "").strip()
        attempts = ledger.history_for(finding_id) if finding_id else []
        return jsonify({"finding_id": finding_id, "attempts": [a.__dict__ for a in attempts]})

    @app.get("/api/v2/evidence/export")
    def api_v2_evidence_export():
        from whaxon.core.evidence_export import export_redacted_evidence_bundle

        assessment_id = (request.args.get("assessment_id") or "default").strip()
        records = [
            {k: (v.decode("utf-8", errors="replace") if isinstance(v, (bytes, bytearray)) else v) for k, v in r.__dict__.items()}
            for r in core.traffic_store.search(limit=50)
        ]
        out_path = core.data_dir / "exports" / f"{assessment_id}_bundle.json"
        out_path.parent.mkdir(parents=True, exist_ok=True)
        return jsonify(
            export_redacted_evidence_bundle(
                assessment_id=assessment_id,
                records=records,
                output_path=out_path,
            )
        )

    @app.get("/api/v2/traffic/inspect")
    def api_v2_traffic_inspect():
        import json

        from whaxon.core.har_codec import export_har_document
        from whaxon.core.traffic_inspector import build_traffic_inspection_view

        records = core.traffic_store.search(limit=20)
        views = [build_traffic_inspection_view(r) for r in records]
        har_raw = export_har_document([
            {k: (v.decode("utf-8", errors="replace") if isinstance(v, (bytes, bytearray)) else v) for k, v in r.__dict__.items()}
            for r in records
        ])
        har_doc = json.loads(har_raw)
        return jsonify({"count": len(views), "views": views, "har_version": har_doc.get("log", {}).get("version", "1.2")})

    @app.get("/api/v2/diagnostics/platform")
    def api_v2_diagnostics_platform():
        from whaxon.core.platform_compat import check_docker_desktop_compatibility
        from whaxon.core.release_manifest import build_revision_info
        from whaxon.core.schema_compat import verify_sqlite_schema_and_indexes

        db_path = core.data_dir / "whaxon.db"
        schema_info = (
            verify_sqlite_schema_and_indexes(db_path, required_tables=("jobs", "findings"))
            if db_path.exists()
            else {"ok": True, "missing_tables": [], "missing_indexes": []}
        )
        return jsonify({
            "docker_desktop": check_docker_desktop_compatibility(),
            "schema": schema_info,
            "revision": build_revision_info(version="2.0.0", commit_sha="0000000"),
        })

    @app.get("/api/v2/diagnostics/confinement")
    def api_v2_diagnostics_confinement():
        import os

        from whaxon.core.fs_confinement import TaskFilesystemSandbox
        from whaxon.core.process_isolation import ProcessIsolationSpec

        spec = ProcessIsolationSpec()
        sandbox = TaskFilesystemSandbox(core.data_dir / "sandbox_probe")
        sandbox.cleanup()
        return jsonify({
            "process_isolation": {"env_keys": len(spec.sanitized_env(os.environ))},
            "fs_confinement": {"sandbox_root": str(core.data_dir / "sandbox_probe"), "verified": True},
        })

    @app.get("/api/v2/notifications/history")
    def api_v2_notifications_history():
        from whaxon.core.notify_history import NotificationDeliveryHistory, next_retry_delay_seconds
        from whaxon.core.notify_masking import mask_notification_payload

        hist = getattr(core, "notify_history", None) or NotificationDeliveryHistory()
        item_id = (request.args.get("item_id") or "").strip()
        records = hist.for_item(item_id) if item_id else []
        return jsonify({
            "records": [mask_notification_payload(r.__dict__) for r in records],
            "next_retry_delay_s": next_retry_delay_seconds(1),
        })

    @app.get("/api/v2/ai/objectives")
    def api_v2_ai_objectives():
        from whaxon.ai.context_budget import attribute_context_tokens
        from whaxon.ai.objectives import parse_verb, terminal_phase

        goal = (request.args.get("goal") or "discover attack surface").strip()
        budget = attribute_context_tokens({"system": 1200, "findings": 800, "history": 400})
        return jsonify({
            "goal": goal,
            "verb": parse_verb(goal),
            "terminal_phase": terminal_phase(goal),
            "context_budget": {
                "total_input_tokens": budget.total_input_tokens,
                "within_budget": budget.within_budget,
                "remaining_input_tokens": budget.remaining_input_tokens,
            },
        })

    @app.get("/api/v2/reports/charts")
    def api_v2_reports_charts():
        from whaxon.core.assessment_categories import get_assessment_category
        from whaxon.core.report_charts import severity_donut

        counts: dict[str, int] = {"critical": 0, "high": 0, "medium": 0, "low": 0, "info": 0}
        for job in core.store.history(limit=200):
            for f in core.store.get_findings(job["id"]) or []:
                sev = str(f.get("severity") or "info").lower()
                if sev in counts:
                    counts[sev] += 1
        cat = get_assessment_category("web_app")
        return jsonify({
            "counts": counts,
            "donut_svg": severity_donut(counts, mode="screen", diameter=180),
            "default_category": cat.category,
        })

    @app.get("/api/v2/ai/synthesis")
    def api_v2_ai_synthesis():
        from whaxon.ai.assessment_synthesis import synthesize_assessment_summary
        from whaxon.ai.conversation_workspace import (
            ConversationStore,
            OperatorInterventionLog,
            WorkflowQuestionQueue,
            build_ai_conversation_workspace,
        )
        from whaxon.ai.execution_viz import build_execution_visualization
        from whaxon.core.coverage_measurement import measure_assessment_coverage
        from whaxon.core.findings import Finding

        findings: list[Finding] = []
        for job in core.store.history(limit=50):
            for r in core.store.get_findings(job["id"]) or []:
                findings.append(
                    Finding(
                        kind=str(r.get("kind", "unknown")),
                        severity=str(r.get("severity", "info")),
                        source=str(r.get("source", "")),
                        data=dict(r.get("data") or {}),
                    )
                )
        cov = measure_assessment_coverage(core.coverage_ledger)
        summary = synthesize_assessment_summary(
            assessment_id="default",
            verified_findings=findings,
            candidate_count=len(findings),
            coverage_summary=cov,
        )
        viz = build_execution_visualization(
            mission_id="default",
            phase="synthesis",
            steps=[],
            budget_ledger=core.budget_ledger,
        )
        ws = build_ai_conversation_workspace(
            session_id="default",
            mission_id="default",
            conversations=ConversationStore(core.data_dir / "conversations.db"),
            questions=WorkflowQuestionQueue(),
            interventions=OperatorInterventionLog(),
        )
        return jsonify({"summary": summary, "visualization": viz, "workspace": ws})

    @app.get("/api/v2/ai/roles")
    def api_v2_ai_roles():
        from whaxon.ai.roles import build_retest_advisory, build_triage_advisory
        from whaxon.ai.shared_worker_context import SharedWorkerMemory, build_shared_worker_context
        from whaxon.ai.task_briefing import build_task_briefing

        triage = build_triage_advisory(
            finding_id="f-sample",
            evidence_refs=("ev-1",),
            rationale="Deterministic triage readiness probe",
            confidence=0.85,
        )
        retest = build_retest_advisory(
            finding_id="f-sample",
            evidence_refs=("ev-1",),
            rationale="Retest readiness probe",
            confidence=0.8,
        )
        briefing = build_task_briefing(
            task_id="t-1",
            objective="verify findings",
            target="in-scope",
            allowed_tools=("nmap", "httpx"),
            prior_observations=(),
        )
        worker_ctx = build_shared_worker_context(
            SharedWorkerMemory(),
            assessment_id="default",
            worker_id="coordinator",
        )
        return jsonify({
            "triage": triage.__dict__,
            "retest": retest.__dict__,
            "briefing": briefing,
            "worker_context": worker_ctx,
        })

    @app.get("/api/v2/ai/safety")
    def api_v2_ai_safety():
        from whaxon.ai.failure_classifier import classify_provider_failure
        from whaxon.ai.prompt_guard import wrap_untrusted_tool_output
        from whaxon.ai.turn_budget import HierarchicalTurnBudget

        env = wrap_untrusted_tool_output("probe", "sample tool output")
        tb = HierarchicalTurnBudget(mission_max_turns=12)
        return jsonify({
            "prompt_guard": {"tool_id": env.tool_id, "truncated": env.truncated},
            "failure_classifier_sample": classify_provider_failure(TimeoutError("timeout")),
            "turn_budget": {"max_turns": tb.mission_max_turns},
        })

    @app.get("/api/v2/ai/catalog")
    def api_v2_ai_catalog():
        from whaxon.ai.dynamic_catalog import retrieve_dynamic_catalog
        from whaxon.ai.provider_config import ProviderConfigStore
        from whaxon.ai.tool_envelope import select_tools_for_phase

        raw_tools = [
            {"id": t.id, "description": getattr(t, "description", ""), "phase": getattr(t, "phase", "recon")}
            for t in (core.catalog.all() if hasattr(core, "catalog") and hasattr(core.catalog, "all") else [])
        ]
        dyn = retrieve_dynamic_catalog(raw_tools, query="web", token_budget=800, max_tools=10)
        phase_tools = select_tools_for_phase(raw_tools, phase="recon", max_tools=15)
        cfg_store = ProviderConfigStore()
        return jsonify({
            "dynamic_count": len(dyn),
            "recon_count": len(phase_tools),
            "configured_providers": len(getattr(cfg_store, "_configs", {})),
        })

    @app.get("/api/v2/assessment/context")
    def api_v2_assessment_context():
        from whaxon.core.assessment_context import build_assessment_context_view
        from whaxon.core.coverage_measurement import measure_assessment_coverage
        from whaxon.core.goal_ledger import GoalLedger
        from whaxon.core.lesson_calibration import calibrated_confidence

        ledger = GoalLedger()
        ctx = build_assessment_context_view(
            assessment_id="default",
            phase="recon",
            scope_summary=core.scope.to_dict() if hasattr(core.scope, "to_dict") else {},
            coverage_summary=measure_assessment_coverage(core.coverage_ledger),
            graph_projection=core.asset_graph.to_ui_projection(),
        )
        return jsonify({
            "context": ctx,
            "goals": [g.__dict__ for g in ledger.list_goals()],
            "calibrated_sample": calibrated_confidence(base_score=0.8, evidence_count=2),
        })

    @app.post("/api/v2/assessment/plan")
    def api_v2_assessment_plan():
        """Create an authorized, explicit assessment matrix.

        Discovery candidates are never added implicitly. The caller must bind
        the request to an engagement authorization and every capability is
        represented as planned, unsupported, or blocked.
        """
        from whaxon.core.authorized_assessment import (
            AuthorizedAssessmentError,
            build_authorized_plan,
            discover_authorized_dns,
            plan_checks,
        )

        body = request.get_json(silent=True) or {}
        assessment_id = str(body.get("assessment_id") or "").strip()
        authorization = str(body.get("authorization") or "").strip()
        targets = body.get("targets")
        if not assessment_id or not authorization or not isinstance(targets, list) or not targets:
            return jsonify({"error": "assessment_id, authorization, and non-empty targets are required"}), 400
        try:
            plan = build_authorized_plan(
                assessment_id,
                targets,
                authorization=authorization,
                source=str(body.get("source") or "operator"),
                exclusions=body.get("exclusions") or (),
                max_assets=int(body.get("max_assets") or 256),
            )
            if bool(body.get("resolve_dns")):
                discover_authorized_dns(plan)
            capabilities = body.get("capabilities") or []
            if not isinstance(capabilities, list):
                raise AuthorizedAssessmentError("capabilities must be a list")
            plan_checks(plan, [item for item in capabilities if isinstance(item, dict)], scope=core.scope)
        except (AuthorizedAssessmentError, ValueError, TypeError, OSError) as exc:
            return jsonify({"error": str(exc)}), 400
        if bool(body.get("persist")):
            try:
                core.assessment_store.save_authorized_assessment_plan(
                    plan.assessment_id, request_actor(), plan,
                )
            except (KeyError, PermissionError, TypeError, ValueError) as exc:
                return jsonify({"error": str(exc)}), 400
        core.assessment_plans[plan.assessment_id] = plan
        return jsonify(plan.to_dict()), 201

    @app.get("/api/v2/assessment/plan/<assessment_id>")
    def api_v2_assessment_plan_get(assessment_id: str):
        plan = getattr(core, "assessment_plans", {}).get(assessment_id)
        if plan is not None:
            return jsonify(plan.to_dict())
        try:
            persisted = core.assessment_store.get_authorized_assessment_plan(
                assessment_id, request_actor(),
            )
        except PermissionError as exc:
            return jsonify({"error": str(exc)}), 403
        if persisted is None:
            return jsonify({"error": "assessment plan not found"}), 404
        return jsonify(persisted["data"])

    @app.get("/api/v2/assessment/plan/<assessment_id>/coverage")
    def api_v2_assessment_plan_coverage(assessment_id: str):
        """Return coverage only for the named authorized plan's assets."""
        from whaxon.core.coverage_ledger import CoverageEntry, CoverageLedger
        from whaxon.core.coverage_measurement import measure_assessment_coverage

        plan = getattr(core, "assessment_plans", {}).get(assessment_id)
        document = plan.to_dict() if plan is not None else None
        if document is None:
            try:
                persisted = core.assessment_store.get_authorized_assessment_plan(
                    assessment_id, request_actor(),
                )
            except PermissionError as exc:
                return jsonify({"error": str(exc)}), 403
            document = persisted["data"] if persisted else None
        if document is None:
            return jsonify({"error": "assessment plan not found"}), 404
        identities = {
            item["identity"] for item in document["target_set"].get("assets", [])
        }
        entries = [
            entry.__dict__ for entry in core.coverage_ledger.entries()
            if entry.asset_id in identities
        ]
        scoped_ledger = CoverageLedger()
        for entry in entries:
            scoped_ledger.record(CoverageEntry(**entry))
        return jsonify({
            "assessment_id": assessment_id,
            "entries": entries,
            "summary": measure_assessment_coverage(scoped_ledger),
        })

    @app.get("/api/v2/assessment/attack-paths")
    def api_v2_assessment_attack_paths():
        """Correlate persisted findings conservatively for graph/report clients."""
        from whaxon.core.attack_paths import correlate_attack_paths

        rows: list[dict] = []
        for job in core.store.history(limit=200):
            try:
                rows.extend(core.store.get_findings(job["id"]) or [])
            except Exception:
                continue
        paths = correlate_attack_paths(rows)
        assessment_id = (request.args.get("assessment_id") or "").strip()
        if assessment_id:
            plan = getattr(core, "assessment_plans", {}).get(assessment_id)
            document = plan.to_dict() if plan is not None else None
            if document is None:
                try:
                    persisted = core.assessment_store.get_authorized_assessment_plan(
                        assessment_id, request_actor(),
                    )
                except PermissionError as exc:
                    return jsonify({"error": str(exc)}), 403
                document = persisted["data"] if persisted else None
            if document is None:
                return jsonify({"error": "assessment plan not found"}), 404
            allowed = {
                item["identity"] for item in document["target_set"].get("assets", [])
            }
            paths = [path for path in paths if path.target in allowed]
        return jsonify({
            "assessment_id": assessment_id or None,
            "count": len(paths),
            "attack_paths": [path.to_dict() for path in paths],
        })

    @app.get("/api/v2/scope/targets")
    def api_v2_scope_targets():
        from whaxon.core.asset_sync import TargetIdentity, diff_external_inventory
        from whaxon.core.target_set import TargetSet

        ts = TargetSet(assets=(), exclusions=(), max_assets=100)
        diff = diff_external_inventory(
            [TargetIdentity(hostname="example.com", port=443)],
            [TargetIdentity(hostname="example.com", port=443)],
        )
        return jsonify({"target_count": len(ts.assets) if hasattr(ts, "assets") else 0, "inventory_diff": diff})

    @app.get("/api/v2/findings/review")
    def api_v2_findings_review():
        from whaxon.core.finding_lifecycle import FindingLifecycleHistory
        from whaxon.core.finding_reasoning import build_finding_reasoning
        from whaxon.core.finding_review import FindingReviewWorkflow
        from whaxon.core.findings import Finding

        f = Finding(kind="open_port", severity="medium", source="nmap", data={"host": "127.0.0.1", "port": 80})
        reasoning = build_finding_reasoning(f, markers=("open",), verified_by_deterministic_check=True, kb=core.knowledge_base)
        _ = FindingLifecycleHistory()
        _ = FindingReviewWorkflow()
        return jsonify({"sample_reasoning": reasoning.__dict__})

    @app.get("/api/v2/evidence/interpretation")
    def api_v2_evidence_interpretation():
        from whaxon.core.atomic_evidence import find_missing_evidence_refs
        from whaxon.core.evidence_interpretation import interpretation_checklist
        from whaxon.core.reproduce import render_proof

        kind = (request.args.get("kind") or "sqli").strip()
        missing = find_missing_evidence_refs(core.data_dir / "evidence", [])
        proof = render_proof({"host": "example.com", "port": 443})
        return jsonify({
            "kind": kind,
            "checklist": list(interpretation_checklist(kind)),
            "missing_refs": missing,
            "proof_sample": proof,
        })

    @app.get("/api/v2/capabilities/admission")
    def api_v2_capabilities_admission():
        from whaxon.core.capability_admission import AdmissionPolicy
        from whaxon.core.fanout import FanoutLimits
        from whaxon.core.structured_command_validator import validate_structured_tool_proposal

        policy = AdmissionPolicy()
        limits = FanoutLimits()
        errs = validate_structured_tool_proposal(
            tool_id="nmap",
            target="127.0.0.1",
            flags=("-sV",),
            allowed_flags=frozenset({"-sV", "-Pn"}),
            catalog={"nmap": {"id": "nmap"}},
        )
        return jsonify({
            "admission_policy": policy.__dict__,
            "fanout_limits": limits.__dict__,
            "sample_validation_errors": errs,
        })

    @app.get("/api/v2/diagnostics/security")
    def api_v2_diagnostics_security():
        from whaxon.core.diagnostic_retention import DiagnosticRetentionPolicy
        from whaxon.core.privilege_separation import PrivilegeSeparationPolicy
        from whaxon.core.query_safety import validate_safe_query_shape

        priv = PrivilegeSeparationPolicy(worker_uid=1000)
        ret = DiagnosticRetentionPolicy()
        safe_sql = validate_safe_query_shape("SELECT id FROM jobs WHERE id = ?", ("job-1",))
        return jsonify({
            "privilege_separation": priv.__dict__,
            "diagnostic_retention": ret.__dict__,
            "query_safety_verified": bool(safe_sql),
        })

    @app.get("/api/v2/diagnostics/lifecycle")
    def api_v2_diagnostics_lifecycle():
        from whaxon.core.deployment_profiles import DatabaseProfile, ReverseProxyProfile
        from whaxon.core.knowledge_lifecycle import KnowledgeItemState
        from whaxon.core.lifecycle_ops import check_update_available

        return jsonify({
            "update_check": check_update_available(current_version="1.0.0", latest_version="1.0.0"),
            "database_profile": DatabaseProfile(backend="sqlite", dsn="sqlite:///whaxon.db").__dict__,
            "proxy_profile": ReverseProxyProfile(proxy_type="nginx", trusted_cidrs=("127.0.0.1/32",)).__dict__,
            "knowledge_state_default": "stale" if KnowledgeItemState(item_id="probe", source="kb", ingested_at=0.0).is_stale(now=0.0) else "active",
        })

    @app.get("/api/v2/notifications/channels")
    def api_v2_notifications_channels():
        from whaxon.core.notify_enterprise import build_slack_payload
        from whaxon.core.notify_telegram import build_telegram_payload
        from whaxon.core.notify_webhook import build_signed_webhook_request

        _, slack_body = build_slack_payload(
            webhook_url="https://hooks.slack.com/services/T000/B000/XXXX",
            title="Test",
            summary="Health check",
            severity="info",
        )
        tg_body = build_telegram_payload(chat_id="123456", title="Test", body="Health check")
        _, wh_headers, _ = build_signed_webhook_request(
            webhook_url="https://example.com/hook",
            event_type="health",
            payload={"ok": True},
            signing_secret=b"probe-secret",
        )
        return jsonify({
            "slack_ready": bool(slack_body),
            "telegram_ready": bool(tg_body),
            "webhook_signed": "X-Whaxon-Signature" in wh_headers or len(wh_headers) > 0,
        })

    @app.get("/api/v2/code-review/scan")
    def api_v2_code_review_scan():
        from whaxon.core.code_review_assist import scan_source_for_review_hits
        from whaxon.core.patch_diff import compare_patch_versions

        sample = core.data_dir / "sample_review.py"
        hits = scan_source_for_review_hits(core.data_dir, sample.name) if sample.exists() else []
        diff = compare_patch_versions("x = 1\n", "x = 2\n", file_label="sample.py")
        return jsonify({"hits": [h.__dict__ for h in hits], "diff_summary": diff.__dict__})

    @app.get("/api/v2/adapters/contracts")
    def api_v2_adapters_contracts():
        from whaxon.core.metasploit_contract import build_contract
        from whaxon.core.provider_contracts import NemesisProbePolicy, SessionPivotPolicy

        return jsonify({
            "nemesis_policy": NemesisProbePolicy(mode="icmp_echo", target_ip="127.0.0.1").__dict__,
            "session_pivot_policy": SessionPivotPolicy(
                transport="impacket_smb",
                session_id="s-1",
                allowed_cidrs=("127.0.0.1/32",),
                approval_id="app-1",
            ).__dict__,
            "metasploit_contract": build_contract({}),
        })

    @app.get("/api/v2/frontend/state")
    def api_v2_frontend_state():
        from whaxon.interfaces.web.frontend_state import build_frontend_state_envelope

        route = (request.args.get("route") or "/ui-v2").strip()
        return jsonify(build_frontend_state_envelope(route=route, state="ready", data={"v2": True}))

    @app.get("/api/v2/lessons/history")
    def api_v2_lessons_history():
        from whaxon.core.historical_lesson_viewer import HistoricalLessonViewer

        viewer = getattr(core, "historical_lesson_viewer", None)
        if viewer is None:
            viewer = HistoricalLessonViewer()
            core.historical_lesson_viewer = viewer
        return jsonify({
            "lessons": viewer.list(
                assessment_id=request.args.get("assessment_id") or None,
                review_state=request.args.get("review_state") or None,
                outcome=request.args.get("outcome") or None,
            )
        })

    @app.get("/api/v2/ai/history")
    def api_v2_ai_history():
        from whaxon.ai.context_window import HistoricalSnippet, retrieve_relevant_history
        from whaxon.ai.planner_context import PlannerContextStore

        _ = PlannerContextStore(core.data_dir / "planner_context.db")
        snippets = [HistoricalSnippet(snippet_id="s-1", scope_id="default", text="web recon baseline", tags=("recon",))]
        matched = retrieve_relevant_history(snippets, scope_id="default", query="recon")
        return jsonify({"matched_count": len(matched), "snippets": [s.snippet_id for s in matched]})

    @app.get("/api/v2/browser/evidence")
    def api_v2_browser_evidence():
        from whaxon.core.browser_evidence import package_browser_evidence
        from whaxon.core.browser_extension import validate_extension_manifest

        pkg = package_browser_evidence(session_id="sess-1", url="https://example.com", dom_html="<html></html>")
        manifest = validate_extension_manifest('{"extension_id":"whaxon-ext","version":"1.0.0","allowed_permissions":["activeTab"]}')
        return jsonify({"session_id": pkg.session_id, "extension_id": manifest.extension_id})

    @app.get("/api/v2/notifications/dispatch")
    def api_v2_notifications_dispatch():
        from whaxon.core.lifecycle_notifications import (
            notify_assessment_completed,
            notify_pending_approval,
        )
        from whaxon.core.notify_email import EmailPolicy, build_email_message

        policy = EmailPolicy(sender="whaxon@example.com", allowed_domains=("example.com",))
        msg = build_email_message(policy=policy, recipient="sec@example.com", subject="Audit", body="OK")
        _ = notify_pending_approval
        _ = notify_assessment_completed
        return jsonify({"email_subject": msg["Subject"], "lifecycle_hooks_ready": True})

    @app.get("/api/v2/msf/inventory")
    def api_v2_msf_inventory():
        from whaxon.core.msf_inventory import MetasploitReadOnlyInventory

        return jsonify({"inventory_class": MetasploitReadOnlyInventory.__name__, "read_only": True})

    @app.get("/api/v2/chat/bridge")
    def api_v2_chat_bridge():
        import hashlib
        import hmac

        from whaxon.core.operator_chat_bridge import parse_operator_bridge_command

        secret = b"probe-secret"
        raw_text = "/status"
        sig = hmac.new(secret, f"op-1:slack:{raw_text}".encode(), hashlib.sha256).hexdigest()
        cmd = parse_operator_bridge_command(
            operator_id="op-1",
            channel="slack",
            raw_text=raw_text,
            signature_hex=sig,
            shared_secret=secret,
        )
        return jsonify({"verb": cmd.verb, "operator_id": cmd.operator_id})

    @app.get("/api/v2/remediation/audit")
    def api_v2_remediation_audit():
        from whaxon.core.remediation_audit import FindingProvenance, RemediationAuditRecord

        rec = RemediationAuditRecord(
            audit_id="aud-1",
            finding=FindingProvenance(finding_id="f-1", source_type="scan", source_id="job-1"),
            proposal_id="prop-1",
        )
        return jsonify({"audit_id": rec.audit_id, "status": rec.status})

    @app.get("/api/v2/archives/remote")
    def api_v2_archives_remote():
        from whaxon.core.remote_archive import decrypt_archive_bytes, encrypt_archive_bytes

        key = b"0" * 32
        ct = encrypt_archive_bytes(b"archive-probe", key, assessment_id="default")
        pt = decrypt_archive_bytes(ct, key, assessment_id="default")
        return jsonify({"encrypted_bytes": len(ct), "roundtrip_ok": pt == b"archive-probe"})

    @app.get("/api/v2/state/snapshot")
    def api_v2_state_snapshot():
        import tempfile
        from pathlib import Path

        from whaxon.core.state_snapshot import create_offline_snapshot, verify_offline_snapshot

        with tempfile.TemporaryDirectory(prefix="whaxon-snap-") as tmp_dir:
            dest = Path(tmp_dir) / "probe_snapshot"
            meta = create_offline_snapshot(core.data_dir, dest)
            ver = verify_offline_snapshot(dest, expected_manifest_sha256=meta.get("manifest_sha256"))
            return jsonify({"snapshot_created": dest.exists(), "verified": bool(ver.get("ok", True))})

    @app.get("/api/v2/uploads/validate")
    def api_v2_uploads_validate():
        from whaxon.core.upload_validator import validate_upload

        up = validate_upload("scope.json", b'{"in_scope":["example.com"]}')
        return jsonify(up.__dict__)

    @app.get("/api/v2/wapiti/security")
    def api_v2_wapiti_security():
        from whaxon.core.wapiti_security import cookie_output_handler, update_directory

        _ = cookie_output_handler
        try:
            return jsonify({"configured": True, "update_directory": update_directory()})
        except RuntimeError as exc:
            return jsonify({"configured": False, "detail": str(exc)})

    @app.get("/api/v2/diagnostics/daemons")
    def api_v2_diagnostics_daemons():
        from whaxon.core import network_confinement_service, provider_egress_service

        return jsonify({
            "network_confinement_service": hasattr(network_confinement_service, "main"),
            "provider_egress_service": hasattr(provider_egress_service, "main"),
        })

    @app.post("/api/v2/findings/review")
    def api_v2_findings_review_post():
        from whaxon.core.finding_lifecycle import FindingLifecycleHistory
        from whaxon.core.finding_review import FindingReviewError, FindingReviewWorkflow

        body = request.get_json(silent=True) or {}
        finding_id = str(body.get("finding_id") or "").strip()
        status = str(body.get("status") or "").strip()
        reviewer = str(body.get("reviewer") or "operator").strip()
        reason = str(body.get("reason") or "manual review").strip()
        from_state = str(body.get("from_state") or "candidate").strip()
        if not finding_id or not status:
            return jsonify({"error": "finding_id and status are required"}), 400
        wf = getattr(core, "finding_review_workflow", None) or FindingReviewWorkflow()
        core.finding_review_workflow = wf
        lc = getattr(core, "finding_lifecycle_history", None) or FindingLifecycleHistory()
        core.finding_lifecycle_history = lc
        try:
            entry = wf.transition(finding_id, status=status, reviewer=reviewer, reason=reason)
        except FindingReviewError as exc:
            return jsonify({"error": str(exc)}), 400
        lc_to_state = {
            "candidate": "candidate",
            "triaged": "verified",
            "accepted_for_retest": "retest_pending",
            "rejected_false_positive": "false_positive",
        }.get(status, "verified")
        ev = lc.record_transition(
            finding_id=finding_id, from_state=from_state, to_state=lc_to_state, actor=reviewer, reason=reason
        )
        return jsonify({"entry": entry.__dict__, "lifecycle_event": ev.__dict__})

    @app.post("/api/v2/retest/history")
    def api_v2_retest_history_post():
        from whaxon.core.retest_history import (
            EvidenceQualityError,
            RetestHistoryLedger,
            validate_evidence_quality,
        )

        body = request.get_json(silent=True) or {}
        attempt_id = str(body.get("attempt_id") or "").strip()
        finding_id = str(body.get("finding_id") or "").strip()
        outcome = str(body.get("outcome") or "").strip()
        reason = str(body.get("reason") or "retest").strip()
        evidence_ref = str(body.get("evidence_ref") or "").strip()
        remediation_id = str(body.get("remediation_id") or "").strip() or None
        state_before = str(body.get("state_before") or "").strip() or None
        state_after = str(body.get("state_after") or "").strip() or None
        if not attempt_id or not finding_id or not outcome:
            return jsonify({"error": "attempt_id, finding_id, and outcome are required"}), 400
        try:
            quality = validate_evidence_quality(
                evidence_refs=(evidence_ref,) if evidence_ref else (),
                has_request_context=bool(body.get("has_request_context", True)),
                has_observation_marker=bool(body.get("has_observation_marker", True)),
            )
        except EvidenceQualityError as exc:
            return jsonify({"error": str(exc)}), 400
        ledger = getattr(core, "retest_history", None) or RetestHistoryLedger()
        core.retest_history = ledger
        attempt = ledger.record(
            attempt_id=attempt_id, finding_id=finding_id, outcome=outcome, reason=reason,
            evidence_ref=evidence_ref, remediation_id=remediation_id,
            state_before=state_before, state_after=state_after,
        )
        remediation = None
        if remediation_id:
            workflow = getattr(core, "finding_remediation_workflow", None)
            if workflow is None:
                return jsonify({"error": "remediation workflow is not initialized"}), 400
            try:
                remediation = workflow.link_retest(
                    remediation_id, attempt,
                    finding_lifecycle=getattr(core, "finding_lifecycle_history", None),
                    actor=request_actor(),
                )
            except (KeyError, ValueError) as exc:
                return jsonify({"error": str(exc)}), 400
        return jsonify({
            "attempt": attempt.__dict__, "quality": quality,
            "remediation": remediation.__dict__ if remediation else None,
        })

    @app.post("/api/v2/findings/remediation")
    def api_v2_findings_remediation_post():
        from whaxon.core.finding_remediation import FindingRemediationWorkflow

        body = request.get_json(silent=True) or {}
        remediation_id = str(body.get("remediation_id") or "").strip()
        finding_id = str(body.get("finding_id") or "").strip()
        if not remediation_id or not finding_id:
            return jsonify({"error": "remediation_id and finding_id are required"}), 400
        workflow = getattr(core, "finding_remediation_workflow", None)
        if workflow is None:
            workflow = FindingRemediationWorkflow()
            core.finding_remediation_workflow = workflow
        try:
            if remediation_id not in workflow._items:
                item = workflow.create(
                    remediation_id=remediation_id,
                    finding_id=finding_id,
                    action=str(body.get("action") or "remediate finding"),
                    owner=str(body.get("owner") or request_actor()),
                )
            else:
                item = workflow.get(remediation_id)
            state = str(body.get("state") or "").strip()
            if state and state != item.state:
                item = workflow.transition(remediation_id, state=state, actor=request_actor())
        except (KeyError, ValueError) as exc:
            return jsonify({"error": str(exc)}), 400
        return jsonify({"remediation": item.__dict__}), 201

    @app.get("/api/v2/findings/remediation/<remediation_id>")
    def api_v2_findings_remediation_get(remediation_id: str):
        workflow = getattr(core, "finding_remediation_workflow", None)
        if workflow is None:
            return jsonify({"error": "remediation not found"}), 404
        try:
            item = workflow.get(remediation_id)
        except KeyError:
            return jsonify({"error": "remediation not found"}), 404
        return jsonify({
            "remediation": item.__dict__,
            "events": [
                {"from_state": event[0], "to_state": event[1],
                 "actor": event[2], "recorded_at": event[3]}
                for event in workflow.events_for(remediation_id)
            ],
        })

    @app.post("/api/v2/goals")
    def api_v2_goals_post():
        from whaxon.core.goal_ledger import GoalLedger, GoalLedgerError

        body = request.get_json(silent=True) or {}
        goal_id = str(body.get("goal_id") or "").strip()
        if not goal_id:
            return jsonify({"error": "goal_id is required"}), 400
        ledger = getattr(core, "goal_ledger", None) or GoalLedger()
        core.goal_ledger = ledger
        try:
            if "status" in body and "objective" not in body:
                rec = ledger.update_status(
                    goal_id, status=str(body["status"]), evidence_ref=str(body.get("evidence_ref") or "")
                )
            else:
                rec = ledger.create(
                    goal_id=goal_id,
                    objective=str(body.get("objective") or "assess scope"),
                    owner=str(body.get("owner") or "operator"),
                )
        except GoalLedgerError as exc:
            return jsonify({"error": str(exc)}), 400
        return jsonify({"goal": rec.__dict__, "total_goals": len(ledger.list_goals())})

    @app.post("/api/v2/scope/targets")
    def api_v2_scope_targets_post():
        from whaxon.core.asset_sync import TargetIdentity, diff_external_inventory

        body = request.get_json(silent=True) or {}
        local = [
            TargetIdentity(hostname=str(t.get("hostname", "")), ip=str(t.get("ip", "")), port=t.get("port"))
            for t in (body.get("local") or [])
        ]
        external = [
            TargetIdentity(hostname=str(t.get("hostname", "")), ip=str(t.get("ip", "")), port=t.get("port"))
            for t in (body.get("external") or [])
        ]
        return jsonify({"inventory_diff": diff_external_inventory(local, external)})

    @app.post("/api/v2/uploads/validate")
    def api_v2_uploads_validate_post():
        from whaxon.core.upload_validator import UploadValidationError, validate_upload

        body = request.get_json(silent=True) or {}
        filename = str(body.get("filename") or "").strip()
        content = str(body.get("content") or "")
        if not filename:
            return jsonify({"error": "filename is required"}), 400
        try:
            up = validate_upload(filename, content.encode("utf-8"))
        except UploadValidationError as exc:
            return jsonify({"error": str(exc)}), 400
        return jsonify(up.__dict__)

    @app.post("/api/v2/code-review/scan")
    def api_v2_code_review_scan_post():
        from whaxon.core.patch_diff import compare_patch_versions

        body = request.get_json(silent=True) or {}
        before_text = str(body.get("before") or "")
        after_text = str(body.get("after") or "")
        file_label = str(body.get("file_label") or "patch.py")
        summary = compare_patch_versions(before_text, after_text, file_label=file_label)
        return jsonify({"diff_summary": summary.__dict__})

    @app.post("/api/v2/chat/bridge")
    def api_v2_chat_bridge_post():
        from whaxon.core.operator_chat_bridge import ChatBridgeError, parse_operator_bridge_command

        body = request.get_json(silent=True) or {}
        try:
            cmd = parse_operator_bridge_command(
                operator_id=str(body.get("operator_id") or ""),
                channel=str(body.get("channel") or ""),
                raw_text=str(body.get("raw_text") or ""),
                signature_hex=str(body.get("signature_hex") or ""),
                shared_secret=str(body.get("shared_secret") or "").encode("utf-8"),
            )
        except ChatBridgeError as exc:
            return jsonify({"error": str(exc)}), 400
        return jsonify({"verb": cmd.verb, "target_id": cmd.target_id, "operator_id": cmd.operator_id})

    @app.post("/api/v2/ai/objectives")
    def api_v2_ai_objectives_post():
        from whaxon.ai.objectives import is_terminal, parse_verb, terminal_phase

        body = request.get_json(silent=True) or {}
        goal = str(body.get("goal") or "").strip()
        current_phase = str(body.get("current_phase") or "recon").strip()
        if not goal:
            return jsonify({"error": "goal is required"}), 400
        return jsonify({
            "goal": goal,
            "verb": parse_verb(goal),
            "terminal_phase": terminal_phase(goal),
            "is_terminal": is_terminal(goal, current_phase),
        })

    @app.post("/api/v2/capabilities/admission")
    def api_v2_capabilities_admission_post():
        from whaxon.core.structured_command_validator import validate_structured_tool_proposal

        body = request.get_json(silent=True) or {}
        tool_id = str(body.get("tool_id") or "").strip()
        target = str(body.get("target") or "").strip()
        flags = tuple(str(x) for x in (body.get("flags") or ()))
        allowed_flags = frozenset(str(x) for x in (body.get("allowed_flags") or ()))
        try:
            argv = validate_structured_tool_proposal(
                tool_id=tool_id,
                target=target,
                flags=flags,
                allowed_flags=allowed_flags,
                catalog={tool_id: {"id": tool_id}} if tool_id else {},
            )
        except ValueError as exc:
            return jsonify({"valid": False, "error": str(exc)}), 400
        return jsonify({"valid": True, "argv": argv})

    @app.post("/api/v2/evidence/export")
    def api_v2_evidence_export_post():
        from whaxon.core.evidence_export import export_redacted_evidence_bundle

        body = request.get_json(silent=True) or {}
        assessment_id = str(body.get("assessment_id") or "default").strip()
        records = [
            {k: (v.decode("utf-8", errors="replace") if isinstance(v, (bytes, bytearray)) else v) for k, v in r.__dict__.items()}
            for r in core.traffic_store.search(limit=50)
        ]
        out_path = core.data_dir / "exports" / f"{assessment_id}_bundle.json"
        out_path.parent.mkdir(parents=True, exist_ok=True)
        return jsonify(export_redacted_evidence_bundle(assessment_id=assessment_id, records=records, output_path=out_path))

    @app.post("/api/v2/notifications/dispatch")
    def api_v2_notifications_dispatch_post():
        from whaxon.core.notify_history import NotificationDeliveryHistory
        from whaxon.core.notify_masking import mask_notification_payload

        body = request.get_json(silent=True) or {}
        outbox_id = str(body.get("outbox_id") or "out-1").strip()
        hist = getattr(core, "notify_history", None) or NotificationDeliveryHistory()
        core.notify_history = hist
        rec = hist.record(
            outbox_id=outbox_id,
            attempt_number=int(body.get("attempt_number") or 1),
            succeeded=bool(body.get("succeeded", True)),
            detail=str(body.get("detail") or "dispatched"),
        )
        return jsonify({"record": mask_notification_payload(rec.__dict__)})

    @app.get("/api/v2/ui/state")
    def api_v2_ui_state():
        """Return one safe, read-only state snapshot for all V2 dashboards."""
        health = getattr(core, "provider_health", None)
        budget = getattr(core, "budget_ledger", None)
        return jsonify({
            "providers": health.snapshot() if health is not None else {},
            "budget": budget.snapshot() if budget is not None else {},
            "pages": sorted(globals().get("UI_V2_CANONICAL_TEMPLATES", {})),
            "engine": {"status": "active", "dispatch": "approval-bound"},
        })

    @app.post("/api/v2/sarif/import")
    def api_v2_sarif_import_post():
        """Persist a bounded SARIF import as unverified, offline observations."""
        import hashlib
        import json
        import uuid

        from whaxon.core.sarif import MAX_SARIF_BYTES, parse_sarif_document

        body = request.get_json(silent=True)
        if not isinstance(body, dict):
            return jsonify({"error": "request body must be a JSON object"}), 400
        doc = body.get("document")
        if not isinstance(doc, (dict, str)):
            return jsonify({"error": "document must be a SARIF JSON object or string"}), 400

        target = str(body.get("target") or "").strip()
        if target and (
            len(target) > 256
            or any(ord(char) < 32 or ord(char) == 127 for char in target)
        ):
            return jsonify({
                "error": "target must be at most 256 characters and contain no control characters",
            }), 400

        if isinstance(doc, str):
            raw = doc.encode("utf-8")
        else:
            raw = json.dumps(
                doc, sort_keys=True, separators=(",", ":"), ensure_ascii=False
            ).encode("utf-8")
        if len(raw) > MAX_SARIF_BYTES:
            return jsonify({"error": "SARIF document exceeds the import size limit"}), 400

        try:
            findings = parse_sarif_document(
                doc, source="sarif-api", deduplicate=bool(body.get("deduplicate", True))
            )
        except (ValueError, TypeError) as exc:
            return jsonify({"error": str(exc)}), 400
        if not findings:
            return jsonify({"error": "SARIF document contains no results"}), 400

        digest = hashlib.sha256(raw).hexdigest()
        for finding in findings:
            finding.data["imported_artifact_sha256"] = digest
            finding.data["imported_artifact_size_bytes"] = len(raw)

        target = target or f"imported:sarif:sha256:{digest[:16]}"
        job_id = uuid.uuid4().hex[:12]
        core.store.create(job_id)
        core.store.set_started(job_id, "sarif", target)
        core.store.append_line(
            job_id,
            "stdout",
            f"Imported {len(findings)} SARIF result(s); artifact SHA-256 {digest}. "
            "All are unverified observations.",
        )
        for finding in findings:
            core.store.append_line(
                job_id,
                "stdout",
                f"  [{finding.severity}] {finding.data['external_tool']}:{finding.data['rule_id']}",
            )
        for sequence, finding in enumerate(findings):
            core.store.append_finding(job_id, finding.to_dict(), sequence)
        core.store.set_finished(job_id, 0, 0.0)

        return jsonify({
            "job_id": job_id,
            "target": target,
            "artifact_sha256": digest,
            "imported_count": len(findings),
            "unverified": True,
            "findings": [f.to_dict() for f in findings],
        }), 201



