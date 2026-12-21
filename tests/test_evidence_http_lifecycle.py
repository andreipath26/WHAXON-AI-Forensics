"""HTTP evidence lifecycle regressions.

These tests deliberately exercise the public web contract rather than the
implementation helper used to choose an evidence directory.  An upload must
become a durable record and a downloadable file atomically enough for an
operator, while failures and unsafe paths must not expose the data directory.
"""
from __future__ import annotations

import hashlib
import io

import pytest

from whaxon.core import Core
from whaxon.interfaces.web.server import AsyncRunner, JobRegistry, create_app


@pytest.fixture
def evidence_app(tmp_path, monkeypatch):
    key_file = tmp_path / "sensitive-vault.key"
    key_file.write_bytes(b"k" * 32)
    key_file.chmod(0o600)
    monkeypatch.setenv("WHAXON_SENSITIVE_VAULT_KEY_FILE", str(key_file))
    core = Core(tmp_path)
    core.store.create("http-evidence-job")
    app = create_app(core, JobRegistry(core), AsyncRunner(core))
    app.config["TESTING"] = True
    return app, core


def test_file_evidence_round_trip_and_delete_removes_attachment(evidence_app):
    app, core = evidence_app
    client = app.test_client()

    uploaded = client.post(
        "/api/jobs/http-evidence-job/evidence",
        data={
            "file": (io.BytesIO(b"captured response\n"), "response.txt"),
            "note": "captured during the bounded regression",
        },
        content_type="multipart/form-data",
    )
    assert uploaded.status_code == 201
    seq = uploaded.get_json()["seq"]
    record = core.store.list_evidence("http-evidence-job")[0]
    assert record["seq"] == seq
    assert record["name"] == "response.txt"
    assert record["sha256"] == hashlib.sha256(b"captured response\n").hexdigest()
    assert record["size_bytes"] == len(b"captured response\n")
    attachment = core.data_dir / record["path"]
    assert attachment.is_file()
    assert attachment.read_bytes() == b"captured response\n"

    downloaded = client.get(f"/api/jobs/http-evidence-job/evidence/{seq}/download")
    assert downloaded.status_code == 200
    assert downloaded.data == b"captured response\n"

    removed = client.delete(f"/api/jobs/http-evidence-job/evidence/{seq}")
    assert removed.status_code == 200
    assert removed.get_json() == {"ok": True}
    assert not attachment.exists()
    assert core.store.list_evidence("http-evidence-job") == []


def test_download_rejects_tampered_attachment(evidence_app):
    app, core = evidence_app
    client = app.test_client()
    uploaded = client.post(
        "/api/jobs/http-evidence-job/evidence",
        data={"file": (io.BytesIO(b"original"), "proof.txt")},
        content_type="multipart/form-data",
    )
    assert uploaded.status_code == 201
    record = core.store.list_evidence("http-evidence-job")[0]
    attachment = core.data_dir / record["path"]
    attachment.write_bytes(b"tampered")
    response = client.get(f"/api/jobs/http-evidence-job/evidence/{record['seq']}/download")
    assert response.status_code == 409
    assert response.get_json() == {"error": "evidence integrity check failed"}


def test_failed_metadata_write_leaves_no_orphan_upload(evidence_app, monkeypatch):
    app, core = evidence_app

    def fail_metadata_write(*args, **kwargs):
        raise RuntimeError("injected metadata failure")

    monkeypatch.setattr(core.store, "add_evidence", fail_metadata_write)
    response = app.test_client().post(
        "/api/jobs/http-evidence-job/evidence",
        data={"file": (io.BytesIO(b"must not remain"), "orphan.txt")},
        content_type="multipart/form-data",
    )

    assert response.status_code == 500
    assert response.get_json()["error"] == "evidence upload failed"
    assert core.store.list_evidence("http-evidence-job") == []
    evidence_dir = core.data_dir / "evidence" / "http-evidence-job"
    if evidence_dir.exists():
        assert list(evidence_dir.iterdir()) == []


def test_download_and_delete_reject_symlink_escape(evidence_app, tmp_path):
    app, core = evidence_app
    outside = tmp_path / "outside-secret.txt"
    outside.write_bytes(b"outside data")
    evidence_dir = core.data_dir / "evidence" / "http-evidence-job"
    evidence_dir.mkdir(parents=True)
    escaped = evidence_dir / "escaped.txt"
    try:
        escaped.symlink_to(outside)
    except (OSError, NotImplementedError):
        pytest.skip("file symlinks unavailable")

    seq = core.store.add_evidence(
        "http-evidence-job",
        "file",
        "escaped.txt",
        path="evidence/http-evidence-job/escaped.txt",
    )
    client = app.test_client()
    download = client.get(f"/api/jobs/http-evidence-job/evidence/{seq}/download")
    assert download.status_code == 403
    delete = client.delete(f"/api/jobs/http-evidence-job/evidence/{seq}")
    assert delete.status_code == 403
    assert outside.read_bytes() == b"outside data"
    assert core.store.list_evidence("http-evidence-job")[0]["seq"] == seq
