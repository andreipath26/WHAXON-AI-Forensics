"""Focused tests for explicit source binding and evidence provenance."""
from __future__ import annotations

import hashlib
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
        )
        connection.commit()
        connection.close()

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
        self.store.create_assessment(Assessment("assessment", "org", "Assessment"), "owner")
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
