"""Focused regression coverage for Stage 1 assessment store boundaries."""
from __future__ import annotations

import hashlib
import json
import sqlite3
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path

from whaxon.core.assessment_records import Assessment, AssessmentOutcome, Asset, Organization
from whaxon.core.assessment_store import AssessmentStore
from whaxon.core.lesson_records import (
    Applicability,
    ConfidenceInputs,
    SourceRecordRef,
    create_lesson,
    revise_lesson,
)


class JobStore:
    def __init__(self, path):
        self.path = path
        db = sqlite3.connect(path)
        db.executescript(
            "CREATE TABLE jobs (id TEXT PRIMARY KEY, target TEXT);"
            "CREATE TABLE findings (job_id TEXT, seq INTEGER, kind TEXT, severity TEXT, source TEXT, "
            "data_json TEXT, raw_line TEXT, enrichment_json TEXT, verification_status TEXT, "
            "verified_by TEXT, verification_reason TEXT, PRIMARY KEY(job_id,seq));"
            "CREATE TABLE evidence (job_id TEXT, seq INTEGER, kind TEXT, name TEXT, path TEXT, "
            "note TEXT, added_at REAL, PRIMARY KEY(job_id,seq));"
            "CREATE TABLE missions (id TEXT PRIMARY KEY);"
        )
        db.commit()
        db.close()

    def _conn(self):
        db = sqlite3.connect(self.path, isolation_level=None)
        db.row_factory = sqlite3.Row
        return db


class FailOnEventInsert:
    def __init__(self, connection, table):
        self._connection = connection
        self._table = table

    def execute(self, sql, *args):
        if sql.startswith("INSERT INTO " + self._table):
            raise sqlite3.OperationalError("injected audit event failure")
        return self._connection.execute(sql, *args)

    def __getattr__(self, name):
        return getattr(self._connection, name)


