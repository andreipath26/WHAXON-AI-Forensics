"""Prevent the retired legacy UI from returning to the shipped surface."""
from __future__ import annotations

from pathlib import Path

from whaxon.core import Core
from whaxon.interfaces.gui import embed
from whaxon.interfaces.web.server import AsyncRunner, JobRegistry, create_app


ROOT = Path(__file__).resolve().parents[1]
LEGACY_PATHS = (
    "src/whaxon/interfaces/web/templates/base.html",
    "src/whaxon/interfaces/web/templates/index.html",
    "src/whaxon/interfaces/web/templates/report.html",
    "src/whaxon/interfaces/web/static/app.js",
    "src/whaxon/interfaces/web/static/style.css",
    "src/whaxon/interfaces/gui/main_window.py",
)


def test_legacy_ui_files_are_not_shipped():
    for relative in LEGACY_PATHS:
        assert not (ROOT / relative).exists(), relative


def test_only_v2_is_the_desktop_destination():
    assert embed.URL.endswith("/ui-v2")
    assert "/ui" not in embed.URL.removesuffix("/ui-v2")


def test_legacy_ui_route_is_not_registered(tmp_path, monkeypatch):
    monkeypatch.setenv("WHAXON_DATA", str(tmp_path))
    core = Core(tmp_path)
    app = create_app(core, JobRegistry(core), AsyncRunner(core))
    routes = {(rule.rule, method) for rule in app.url_map.iter_rules() for method in rule.methods}
    assert not any(path == "/ui" for path, _method in routes)
    assert any(path == "/ui-v2" and method == "GET" for path, method in routes)
