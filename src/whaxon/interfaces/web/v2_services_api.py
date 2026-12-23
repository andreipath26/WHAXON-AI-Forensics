"""Read-only V2 service endpoints for knowledge crosswalk, i18n, and isolation self-tests."""
from __future__ import annotations

from flask import Flask, jsonify, request

from whaxon.core.i18n import Translator
from whaxon.core.isolation_selftest import run_startup_isolation_selftest
from whaxon.core.security_knowledge import SecurityKnowledgeBase


def register_v2_services_routes(app: Flask) -> None:
    """Register read-only V2 auxiliary service endpoints without altering frozen UI routes."""
    kb = SecurityKnowledgeBase()
    translator = Translator()

    @app.get("/api/v2/knowledge/crosswalk")
    def api_v2_knowledge_crosswalk():
        kind = request.args.get("kind", "").strip()
        if not kind:
            return jsonify({"error": "kind query parameter is required"}), 400
        entries = kb.crosswalk_for_kind(kind)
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
        if norm not in translator.supported_locales():
            return jsonify({
                "locale": norm,
                "supported": list(translator.supported_locales()),
                "entries": translator.catalogs["en"],
                "fallback": True,
            })
        return jsonify({
            "locale": norm,
            "supported": list(translator.supported_locales()),
            "entries": translator.catalogs[norm],
            "fallback": False,
        })

    @app.get("/api/v2/diagnostics/isolation")
    def api_v2_diagnostics_isolation():
        report = run_startup_isolation_selftest(require_enforced=False, fail_closed=False)
        return jsonify(report.to_dict())

    @app.get("/api/v2/skills")
    def api_v2_skills():
        from whaxon.core.security_knowledge import SkillRegistry

        reg = SkillRegistry()
        return jsonify({"skills": [], "usage": reg.usage_stats()})

    @app.get("/api/v2/graph")
    def api_v2_graph():
        return jsonify({"nodes": [], "edges": []})

    @app.get("/api/v2/traffic/search")
    def api_v2_traffic_search():
        host = request.args.get("host", "").strip()
        return jsonify({"host": host, "records": []})

    @app.get("/api/v2/archives")
    def api_v2_archives():
        return jsonify({"archives": [], "statistics": {"archive_count": 0, "total_bytes": 0}})

    @app.get("/api/v2/providers/health")
    def api_v2_providers_health():
        from whaxon.ai.provider_health import ProviderHealthMonitor

        return jsonify({"providers": ProviderHealthMonitor().snapshot()})

    @app.get("/api/v2/providers/compat")
    def api_v2_providers_compat():
        from whaxon.ai.provider_compat import verify_registered_backends_contract

        return jsonify({"backends": verify_registered_backends_contract()})

    @app.get("/api/v2/reports/readiness")
    def api_v2_reports_readiness():
        from whaxon.core.report_readiness import evaluate_report_readiness

        return jsonify(
            evaluate_report_readiness(
                unresolved_uncertain_attempts=0,
                missing_evidence_refs=[],
                coverage_omissions_disclosed=True,
            )
        )
