"""Observed state-machine / workflow inference from HAR captures (§26.2.3).

Builds an observed request transition graph from captured HTTP traffic and
flags structural workflow anomalies: ``precondition_missing``,
``entry_point_unexpected``, ``role_mismatch``, and ``terminal_reentry``.
"""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from whaxon.core.findings import Finding

_ID_SEGMENT_RE = re.compile(
    r"^(?:\d+|[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}|[0-9a-f]{16,})$",
    re.IGNORECASE,
)
_STATE_CHANGING = frozenset({"POST", "PUT", "PATCH", "DELETE"})
_AUTH_KEYWORDS = ("login", "signin", "auth", "token", "oauth", "session")
_TERMINAL_KEYWORDS = ("logout", "signout", "cancel", "delete", "revoke", "close")


def _node_key(entry: dict[str, Any]) -> str:
    method = str(entry.get("method") or "GET").upper()
    path = str(entry.get("path") or "")
    if not path and entry.get("url"):
        path = urlsplit(str(entry["url"])).path or "/"
    parts = [seg for seg in path.split("?", 1)[0].split("/") if seg]
    norm = "/" + "/".join("{id}" if _ID_SEGMENT_RE.match(s) else s for s in parts)
    return f"{method} {norm}"


def build_workflow_graph(
    entries: list[dict[str, Any]], *, session_id: str = "session",
) -> dict[str, Any]:
    """Build a deterministic observed state-transition graph and flag anomalies."""
    nodes: dict[str, dict[str, Any]] = {}
    edges: dict[tuple[str, str], int] = {}
    anomalies: list[dict[str, Any]] = []

    saw_auth = False
    terminated = False
    prev_key: str | None = None

    for idx, entry in enumerate(entries):
        key = _node_key(entry)
        status = entry.get("status")
        method = str(entry.get("method") or "GET").upper()
        lower_key = key.lower()

        if key not in nodes:
            nodes[key] = {
                "node": key,
                "count": 0,
                "statuses": [],
                "first_index": idx,
            }
        nodes[key]["count"] += 1
        if status is not None and status not in nodes[key]["statuses"]:
            nodes[key]["statuses"].append(status)

        if prev_key is not None:
            edges[(prev_key, key)] = edges.get((prev_key, key), 0) + 1

        is_auth_step = any(tok in lower_key for tok in _AUTH_KEYWORDS)
        is_terminal_step = any(tok in lower_key for tok in _TERMINAL_KEYWORDS)

        if idx == 0 and method in _STATE_CHANGING and not is_auth_step and status in {200, 201, 202, 204}:
            anomalies.append({
                "type": "entry_point_unexpected",
                "severity": "medium",
                "node": key,
                "index": idx,
                "detail": f"State-changing endpoint {key} succeeded (HTTP {status}) as the very first step without prior setup.",
            })

        if terminated and not is_auth_step and status in {200, 201, 202, 204}:
            anomalies.append({
                "type": "terminal_reentry",
                "severity": "high",
                "node": key,
                "index": idx,
                "detail": f"Endpoint {key} succeeded (HTTP {status}) after a terminal/logout transition.",
            })

        if not saw_auth and not is_auth_step and method in _STATE_CHANGING and status in {200, 201, 202, 204}:
            # Flag precondition_missing when a state-changing action succeeds before any GET/auth step.
            if prev_key is None:
                anomalies.append({
                    "type": "precondition_missing",
                    "severity": "medium",
                    "node": key,
                    "index": idx,
                    "detail": f"State-changing {key} succeeded (HTTP {status}) without prior authentication or resource discovery.",
                })

        if is_auth_step and status in {200, 201, 204, 302}:
            saw_auth = True
            terminated = False
        if is_terminal_step and status in {200, 204, 302}:
            terminated = True

        prev_key = key

    return {
        "session_id": session_id,
        "node_count": len(nodes),
        "edge_count": len(edges),
        "nodes": list(nodes.values()),
        "edges": [
            {"from": src, "to": dst, "count": count}
            for (src, dst), count in sorted(edges.items())
        ],
        "anomalies": anomalies,
    }


def diff_workflow_graphs(
    graph_a: dict[str, Any], graph_b: dict[str, Any],
) -> dict[str, Any]:
    """Compare two session workflow graphs and surface role/transition mismatches."""
    nodes_a = {item["node"]: item for item in graph_a.get("nodes") or []}
    nodes_b = {item["node"]: item for item in graph_b.get("nodes") or []}
    edges_a = {(e["from"], e["to"]) for e in graph_a.get("edges") or []}
    edges_b = {(e["from"], e["to"]) for e in graph_b.get("edges") or []}

    mismatches: list[dict[str, Any]] = []
    for node_key, b_node in nodes_b.items():
        a_node = nodes_a.get(node_key)
        b_ok = any(s in {200, 201, 202, 204} for s in b_node.get("statuses") or [])
        if a_node is None and b_ok:
            mismatches.append({
                "type": "role_mismatch",
                "severity": "high",
                "node": node_key,
                "detail": (
                    f"Session {graph_b.get('session_id')} succeeded on {node_key} "
                    f"which was absent from baseline session {graph_a.get('session_id')}."
                ),
            })
        elif a_node is not None:
            a_denied = all(s in {401, 403, 404} for s in a_node.get("statuses") or [])
            if a_denied and b_ok:
                mismatches.append({
                    "type": "role_mismatch",
                    "severity": "high",
                    "node": node_key,
                    "detail": (
                        f"Session {graph_b.get('session_id')} succeeded on {node_key} "
                        f"where baseline {graph_a.get('session_id')} was denied."
                    ),
                })

    return {
        "a_session_id": graph_a.get("session_id"),
        "b_session_id": graph_b.get("session_id"),
        "only_in_a_edges": [{"from": s, "to": d} for s, d in sorted(edges_a - edges_b)],
        "only_in_b_edges": [{"from": s, "to": d} for s, d in sorted(edges_b - edges_a)],
        "mismatches": mismatches,
    }


def load_har_entries(path: str | Path, *, session_id: str = "session") -> list[dict[str, Any]]:
    """Load HTTP entries from a HAR file via HarAdapter."""
    from whaxon.adapters.har import HarAdapter

    raw = json.loads(Path(path).read_text(encoding="utf-8"))
    entries = (raw.get("log") or {}).get("entries") or []
    adapter = HarAdapter()
    out: list[dict[str, Any]] = []
    for entry in entries:
        finding = adapter._parse_entry(entry, {"session_id": session_id})
        if finding is not None and isinstance(finding.data, dict):
            out.append(dict(finding.data))
    return out


def findings_from_workflow(
    graph: dict[str, Any], *, source: str = "bounty-workflow",
) -> list[Finding]:
    """Convert workflow anomalies into structured Finding objects."""
    return [
        Finding(
            kind=str(item["type"]),
            severity=str(item.get("severity") or "medium"),
            source=source,
            data=dict(item),
            raw_line=f"{item['type']}: {item['node']} — {item['detail']}",
            impact=str(item["detail"]),
        )
        for item in graph.get("anomalies") or []
    ]
