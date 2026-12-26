"""Tests for tool-result envelopes and context-aware tool selection (A046, A047, A048)."""
from __future__ import annotations

from whaxon.ai.tool_envelope import externalize_tool_output, select_tools_for_phase


def test_externalize_tool_output_inline_and_external(tmp_path) -> None:
    small = externalize_tool_output("nmap", "80/tcp open", artifact_dir=tmp_path, finding_count=1)
    assert small.truncated is False
    assert small.artifact_ref is None

    big = externalize_tool_output(
        "nikto", "A" * 2000, artifact_dir=tmp_path, finding_count=3, inline_limit=100
    )
    assert big.truncated is True
    assert big.artifact_ref is not None
    assert big.artifact_sha256 is not None
    assert len(big.inline_excerpt) == 100


def test_select_tools_for_phase_prioritizes_matching_categories() -> None:
    catalog = [
        {"id": "sqlmap", "category": "scanner"},
        {"id": "subfinder", "category": "recon"},
        {"id": "dnsx", "category": "dns"},
    ]
    selected = select_tools_for_phase(catalog, phase="recon", max_tools=2)
    assert [t["id"] for t in selected] == ["dnsx", "subfinder"]
