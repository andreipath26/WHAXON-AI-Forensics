from __future__ import annotations

from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
TEMPLATES = ROOT / "src" / "whaxon" / "interfaces" / "web" / "templates"


def test_shared_ui_state_manager_is_loaded_by_every_v2_page() -> None:
    manager = ROOT / "src" / "whaxon" / "interfaces" / "web" / "static" / "ui-state-v2.js"
    assert manager.exists()
    pages = sorted(TEMPLATES.glob("ui_v2_*.html"))
    assert len(pages) >= 20
    assert all('/static/ui-state-v2.js' in page.read_text(encoding="utf-8") for page in pages)


def test_ui_state_manager_exposes_safe_state_contract() -> None:
    source = (ROOT / "src" / "whaxon" / "interfaces" / "web" / "static" / "ui-state-v2.js").read_text(encoding="utf-8")
    for symbol in ("window.WHAXON_UI", "refresh", "subscribe", "data-whaxon-bind"):
        assert symbol in source
