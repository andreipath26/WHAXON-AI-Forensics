"""Tests for the bounded assessment graph projection."""
from __future__ import annotations

import hmac
import sqlite3
import tempfile
import unittest
from pathlib import Path

from whaxon.core.assessment_records import (
    Assessment,
    Asset,
    GraphRecord,
    Organization,
    RecordRelation,
)
from whaxon.core.assessment_store import AssessmentStore


class GraphTestJobStore:
    def __init__(self, path: str):
        self.path = path
        connection = sqlite3.connect(path)
        connection.executescript(
            "CREATE TABLE jobs (id TEXT PRIMARY KEY, target TEXT);"
            "CREATE TABLE findings (job_id TEXT, seq INTEGER, kind TEXT, severity TEXT, "
            "source TEXT, data_json TEXT, raw_line TEXT, enrichment_json TEXT, "
            "verification_status TEXT, verified_by TEXT, verification_reason TEXT, "
            "PRIMARY KEY(job_id,seq));"
            "CREATE TABLE evidence (job_id TEXT, seq INTEGER, kind TEXT, name TEXT, path TEXT, "
            "note TEXT, added_at REAL, PRIMARY KEY(job_id,seq));"
            "CREATE TABLE missions (id TEXT PRIMARY KEY);"
        )
        connection.commit()
        connection.close()

    def sensitive_lookup_token(self, namespace, value):
        return hmac.digest(
            b"unit-test-only-lookup-key", f"{namespace}\\0{value}".encode(), "sha256",
        ).hex()

    def _conn(self):
        connection = sqlite3.connect(self.path, isolation_level=None)
        connection.row_factory = sqlite3.Row
        return connection


class AssessmentGraphProjectionTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.job_store = GraphTestJobStore(str(Path(self.temp.name) / "state.db"))
        self.store = AssessmentStore(self.job_store)
        self.store.create_organization(Organization("org-one", "One"), "owner")
        self.assessment = Assessment("assessment-one", "org-one", "Review")
        self.store.create_assessment(self.assessment, "owner")

    def tearDown(self):
        self.temp.cleanup()

    def _record(self, record_id: str, record_type: str = "finding") -> GraphRecord:
        record = GraphRecord(
            id=record_id,
            organization_id="org-one",
            assessment_id="assessment-one",
            record_type=record_type,
        )
        self.store.add_record(record, "owner", label=record_id)
        return record

    def test_projection_returns_persisted_assets_records_and_edges(self):
        self.store.add_asset(
            Asset("asset-one", "org-one", "assessment-one", "example.test"),
            "owner",
        )
        finding = self._record("finding-one")
        evidence = self._record("evidence-one", "evidence")
        self.store.add_relation(
            RecordRelation(
                id="relation-one", organization_id="org-one",
                assessment_id="assessment-one", source_id=finding.id,
                target_id=evidence.id, relation_type="supports",
            ),
            "owner",
            provenance={"source": "reviewed evidence"},
        )

        graph = self.store.assessment_graph("assessment-one", "owner")

        asset_node_id = self.store._asset_node_id("assessment-one", "asset-one")
        nodes = {node["id"]: node for node in graph["nodes"]}
        self.assertIn(asset_node_id, nodes)
        self.assertEqual(nodes[asset_node_id]["node_type"], "asset")
        self.assertEqual(nodes[asset_node_id]["asset"]["canonical_target"], "example.test")
        self.assertEqual(nodes["finding-one"]["record"]["label"], "finding-one")
        self.assertEqual(
            graph["edges"],
            [{
                "id": "relation-one",
                "source": "finding-one",
                "relation_type": "supports",
                "target": "evidence-one",
                "provenance": {"source": "reviewed evidence"},
                "created_at": graph["edges"][0]["created_at"],
                "source_in_projection": True,
                "target_in_projection": True,
            }],
        )
        self.assertFalse(graph["truncated"])
        self.assertEqual(graph["schema_version"], "whaxon.assessment-graph.v1")

    def test_projection_requires_assessment_membership(self):
        with self.assertRaises(PermissionError):
            self.store.assessment_graph("assessment-one", "outsider")

    def test_projection_caps_nodes_and_marks_edges_outside_projection(self):
        source = self._record("a-source")
        target = self._record("z-target")
        self.store.add_relation(
            RecordRelation(
                id="relation-one", organization_id="org-one",
                assessment_id="assessment-one", source_id=source.id,
                target_id=target.id, relation_type="related_to",
            ),
            "owner",
        )

        graph = self.store.assessment_graph("assessment-one", "owner", limit=1)

        self.assertEqual(len(graph["nodes"]), 1)
        self.assertEqual(len(graph["edges"]), 1)
        self.assertTrue(graph["truncated"])
        edge = graph["edges"][0]
        self.assertNotEqual(
            edge["source_in_projection"], edge["target_in_projection"],
        )

    def test_projection_rejects_invalid_limits_and_unknown_assessments(self):
        for limit in (0, 5001, True):
            with self.subTest(limit=limit), self.assertRaises(ValueError):
                self.store.assessment_graph("assessment-one", "owner", limit=limit)
        with self.assertRaises(KeyError):
            self.store.assessment_graph("missing-assessment", "owner")


if __name__ == "__main__":
    unittest.main()
