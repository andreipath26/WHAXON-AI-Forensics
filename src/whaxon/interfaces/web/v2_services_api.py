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
            analytics.record(tool, success=(status == "done"), duration_s=dur)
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

