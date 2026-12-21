"""Guard the canonical mapping of distinct supplied UI variants."""
from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CROSSWALK = ROOT / "docs" / "V2_UI_VARIANT_CROSSWALK.json"


def test_ui_variant_crosswalk_preserves_distinct_sources_and_canonical_routes():
    data = json.loads(CROSSWALK.read_text(encoding="utf-8"))
    assert data["schema_version"] == "whaxon.ui-v2.variant-crosswalk.v1"
    assert data["status"] == "reviewed_preserved"
    assert set(data["canonical_routes"]) == {
        "scope_targets", "run_tool_orchestration", "remediation_retest_studio",
    }
    for screen in data["variants"]:
        canonical = ROOT / screen["canonical_template"]
        assert canonical.is_file(), screen["canonical_template"]
        assert screen["canonical_template"].startswith(
            "src/whaxon/interfaces/web/templates/ui_v2_"
        )
        sources = screen["variants"]
        assert len(sources) == 2
        paths = [ROOT / item["path"] for item in sources]
        assert all(path.is_file() for path in paths)
        assert all(item["role"] == "reference_variant" for item in sources)
        assert all(item["differences"] for item in sources)
        assert paths[0].read_text(encoding="utf-8") != paths[1].read_text(encoding="utf-8")
