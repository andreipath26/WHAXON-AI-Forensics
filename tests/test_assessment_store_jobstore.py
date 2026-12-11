"""Integration checks against WHAXON's encrypted JobStore connection."""
import sqlite3

from whaxon.core.assessment_records import Assessment, Organization
from whaxon.core.store import JobStore


def test_assessment_migrations_and_sensitive_scope_use_jobstore_encryption(tmp_path, monkeypatch):
    key_file = tmp_path / "vault.key"
    key_file.write_bytes(b"stage1-test-vault-key-32-bytes!!")
    key_file.chmod(0o600)
    monkeypatch.setenv("WHAXON_SENSITIVE_VAULT_KEY_FILE", str(key_file))
    database = tmp_path / "assessment.db"
    store = JobStore(database)
    assessments = store.assessments
    assessments.create_organization(Organization("org-enc", "Sensitive Org"), "owner")
    assessments.create_assessment(
        Assessment("assessment-enc", "org-enc", "Sensitive Assessment"),
        "owner",
        scope={"targets": ["private.example.test"]},
    )

    raw = sqlite3.connect(database)
    try:
        org_name = raw.execute("SELECT name FROM organizations").fetchone()[0]
        assessment_scope = raw.execute(
            "SELECT scope_json FROM assessments"
        ).fetchone()[0]
        assert "Sensitive Org" not in org_name
        assert "private.example.test" not in assessment_scope
        assert raw.execute(
            "SELECT version FROM whaxon_schema_migrations ORDER BY version"
        ).fetchall()
    finally:
        raw.close()

    assert assessments.get_assessment("assessment-enc", "owner")["scope"] == {
        "targets": ["private.example.test"]
    }