class AssessmentStoreStage1FixTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.job_store = JobStore(str(Path(self.temp.name) / "state.db"))
        self.store = AssessmentStore(self.job_store)
        self.store.create_organization(Organization("org", "Org"), "owner")
        self.assessment = Assessment("assessment", "org", "Review")
        self.store.create_assessment(self.assessment, "owner")

    def tearDown(self):
        self.temp.cleanup()

    @staticmethod
    def _record_digest(store, record_id):
        db = store.job_store._conn()
        try:
            row = db.execute("SELECT * FROM assessment_records WHERE id=?", (record_id,)).fetchone()
            payload = {
                "id": row["id"], "record_type": row["record_type"],
                "schema_version": row["schema_version"], "label": row["label"],
                "status": row["status"], "data": json.loads(row["data_json"]),
                "provenance": json.loads(row["provenance_json"]),
                "revision": row["revision"], "supersedes_id": row["supersedes_id"],
            }
            encoded = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
            return hashlib.sha256(encoded.encode()).hexdigest()
        finally:
            db.close()

    def test_create_and_lifecycle_status_guards(self):
        with self.assertRaises(ValueError):
            self.store.create_assessment(
                Assessment("already-active", "org", "Bypass", status="active"), "owner"
            )
        with self.assertRaises(ValueError):
            self.store.update_assessment_status("assessment", "owner", status="completed")
        self.store.update_assessment_status("assessment", "owner", status="active")
        self.store.update_assessment_status("assessment", "owner", status="active")
        self.store.update_assessment_status("assessment", "owner", status="completed")
        with self.assertRaises(ValueError):
            self.store.update_assessment_status("assessment", "owner", status="draft")

    def test_inventory_identity_includes_metadata_and_supports_reappearing_digest(self):
        asset = Asset("asset", "org", "assessment", "one.example")
        a = self.store.sync_inventory_snapshot("assessment", "src", "v1", [asset], "owner",
                                               source_metadata={"batch": 1})
        b = self.store.sync_inventory_snapshot("assessment", "src", "v1", [asset], "owner",
                                               source_metadata={"batch": 2})
        self.assertNotEqual(a["digest"], b["digest"])
        self.store.sync_inventory_snapshot("assessment", "src", "v2", [], "owner")
        reappeared = self.store.sync_inventory_snapshot("assessment", "src", "v1", [asset], "owner",
                                                        source_metadata={"batch": 1})
        self.assertFalse(reappeared["duplicate"])

    def test_template_instantiates_full_graph_with_provenance(self):
        template_id = self.store.create_template(
            "org", "owner", name="baseline", category="web", version=3,
            description="baseline", template={
                "objective": "Assess web surface", "scope": {"zone": "prod"},
                "assets": [{"key": "web", "target": "web.example", "asset_type": "web",
                            "ownership": {"team": "ops"}, "context": {"zone": "prod"}}],
                "records": [{"key": "risk", "record_type": "hypothesis", "label": "Risk",
                             "data": {"impact": "high"}}],
                "relations": [{"source_key": "risk", "target_key": "web", "relation_type": "affects"}],
            },
        )
        created = self.store.instantiate_template(
            template_id, Assessment("from-template", "org", "Templated"), "owner"
        )
        self.assertEqual(created["template_version"], 3)
        self.assertEqual(created["metadata"]["template_instance"]["template_id"], template_id)
        db = self.job_store._conn()
        try:
            self.assertEqual(db.execute("SELECT count(*) FROM assessment_assets WHERE assessment_id='from-template'").fetchone()[0], 1)
            self.assertEqual(db.execute("SELECT count(*) FROM assessment_relations WHERE assessment_id='from-template'").fetchone()[0], 2)
            self.assertTrue(db.execute("SELECT 1 FROM assessment_records WHERE assessment_id='from-template' AND record_type='hypothesis'").fetchone())
        finally:
            db.close()

    def test_snapshot_captures_full_current_and_historical_state(self):
        self.store.add_asset(Asset("asset", "org", "assessment", "one.example"), "owner")
        self.store.sync_inventory_snapshot("assessment", "src", "v1", [], "owner")
        snapshot = self.store.create_snapshot("assessment", "owner")
        document = snapshot["document"]
        self.assertEqual(len(document["asset_events"]), 1)
        self.assertEqual(len(document["inventory_syncs"]), 1)
        self.assertIn("evidence_refs", document)
        self.assertTrue(self.store.verify_snapshot(document, snapshot["digest"]))

    def test_lesson_source_creator_supersession_and_typed_retrieval(self):
        self.store.add_assessment_record(
            "assessment", "owner", record_id="finding-1", record_type="finding",
            label="Finding", data={"severity": "medium"},
        )
        ref = SourceRecordRef("finding", "finding-1", self._record_digest(self.store, "finding-1"))
        lesson = create_lesson(
            assessment_id="assessment", outcome="positive", statement="Mitigation worked",
            applicability=Applicability(target_ids=("web-1",), asset_kinds=("web",), capability_ids=("scan",)),
            confidence_inputs=ConfidenceInputs(.9, .8, .9, .8), source_refs=(ref,),
            created_at="2026-01-01T00:00:00Z", created_by="owner",
        )
        with self.assertRaises(PermissionError):
            self.store.store_lesson(lesson, "someone-else")
        bad_ref = SourceRecordRef("fact", ref.record_id, ref.record_digest)
        bad = create_lesson(
            assessment_id="assessment", outcome="positive", statement="wrong type",
            applicability=Applicability(), confidence_inputs=ConfidenceInputs(.9, .8, .9, .8),
            source_refs=(bad_ref,), created_at="2026-01-01T00:00:00Z", created_by="owner",
        )
        with self.assertRaises(ValueError):
            self.store.store_lesson(bad, "owner")
        self.store.store_lesson(lesson, "owner")
        self.store.review_lesson("assessment", lesson.revision_id, "owner", decision="accepted")
        applicable = self.store.retrieve_lessons(
            "assessment", "owner", target_id="web-1", asset_kind="web", capability_id="scan",
        )
        self.assertEqual([item.revision_id for item in applicable], [lesson.revision_id])
        self.assertEqual(self.store.retrieve_lessons(
            "assessment", "owner", target_id="other", asset_kind="web", capability_id="scan",
        ), ())
        revised = revise_lesson(
            lesson, statement="Updated mitigation", applicability=lesson.applicability,
            confidence_inputs=lesson.confidence_inputs, source_refs=lesson.source_refs,
            created_at="2026-01-02T00:00:00Z", created_by="owner",
        )
        invalid_lineage = replace(revised, supersedes_revision_id="a" * 64)
        with self.assertRaises(ValueError):
            self.store.store_lesson(invalid_lineage, "owner")
        self.store.store_lesson(revised, "owner")
        self.assertEqual(self.store.retrieve_lessons(
            "assessment", "owner", target_id="web-1", asset_kind="web", capability_id="scan",
        ), ())
        self.store.review_lesson("assessment", revised.revision_id, "owner", decision="accepted")
        self.assertEqual(self.store.retrieve_lessons(
            "assessment", "owner", target_id="web-1", asset_kind="web", capability_id="scan",
        )[0].revision_id, revised.revision_id)

    def test_assessment_record_lineage_rejects_orphans_and_self_reference(self):
        with self.assertRaises(ValueError):
            self.store.add_assessment_record(
                "assessment", "owner", record_id="orphan", record_type="fact",
                label="Orphan", supersedes_id="missing",
            )
        self.store.add_assessment_record(
            "assessment", "owner", record_id="source", record_type="finding",
            label="Source",
        )
        with self.assertRaises(ValueError):
            self.store.add_assessment_record(
                "assessment", "owner", record_id="source-2", record_type="fact",
                label="Self", supersedes_id="source-2",
            )

    def test_audit_insert_failures_roll_back_outcome_and_lesson_updates(self):
        outcome = AssessmentOutcome(
            "outcome", "org", "assessment", "blocked", "waiting", (), 1.0,
        )
        self.store.record_outcome(outcome, "owner", unresolved=True)
        self.store.add_assessment_record(
            "assessment", "owner", record_id="source-for-audit", record_type="finding",
            label="Finding", data={"severity": "low"},
        )
        source_ref = SourceRecordRef(
            "finding", "source-for-audit", self._record_digest(self.store, "source-for-audit"),
        )
        def persist_lesson(outcome_name, lesson_id_time):
            lesson = create_lesson(
                assessment_id="assessment", outcome=outcome_name, statement="Lesson",
                applicability=Applicability(), confidence_inputs=ConfidenceInputs(.8, .8, .8, .8),
                source_refs=(source_ref,), created_at=lesson_id_time, created_by="owner",
            )
            self.store.store_lesson(lesson, "owner")
            return lesson

        review_target = persist_lesson("positive", "2026-02-01T00:00:00Z")
        withdraw_target = persist_lesson("negative", "2026-02-02T00:00:00Z")

        def fail_audit_insert(table, callback):
            original = self.store._conn
            self.store._conn = lambda: FailOnEventInsert(original(), table)
            try:
                with self.assertRaises(sqlite3.OperationalError):
                    callback()
            finally:
                self.store._conn = original

        fail_audit_insert(
            "assessment_outcome_events",
            lambda: self.store.resolve_outcome("outcome", "owner", note="resolved"),
        )
        fail_audit_insert(
            "assessment_lesson_events",
            lambda: self.store.review_lesson(
                "assessment", review_target.revision_id, "owner", decision="accepted",
            ),
        )
        fail_audit_insert(
            "assessment_lesson_events",
            lambda: self.store.withdraw_lesson(
                "assessment", withdraw_target.revision_id, "owner", reason="withdraw",
            ),
        )
        db = self.job_store._conn()
        try:
            self.assertEqual(db.execute(
                "SELECT unresolved FROM assessment_outcomes WHERE id='outcome'",
            ).fetchone()[0], 1)
            self.assertEqual(db.execute(
                "SELECT review_state FROM assessment_lessons WHERE revision_id=?",
                (review_target.revision_id,),
            ).fetchone()[0], "pending")
            self.assertEqual(db.execute(
                "SELECT review_state FROM assessment_lessons WHERE revision_id=?",
                (withdraw_target.revision_id,),
            ).fetchone()[0], "pending")
            self.assertEqual(db.execute(
                "SELECT count(*) FROM assessment_outcome_events WHERE outcome_id='outcome' AND event_type='resolved'",
            ).fetchone()[0], 0)
            self.assertEqual(db.execute(
                "SELECT count(*) FROM assessment_lesson_events WHERE event_type IN ('reviewed','withdrawn')",
            ).fetchone()[0], 0)
        finally:
            db.close()


if __name__ == "__main__":
    unittest.main()
