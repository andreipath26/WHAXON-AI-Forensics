"""Focused tests for explicit source binding and evidence provenance."""
from __future__ import annotations

import hashlib
import hmac
import json
import sqlite3
import tempfile
import unittest
from pathlib import Path

from whaxon.core.assessment_records import Assessment, Organization
from whaxon.core.assessment_store import AssessmentStore


class PlainJobStore:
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
            "CREATE TABLE engine_v2_execution_jobs (job_id TEXT PRIMARY KEY, marked_at REAL);"
            "CREATE TABLE workflow_plans (id TEXT PRIMARY KEY, mission_id TEXT, digest TEXT);"
            "CREATE TABLE workflow_run_requests (id TEXT PRIMARY KEY, plan_id TEXT, "
            "plan_digest TEXT, status TEXT, execution_context_json TEXT);"
        )
        connection.commit()
        connection.close()

    def sensitive_lookup_token(self, namespace, value):
        return hmac.new(
            b"unit-test-only-lookup-key",
            (namespace + "\\0" + value).encode(),
            hashlib.sha256,
        ).hexdigest()

    def _conn(self):
        connection = sqlite3.connect(self.path, isolation_level=None)
        connection.row_factory = sqlite3.Row
        return connection


class AssessmentSourceBindingTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.jobs = PlainJobStore(str(Path(self.temp.name) / "state.db"))
        self.store = AssessmentStore(self.jobs)
        self.store.create_organization(Organization("org", "Organization"), "owner")
        conn = self.jobs._conn()
        conn.execute("INSERT INTO missions(id) VALUES ('mission')")
        conn.close()
        self.store.create_assessment(
            Assessment("assessment", "org", "Assessment"), "owner", mission_id="mission",
        )
        conn = self.jobs._conn()
        conn.execute("INSERT INTO jobs(id,target) VALUES ('job', 'target.example')")
        conn.execute(
            "INSERT INTO findings VALUES (?,?,?,?,?,?,?,?,?,?,?)",
            ("job", 1, "finding", "medium", "scanner", '{"a":1}', "line", "{}", "unverified", None, ""),
        )
        conn.execute(
            "INSERT INTO evidence VALUES (?,?,?,?,?,?,?)",
            ("job", 2, "file", "capture", "/tmp/capture", "original note", 123.5),
        )
        conn.close()

    def tearDown(self):
        self.temp.cleanup()

    def _seed_execution_request(self, context):
        context_json = json.dumps({
            key: context[key] for key in (
                "assessment_id", "organization_id", "mission_id", "principal_id",
            )
        }, sort_keys=True, separators=(",", ":"))
        plan_id = "plan-" + context["run_request_id"]
        conn = self.jobs._conn()
        conn.execute(
            "INSERT INTO workflow_plans(id,mission_id,digest) VALUES (?,?,?)",
            (plan_id, context["mission_id"], "digest"),
        )
        conn.execute(
            "INSERT INTO workflow_run_requests "
            "(id,plan_id,plan_digest,status,execution_context_json) VALUES (?,?,?,?,?)",
            (context["run_request_id"], plan_id, "digest", "running", context_json),
        )
        conn.close()

    def test_owner_binding_is_audited_and_required_before_link(self):
        self.store.add_member("org", "member", "member", actor_id="owner")
        with self.assertRaises(PermissionError):
            self.store.bind_job_source("assessment", "job", "member")
        with self.assertRaises(PermissionError):
            self.store.link_finding("assessment", "job", 1, "owner")

        first = self.store.bind_job_source("assessment", "job", "owner")
        second = self.store.bind_job_source("assessment", "job", "owner")
        self.assertEqual(first, second)
        self.assertEqual(first["binding_kind"], "explicit_import")
        self.store.link_finding("assessment", "job", 1, "owner")
        conn = self.jobs._conn()
        event = conn.execute(
            "SELECT payload_json FROM assessment_events WHERE event_type='source_job_bound'"
        ).fetchone()
        self.assertIsNotNone(event)
        self.assertFalse(json.loads(event["payload_json"])["external_ownership_authenticated"])
        conn.close()

    def test_execution_binding_is_audited_idempotent_and_linkable(self):
        self.store.add_member("org", "member", "member", actor_id="owner")
        conn = self.jobs._conn()
        conn.execute(
            "INSERT INTO engine_v2_execution_jobs(job_id,marked_at) VALUES (?,?)",
            ("new-execution-job", 1.0),
        )
        conn.close()
        context = {
            "assessment_id": "assessment",
            "organization_id": "org",
            "mission_id": "mission",
            "principal_id": "member",
            "run_request_id": "run-1",
        }
        self._seed_execution_request(context)
        first = self.store.bind_execution_job(
            context, "new-execution-job", tool_id="fixture", lease_token="lease",
        )
        second = self.store.bind_execution_job(
            context, "new-execution-job", tool_id="fixture", lease_token="lease",
        )
        self.assertEqual(first, second)
        self.assertEqual(first["binding_kind"], "assessment_execution")
        self.jobs._conn().execute(
            "INSERT INTO findings(job_id,seq,kind,severity,source,data_json,raw_line,enrichment_json) "
            "VALUES (?,?,?,?,?,?,?,?)",
            ("new-execution-job", 1, "test", "info", "fixture", "{}", "", "{}"),
        )
        self.jobs._conn().execute(
            "INSERT INTO evidence(job_id,seq,kind,name,path,note,added_at) VALUES (?,?,?,?,?,?,?)",
            ("new-execution-job", 2, "test", "fixture", "", "", 1.0),
        )
        self.store.link_finding("assessment", "new-execution-job", 1, "member")
        evidence_ref = self.store.link_evidence("assessment", "new-execution-job", 2, "member")
        self.assertTrue(evidence_ref)
        with self.assertRaises(PermissionError):
            self.store.bind_job_source("assessment", "new-execution-job", "owner")
        conn = self.jobs._conn()
        event = conn.execute(
            "SELECT actor_id,payload_json FROM assessment_events "
            "WHERE event_type='assessment_execution_job_bound'"
        ).fetchone()
        self.assertEqual(event["actor_id"], "member")
        payload = json.loads(event["payload_json"])
        self.assertEqual(payload["binding_kind"], "assessment_execution")
        self.assertFalse(payload["external_ownership_authenticated"])
        self.assertEqual(conn.execute(
            "SELECT count(*) FROM assessment_execution_bindings WHERE job_lookup_key=?",
            (self.store._lookup_token("assessment_execution_bindings:job_id", "new-execution-job"),),
        ).fetchone()[0], 1)
        conn.close()

    def test_explicit_imported_job_cannot_be_reclassified_as_execution(self):
        context = {
            "assessment_id": "assessment", "organization_id": "org",
            "mission_id": "mission", "principal_id": "owner",
            "run_request_id": "run-import-conflict",
        }
        self._seed_execution_request(context)
        conn = self.jobs._conn()
        conn.execute(
            "INSERT INTO engine_v2_execution_jobs(job_id,marked_at) VALUES (?,?)",
            ("job", 1.0),
        )
        conn.close()
        self.store.bind_job_source("assessment", "job", "owner")
        with self.assertRaises(PermissionError):
            self.store.bind_execution_job(context, "job", tool_id="fixture")

    def test_execution_binding_audit_failure_rolls_back_job_and_binding(self):
        conn = self.jobs._conn()
        conn.execute(
            "INSERT INTO engine_v2_execution_jobs(job_id,marked_at) VALUES (?,?)",
            ("new-job", 1.0),
        )
        conn.execute(
            "CREATE TRIGGER reject_execution_audit BEFORE INSERT ON assessment_events "
            "WHEN NEW.event_type='assessment_execution_job_bound' "
            "BEGIN SELECT RAISE(ABORT,'rejected'); END"
        )
        conn.close()
        context = {
            "assessment_id": "assessment", "organization_id": "org",
            "mission_id": "mission", "principal_id": "owner",
            "run_request_id": "run-rollback",
        }
        self._seed_execution_request(context)
        with self.assertRaises(sqlite3.IntegrityError):
            self.store.bind_execution_job(
                context, "new-job", tool_id="fixture",
            )
        conn = self.jobs._conn()
        self.assertIsNone(conn.execute(
            "SELECT 1 FROM jobs WHERE id='new-job'"
        ).fetchone())
        self.assertEqual(conn.execute(
            "SELECT count(*) FROM assessment_execution_bindings WHERE job_id='new-job'"
        ).fetchone()[0], 0)
        conn.close()

    def test_full_source_row_hash_and_original_evidence_time_are_preserved(self):
        self.store.bind_job_source("assessment", "job", "owner")
        finding_ref = self.store.link_finding("assessment", "job", 1, "owner")
        evidence_bytes = b"artifact contents"
        evidence_ref = self.store.link_evidence(
            "assessment", "job", 2, "owner", artifact_bytes=evidence_bytes,
        )
        conn = self.jobs._conn()
        finding_record = conn.execute(
            "SELECT data_json FROM assessment_records WHERE id=?", (finding_ref,)
        ).fetchone()
        self.assertEqual(
            json.loads(finding_record["data_json"])["source_digest"],
            hashlib.sha256(json.dumps(
                {"source_type": "finding", "source_row": dict(conn.execute(
                    "SELECT * FROM findings WHERE job_id='job' AND seq=1"
                ).fetchone())},
                sort_keys=True, separators=(",", ":"), ensure_ascii=False,
            ).encode()).hexdigest(),
        )
        evidence_ref_row = conn.execute(
            "SELECT * FROM assessment_evidence_refs WHERE id=?", (evidence_ref,)
        ).fetchone()
        self.assertEqual(evidence_ref_row["source_added_at"], 123.5)
        self.assertEqual(evidence_ref_row["acquired_at"], 123.5)
        self.assertGreaterEqual(evidence_ref_row["linked_at"], 123.5)
        self.assertEqual(
            evidence_ref_row["artifact_sha256"], hashlib.sha256(evidence_bytes).hexdigest()
        )

        conn.execute("UPDATE findings SET severity='high' WHERE job_id='job' AND seq=1")
        second_ref = self.store.link_finding("assessment", "job", 1, "owner")
        first_digest = json.loads(finding_record["data_json"])["source_digest"]
        second_digest = json.loads(conn.execute(
            "SELECT data_json FROM assessment_records WHERE id=?", (second_ref,)
        ).fetchone()["data_json"])["source_digest"]
        self.assertNotEqual(first_digest, second_digest)
        conn.close()

    def test_link_failure_rolls_back_reference_and_record_together(self):
        self.store.bind_job_source("assessment", "job", "owner")
        conn = self.jobs._conn()
        conn.execute(
            "CREATE TRIGGER reject_evidence_record BEFORE INSERT ON assessment_records "
            "WHEN NEW.record_type='evidence_reference' BEGIN SELECT RAISE(ABORT,'rejected'); END"
        )
        conn.close()
        with self.assertRaises(sqlite3.IntegrityError):
            self.store.link_evidence("assessment", "job", 2, "owner")
        conn = self.jobs._conn()
        self.assertEqual(conn.execute(
            "SELECT count(*) FROM assessment_evidence_refs"
        ).fetchone()[0], 0)
        self.assertEqual(conn.execute(
            "SELECT count(*) FROM assessment_records WHERE record_type='evidence_reference'"
        ).fetchone()[0], 0)
        conn.close()


if __name__ == "__main__":
    unittest.main()
