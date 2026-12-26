"""Persisted exploration & asset graph store with UI projection (A002, A009, A011, A170, A171)."""
from __future__ import annotations

import json
import sqlite3
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

NODE_TYPES = frozenset({"asset", "service", "endpoint", "finding", "goal"})
EDGE_TYPES = frozenset({"exposes", "leads_to", "evidenced_by", "targets"})


class AssetGraphError(ValueError):
    """Raised when a graph node or edge violates schema constraints."""


@dataclass(frozen=True)
class GraphNode:
    node_id: str
    node_type: str
    label: str
    metadata: dict[str, Any]


@dataclass(frozen=True)
class GraphEdge:
    src_id: str
    dst_id: str
    edge_type: str
    metadata: dict[str, Any]


class AssetGraphStore:
    """SQLite-backed exploration and asset graph with UI projection."""

    def __init__(self, db_path: str | Path) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS graph_nodes (
                    node_id TEXT PRIMARY KEY,
                    node_type TEXT NOT NULL,
                    label TEXT NOT NULL,
                    metadata_json TEXT NOT NULL,
                    updated_at REAL NOT NULL
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS graph_edges (
                    src_id TEXT NOT NULL,
                    dst_id TEXT NOT NULL,
                    edge_type TEXT NOT NULL,
                    metadata_json TEXT NOT NULL,
                    updated_at REAL NOT NULL,
                    PRIMARY KEY (src_id, dst_id, edge_type)
                )
                """
            )

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        return conn

    def add_node(
        self,
        node_id: str,
        *,
        node_type: str,
        label: str,
        metadata: dict[str, Any] | None = None,
    ) -> GraphNode:
        if node_type not in NODE_TYPES:
            raise AssetGraphError(f"unsupported node_type: {node_type!r}")
        if not node_id.strip() or not label.strip():
            raise AssetGraphError("node_id and label are required")
        meta = dict(metadata or {})
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO graph_nodes (node_id, node_type, label, metadata_json, updated_at)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(node_id) DO UPDATE SET
                    node_type = excluded.node_type,
                    label = excluded.label,
                    metadata_json = excluded.metadata_json,
                    updated_at = excluded.updated_at
                """,
                (node_id, node_type, label, json.dumps(meta, sort_keys=True), time.time()),
            )
        return GraphNode(node_id=node_id, node_type=node_type, label=label, metadata=meta)

    def add_edge(
        self,
        src_id: str,
        dst_id: str,
        *,
        edge_type: str,
        metadata: dict[str, Any] | None = None,
    ) -> GraphEdge:
        if edge_type not in EDGE_TYPES:
            raise AssetGraphError(f"unsupported edge_type: {edge_type!r}")
        meta = dict(metadata or {})
        with self._connect() as conn:
            present = {
                r["node_id"]
                for r in conn.execute(
                    "SELECT node_id FROM graph_nodes WHERE node_id IN (?, ?)",
                    (src_id, dst_id),
                ).fetchall()
            }
            if src_id not in present or dst_id not in present:
                raise AssetGraphError("both src_id and dst_id must exist before adding edge")
            conn.execute(
                """
                INSERT INTO graph_edges (src_id, dst_id, edge_type, metadata_json, updated_at)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(src_id, dst_id, edge_type) DO UPDATE SET
                    metadata_json = excluded.metadata_json,
                    updated_at = excluded.updated_at
                """,
                (src_id, dst_id, edge_type, json.dumps(meta, sort_keys=True), time.time()),
            )
        return GraphEdge(src_id=src_id, dst_id=dst_id, edge_type=edge_type, metadata=meta)

    def asset_context(self, node_id: str) -> dict[str, Any]:
        with self._connect() as conn:
            node = conn.execute(
                "SELECT * FROM graph_nodes WHERE node_id = ?", (node_id,)
            ).fetchone()
            if node is None:
                raise AssetGraphError(f"unknown node: {node_id}")
            outbound = conn.execute(
                "SELECT dst_id, edge_type, metadata_json FROM graph_edges WHERE src_id = ?",
                (node_id,),
            ).fetchall()
            inbound = conn.execute(
                "SELECT src_id, edge_type, metadata_json FROM graph_edges WHERE dst_id = ?",
                (node_id,),
            ).fetchall()
        return {
            "node_id": node["node_id"],
            "node_type": node["node_type"],
            "label": node["label"],
            "metadata": json.loads(node["metadata_json"]),
            "outbound": [
                {"dst_id": r["dst_id"], "edge_type": r["edge_type"]} for r in outbound
            ],
            "inbound": [
                {"src_id": r["src_id"], "edge_type": r["edge_type"]} for r in inbound
            ],
        }

    def to_ui_projection(self) -> dict[str, Any]:
        """Return deterministic nodes/edges JSON for interactive UI graphs (A011, A170, A171)."""
        with self._connect() as conn:
            nodes = conn.execute(
                "SELECT node_id, node_type, label, metadata_json FROM graph_nodes ORDER BY node_id ASC"
            ).fetchall()
            edges = conn.execute(
                "SELECT src_id, dst_id, edge_type, metadata_json FROM graph_edges ORDER BY src_id, dst_id, edge_type"
            ).fetchall()
        return {
            "nodes": [
                {
                    "id": r["node_id"],
                    "type": r["node_type"],
                    "label": r["label"],
                    "metadata": json.loads(r["metadata_json"]),
                }
                for r in nodes
            ],
            "edges": [
                {
                    "source": r["src_id"],
                    "target": r["dst_id"],
                    "type": r["edge_type"],
                    "metadata": json.loads(r["metadata_json"]),
                }
                for r in edges
            ],
        }
