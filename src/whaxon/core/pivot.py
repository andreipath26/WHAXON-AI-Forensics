"""Pivot graph with fail-closed validation for exploit/session/forward chains."""
from __future__ import annotations

import time

KINDS = ("exploit", "session", "forward")
RELATIONS = ("from_exploit", "tunnels_via", "reached_through")
_MAX_ID = 256
_MAX_EVIDENCE = 8192


def ensure_table(conn):
    conn.execute("CREATE TABLE IF NOT EXISTS pivot_edges (id INTEGER PRIMARY KEY AUTOINCREMENT, parent_kind TEXT NOT NULL, parent_id TEXT NOT NULL, child_kind TEXT NOT NULL, child_id TEXT NOT NULL, relation TEXT NOT NULL, evidence TEXT, created_at REAL NOT NULL)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_pivot_parent ON pivot_edges(parent_kind, parent_id)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_pivot_child ON pivot_edges(child_kind, child_id)")
    conn.commit()


def _validated_kind(value, name):
    if not isinstance(value, str) or value not in KINDS:
        raise ValueError(f"{name} must be one of {KINDS}")
    return value


def _validated_relation(value):
    if not isinstance(value, str) or value not in RELATIONS:
        raise ValueError(f"relation must be one of {RELATIONS}")
    return value


def _validated_text(value, name, maximum):
    if not isinstance(value, str) or not value or len(value) > maximum:
        raise ValueError(f"{name} must be a non-empty bounded string")
    if any(ord(char) < 32 or ord(char) == 127 for char in value):
        raise ValueError(f"{name} contains control characters")
    return value


def add_edge(conn, parent_kind, parent_id, child_kind, child_id, relation, evidence=""):
    """Add a validated, deduplicated edge or raise without mutating state."""
    parent_kind = _validated_kind(parent_kind, "parent_kind")
    child_kind = _validated_kind(child_kind, "child_kind")
    parent_id = _validated_text(parent_id, "parent_id", _MAX_ID)
    child_id = _validated_text(child_id, "child_id", _MAX_ID)
    relation = _validated_relation(relation)
    evidence = _validated_text(evidence, "evidence", _MAX_EVIDENCE) if evidence else ""
    ensure_table(conn)
    row = conn.execute(
        "SELECT 1 FROM pivot_edges WHERE parent_kind=? AND parent_id=? AND child_kind=? AND child_id=? AND relation=? LIMIT 1",
        (parent_kind, parent_id, child_kind, child_id, relation),
    ).fetchone()
    if row is not None:
        return False
    conn.execute(
        "INSERT INTO pivot_edges (parent_kind, parent_id, child_kind, child_id, relation, evidence, created_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
        (parent_kind, parent_id, child_kind, child_id, relation, evidence, time.time()),
    )
    conn.commit()
    return True


def list_edges(conn):
    ensure_table(conn)
    rows = conn.execute("SELECT parent_kind, parent_id, child_kind, child_id, relation, evidence, created_at FROM pivot_edges ORDER BY created_at ASC").fetchall()
    return [{"parent": {"kind": r[0], "id": r[1]}, "child": {"kind": r[2], "id": r[3]}, "relation": r[4], "evidence": r[5] or "", "created_at": r[6]} for r in rows]


def _adjacency(edges):
    adj = {}
    for e in edges:
        key = (e["parent"]["kind"], e["parent"]["id"])
        adj.setdefault(key, []).append(e)
    return adj


def graph(conn):
    edges = list_edges(conn)
    return {"edges": edges, "count": len(edges)}


def chain_for_session(conn, session_id):
    session_id = _validated_text(session_id, "session_id", _MAX_ID)
    edges = list_edges(conn)
    adj = _adjacency(edges)
    root_exploits = [e for e in edges if e["child"] == {"kind": "session", "id": session_id} and e["relation"] == "from_exploit"]
    descendants = []
    stack = [("session", session_id)]
    seen = set()
    while stack:
        node = stack.pop()
        if node in seen:
            continue
        seen.add(node)
        for e in adj.get(node, []):
            descendants.append(e)
            stack.append((e["child"]["kind"], e["child"]["id"]))
    return {"session_id": session_id, "root_exploits": root_exploits, "descendants": descendants}
