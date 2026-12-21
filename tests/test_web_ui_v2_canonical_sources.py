"""Guard the authoritative UI V2 route/template crosswalk."""
from __future__ import annotations

from pathlib import Path

from whaxon.interfaces.web.server import UI_V2_CANONICAL_TEMPLATES


EXPECTED_ROUTES = {
    "/ui-v2",
    "/ui-v2/dashboard",
    "/ui-v2/run",
    "/ui-v2/findings",
    "/ui-v2/scope",
    "/ui-v2/report",
    "/ui-v2/reports",
    "/ui-v2/history",
    "/ui-v2/diagnostics",
    "/ui-v2/evidence",
    "/ui-v2/ai",
    "/ui-v2/retest",
    "/ui-v2/chains",
    "/ui-v2/adapters",
    "/ui-v2/settings",
    "/ui-v2/audit",
    "/ui-v2/monitoring",
    "/ui-v2/bas",
    "/ui-v2/bug-bounty",
    "/ui-v2/compliance",
    "/ui-v2/ptaas",
    "/ui-v2/threat-intel",
    "/ui-v2/approvals",
}


def test_canonical_ui_v2_crosswalk_is_complete_and_local() -> None:
    assert set(UI_V2_CANONICAL_TEMPLATES) == EXPECTED_ROUTES
    template_root = (
        Path(__file__).resolve().parents[1]
        / "src"
        / "whaxon"
        / "interfaces"
        / "web"
        / "templates"
    )
    for route, template in UI_V2_CANONICAL_TEMPLATES.items():
        assert template.startswith("ui_v2_") and template.endswith(".html"), route
        assert (template_root / template).is_file(), (route, template)


def test_only_dashboard_aliases_share_a_canonical_template() -> None:
    aliases = {
        route
        for route, template in UI_V2_CANONICAL_TEMPLATES.items()
        if template == "ui_v2_dashboard.html"
    }
    assert aliases == {"/ui-v2", "/ui-v2/dashboard"}
    templates = list(UI_V2_CANONICAL_TEMPLATES.values())
    assert len(templates) - templates.count("ui_v2_dashboard.html") == len(set(templates)) - 1
