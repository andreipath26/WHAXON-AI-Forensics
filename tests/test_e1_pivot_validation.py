from __future__ import annotations

import sqlite3

import pytest

from whaxon.core.pivot import add_edge, chain_for_session, ensure_table, graph


def _db():
    conn = sqlite3.connect(':memory:')
    ensure_table(conn)
    return conn


@pytest.mark.parametrize(
    ('args',),
    [
        (('invalid', 'x', 'session', '1', 'from_exploit'),),
        (('exploit', 'x', 'session', '1', 'invalid'),),
        (('exploit', 'x\n', 'session', '1', 'from_exploit'),),
    ],
)
def test_invalid_pivot_edges_fail_closed_without_mutation(args):
    conn = _db()
    with pytest.raises(ValueError):
        add_edge(conn, *args)
    assert graph(conn)['count'] == 0


def test_duplicate_pivot_edge_is_idempotent_and_valid_edges_are_traversable():
    conn = _db()
    assert add_edge(conn, 'exploit', 'e1', 'session', 's1', 'from_exploit', 'sealed evidence') is True
    assert add_edge(conn, 'exploit', 'e1', 'session', 's1', 'from_exploit', 'sealed evidence') is False
    assert add_edge(conn, 'session', 's1', 'forward', 'f1', 'tunnels_via', 'sealed evidence') is True
    chain = chain_for_session(conn, 's1')
    assert len(chain['root_exploits']) == 1
    assert len(chain['descendants']) == 1


def test_pivot_evidence_and_ids_are_bounded():
    conn = _db()
    with pytest.raises(ValueError):
        add_edge(conn, 'exploit', '', 'session', 's1', 'from_exploit')
    with pytest.raises(ValueError):
        add_edge(conn, 'exploit', 'e1', 'session', 's1', 'from_exploit', 'x' * 8193)
    with pytest.raises(ValueError):
        chain_for_session(conn, 's\x00')
