"""Integration tests for organization-isolated assessment persistence."""
from __future__ import annotations

import hmac
import sqlite3
import tempfile
import unittest
from pathlib import Path

from whaxon.core.assessment_records import Assessment, Asset, Organization
from whaxon.core.assessment_store import CURRENT_SCHEMA_VERSION, AssessmentStore


class PlainTestJobStore:
    """Minimal JobStore-shaped fixture; production uses its encrypted connection."""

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
            b"unit-test-only-lookup-key", f"{namespace}\0{value}".encode(), "sha256",
        ).hex()

    def _conn(self):
        connection = sqlite3.connect(self.path, isolation_level=None)
        connection.row_factory = sqlite3.Row
        return connection


class AssessmentStoreTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.job_store = PlainTestJobStore(str(Path(self.temp.name) / "state.db"))
        self.store = AssessmentStore(self.job_store)
        self.store.create_organization(Organization("org-one", "One"), "owner")
        self.assessment = Assessment("assessment-one", "org-one", "Quarterly review")
        self.store.create_assessment(self.assessment, "owner", objective="Review in-scope hosts")

    def tearDown(self):
        self.temp.cleanup()

    def test_membership_role_and_cross_organization_boundary(self):
        self.store.add_member("org-one", "viewer", "viewer", actor_id="owner")
        with self.assertRaises(PermissionError):
            self.store.add_asset(
                Asset("asset-v", "org-one", "assessment-one", "example.test"), "viewer"
            )
        self.assertEqual(self.store.get_assessment("assessment-one", "viewer")["id"], "assessment-one")
        self.assertIsNone(self.store.get_assessment("assessment-one", "outsider"))

    def test_requested_member_role_is_not_replaced_by_actor_role(self):
        self.store.add_member("org-one", "member-one", "member", actor_id="owner")
        connection = self.job_store._conn()
        role = connection.execute(
            "SELECT role FROM organization_memberships WHERE organization_id=? AND principal_id=?",
            ("org-one", "member-one"),
        ).fetchone()["role"]
        connection.close()
        self.assertEqual(role, "member")
        self.store.add_member("org-one", "viewer-two", "viewer", actor_id="owner")
        connection = self.job_store._conn()
        role = connection.execute(
            "SELECT role FROM organization_memberships WHERE organization_id=? AND principal_id=?",
            ("org-one", "viewer-two"),
        ).fetchone()["role"]
        connection.close()
        self.assertEqual(role, "viewer")

    def test_legacy_job_rows_survive_additive_migrations_and_restart(self):
        connection = self.job_store._conn()
        connection.execute("INSERT INTO jobs(id,target) VALUES (?,?)", ("legacy-job", "old.example"))
        connection.execute(
            "INSERT INTO findings(job_id,seq,kind,severity,source,data_json,raw_line,"
            "enrichment_json,verification_status) VALUES (?,?,?,?,?,?,?,?,?)",
            ("legacy-job", 3, "finding", "low", "legacy", "{}", "raw", "{}", "unverified"),
        )
        connection.close()

        first = AssessmentStore(self.job_store)
        second = AssessmentStore(self.job_store)
        connection = self.job_store._conn()
        try:
            self.assertEqual(
                connection.execute("SELECT target FROM jobs WHERE id='legacy-job'").fetchone()[0],
                "old.example",
            )
            self.assertEqual(
                connection.execute("SELECT raw_line FROM findings WHERE job_id='legacy-job' AND seq=3").fetchone()[0],
                "raw",
            )
            self.assertEqual(
                connection.execute("SELECT MAX(version) FROM whaxon_schema_migrations").fetchone()[0],
                CURRENT_SCHEMA_VERSION,
            )
            self.assertEqual(
                connection.execute("PRAGMA table_info(assessment_evidence_refs)").fetchall()[-1][1],
                "linked_at",
            )
        finally:
            connection.close()
        self.assertIsInstance(first, AssessmentStore)
        self.assertIsInstance(second, AssessmentStore)

    def test_asset_history_and_snapshot_digest(self):
        asset = Asset("asset-one", "org-one", "assessment-one", "HTTPS://EXAMPLE.TEST/path")
        self.assertEqual(self.store.add_asset(asset, "owner", context={"environment": "prod"}), "asset-one")
        self.assertEqual(self.store.list_assets("assessment-one", "owner")[0]["canonical_target"], "example.test")
        self.assertEqual(self.store.asset_history("assessment-one", "asset-one", "owner")[0]["event_type"], "created")
        snapshot = self.store.create_snapshot("assessment-one", "owner")
        self.assertTrue(self.store.verify_snapshot(snapshot["document"], snapshot["digest"]))

    def test_planning_lesson_context_is_reviewed_assessment_and_target_scoped(self):
        import time

        from whaxon.core.assessment_store import _assessment_record_digest
        from whaxon.core.lesson_records import (
            Applicability,
            ConfidenceInputs,
            SourceRecordRef,
            create_lesson,
        )

        connection = self.job_store._conn()
        connection.execute("INSERT INTO missions(id) VALUES (?)", ("mission-one",))
        connection.close()
        linked = Assessment("assessment-linked", "org-one", "Mission assessment")
        self.store.create_assessment(
            linked, "owner", mission_id="mission-one",
        )
        self.store.add_asset(
            Asset("mission-asset", "org-one", linked.id, "example.test", "web_service"),
            "owner",
        )
        self.store.add_assessment_record(
            linked.id, "owner", record_id="finding-source", record_type="finding",
            label="Verified observation", data={"status": "verified"},
        )
        connection = self.job_store._conn()
        try:
            row = connection.execute(
                "SELECT * FROM assessment_records WHERE id=? AND assessment_id=?",
                ("finding-source", linked.id),
            ).fetchone()
            digest = _assessment_record_digest(row)
        finally:
            connection.close()
        draft = create_lesson(
            assessment_id=linked.id, outcome="positive",
            statement="The reviewed issue recurred on the assessed service.",
            applicability=Applicability(
                target_ids=("mission-asset",), asset_kinds=("web_service",),
                capability_ids=("http.headers",),
            ),
            confidence_inputs=ConfidenceInputs(
                evidence_quality=0.9, target_similarity=0.8,
                applicability=0.85, reviewer_reliability=0.95,
            ),
            source_refs=(SourceRecordRef("finding", "finding-source", digest),),
            created_at=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            created_by="owner",
        )
        revision_id = self.store.store_lesson(draft, "owner")
        self.store.review_lesson(
            linked.id, revision_id, "owner", decision="accepted",
        )

        context = self.store.planning_lessons_for_mission(
            "mission-one", "owner", "https://example.test/path",
            ["http.headers"],
        )
        self.assertEqual(len(context), 1)
        self.assertEqual(context[0]["lesson_id"], draft.lesson_id)
        self.assertEqual(context[0]["revision_id"], revision_id)
        self.assertEqual(context[0]["source_refs"][0]["record_id"], "finding-source")
        self.assertEqual(
            self.store.planning_lessons_for_mission(
                "mission-one", "owner", "other.example", ["http.headers"],
            ),
            [],
        )
        self.assertEqual(
            self.store.planning_lessons_for_mission(
                "mission-one", "outsider", "example.test", ["http.headers"],
            ),
            [],
        )
        self.assertEqual(
            self.store.planning_lessons_for_mission(
                "mission-one", "owner", "example.test", ["http.headers", "nmap"],
            )[0]["matched_capability_ids"],
            ["http.headers"],
        )

    def test_scope_and_lesson_write_permissions(self):
        self.store.add_member("org-one", "reader", "viewer", actor_id="owner")
        self.store.update_organization_scope("org-one", "owner", scope={"targets": ["example.test"]})
        self.assertEqual(self.store.get_organization_scope("org-one", "reader"), {"targets": ["example.test"]})
        with self.assertRaises(PermissionError):
            self.store.update_organization_scope("org-one", "reader", scope={})

    def test_assessment_scope_and_metadata_require_json_objects(self):
        with self.assertRaises(TypeError):
            self.store.create_assessment(
                Assessment("bad-scope", "org-one", "Invalid scope"), "owner", scope=[]
            )
        with self.assertRaises(TypeError):
            self.store.create_assessment(
                Assessment("bad-metadata", "org-one", "Invalid metadata"), "owner", metadata=[]
            )
        self.assertIsNone(self.store.get_assessment("bad-scope", "owner"))
        self.assertIsNone(self.store.get_assessment("bad-metadata", "owner"))

    def test_job_links_require_binding_to_same_assessment_and_organization(self):
        connection = self.job_store._conn()
        connection.execute(
            "INSERT INTO jobs(id,target) VALUES (?,?)", ("job-one", "example.test")
        )
        connection.execute(
            "INSERT INTO findings(job_id,seq,kind,severity,source,data_json,raw_line,"
            "enrichment_json,verification_status,verified_by,verification_reason) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?)",
            ("job-one", 1, "finding", "medium", "scanner", "{}", "{\"x\":1}",
             "{}", "unverified", None, ""),
        )
        connection.close()

        with self.assertRaises(PermissionError):
            self.store.link_finding("assessment-one", "job-one", 1, "owner")

        self.store.bind_job_source("assessment-one", "job-one", "owner")
        self.store.link_finding("assessment-one", "job-one", 1, "owner")

        self.store.create_organization(Organization("org-two", "Two"), "owner-two")
        assessment_two = Assessment("assessment-two", "org-two", "Second review")
        self.store.create_assessment(assessment_two, "owner-two")
        self.store.add_member("org-two", "owner", "member", actor_id="owner-two")
        with self.assertRaises(PermissionError):
            self.store.link_finding("assessment-two", "job-one", 1, "owner")

    def test_inventory_removal_history_relink_and_preserved_asset_metadata(self):
        imported = Asset("asset-imported", "org-one", "assessment-one", "inventory.example")
        self.store.sync_inventory_snapshot(
            "assessment-one", "scanner-a", "v1", [imported], "owner"
        )
        self.store.update_asset(
            "assessment-one", "asset-imported", "owner",
            context={"environment": "production"},
        )
        self.store.sync_inventory_snapshot(
            "assessment-one", "scanner-a", "v2", [], "owner", complete=True
        )
        self.assertEqual(
            [event["event_type"] for event in self.store.asset_history(
                "assessment-one", "asset-imported", "owner"
            )],
            ["created", "updated", "removed"],
        )
        self.store.sync_inventory_snapshot(
            "assessment-one", "scanner-a", "v3", [imported], "owner"
        )
        asset = self.store.list_assets("assessment-one", "owner")[0]
        self.assertEqual(asset["context"], {"environment": "production"})
        self.assertEqual(
            [event["event_type"] for event in self.store.asset_history(
                "assessment-one", "asset-imported", "owner"
            )],
            ["created", "updated", "removed", "relinked"],
        )

    def test_existing_asset_upsert_and_update_keep_graph_node_consistent(self):
        asset = Asset("asset-stable", "org-one", "assessment-one", "same.example")
        self.store.add_asset(asset, "owner", context={"environment": "staging"})
        another_id = self.store.add_asset(
            Asset("ignored-id", "org-one", "assessment-one", "https://same.example/path"),
            "owner", context={"environment": "production"},
        )
        self.assertEqual(another_id, "asset-stable")
        self.store.update_asset(
            "assessment-one", "asset-stable", "owner", display_name="Production host",
            lifecycle_status="inactive",
        )
        connection = self.job_store._conn()
        try:
            node = connection.execute(
                "SELECT label,data_json FROM assessment_records WHERE id=?",
                ("asset-node:assessment-one:asset-stable",),
            ).fetchone()
            self.assertEqual(node["label"], "Production host")
            data = __import__("json").loads(node["data_json"])
            self.assertEqual(data["lifecycle_status"], "inactive")
            self.assertEqual(data["context"], {"environment": "production"})
        finally:
            connection.close()


if __name__ == "__main__":
    unittest.main()
