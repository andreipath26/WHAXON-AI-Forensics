"""Tests for persisted exploration & asset graph store (A002, A009, A011, A170, A171)."""
from __future__ import annotations

import pytest

from whaxon.core.asset_graph import AssetGraphError, AssetGraphStore


def test_asset_graph_persistence_context_and_ui_projection(tmp_path) -> None:
    graph = AssetGraphStore(tmp_path / "graph.db")
    graph.add_node("asset:10.0.0.5", node_type="asset", label="10.0.0.5")
    graph.add_node("svc:80", node_type="service", label="http:80")
    graph.add_edge("asset:10.0.0.5", "svc:80", edge_type="exposes")

    ctx = graph.asset_context("asset:10.0.0.5")
    assert ctx["outbound"] == [{"dst_id": "svc:80", "edge_type": "exposes"}]

    proj = graph.to_ui_projection()
    assert len(proj["nodes"]) == 2
    assert len(proj["edges"]) == 1

    with pytest.raises(AssetGraphError, match="must exist"):
        graph.add_edge("asset:10.0.0.5", "missing", edge_type="exposes")
