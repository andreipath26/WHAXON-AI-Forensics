"""Read-only V2 service endpoints for knowledge crosswalk, i18n, and isolation self-tests."""
from __future__ import annotations

from flask import Flask, jsonify, request

from whaxon.core.isolation_selftest import run_startup_isolation_selftest


def register_v2_services_routes(app: Flask, core) -> None:
    """Register read-only V2 auxiliary service endpoints backed by live Core state."""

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
