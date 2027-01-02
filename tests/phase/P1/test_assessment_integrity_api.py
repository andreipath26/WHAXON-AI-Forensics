from __future__ import annotations

import hashlib

import pytest

from whaxon.core import Core
from whaxon.core.assessment_integrity import AssessmentIntegrity
from whaxon.core.assessment_integrity_store import (
    AssessmentIntegrityConflict,
    AssessmentIntegrityStore,
)
from whaxon.interfaces.web.server import AsyncRunner, JobRegistry, create_app


def _app(tmp_path, monkeypatch):
    monkeypatch.setenv("WHAXON_DATA", str(tmp_path))
    monkeypatch.delenv("WHAXON_AUTH_USER", raising=False)
    monkeypatch.delenv("WHAXON_AUTH_PASS_HASH", raising=False)
    core = Core(data_dir=tmp_path)
    app = create_app(core, JobRegistry(core), AsyncRunner(core))
    app.config["TESTING"] = True
    return app


def test_integrity_store_round_trips_and_rejects_stale_writer(tmp_path):
    store = AssessmentIntegrityStore(tmp_path / "integrity.db")
    integrity = AssessmentIntegrity()
    from whaxon.core.coverage_ledger import CoverageEntry

    integrity.record_coverage(CoverageEntry(
        asset_id="asset-1", capability_id="tls", outcome="tested_negative",
        evidence_ref="evidence/tls.json",
    ))
    saved = store.save("assessment-1", integrity, actor="operator")
    assert saved["version"] == 1
    assert store.load("assessment-1").coverage_summary()["executed"] == 1

    with pytest.raises(AssessmentIntegrityConflict):
        store.save("assessment-1", AssessmentIntegrity(), actor="other", expected_version=0)


def test_integrity_api_persists_findings_coverage_review_and_retest(tmp_path, monkeypatch):
    app = _app(tmp_path, monkeypatch)
    client = app.test_client()

    initial = client.get("/api/v2/assessments/assessment-1/integrity")
    assert initial.status_code == 200
    assert initial.get_json()["version"] == 0

    finding = {
        "kind": "open_port",
        "severity": "medium",
        "source": "nmap",
        "data": {"host": "example.test", "port": 443, "protocol": "tcp"},
    }
    created = client.post(
        "/api/v2/assessments/assessment-1/findings",
        json={"findings": [finding]},
    )
    assert created.status_code == 201
    assert created.get_json()["result"]["total_seen"] == 1
    version = created.get_json()["version"]

    coverage = client.post(
        "/api/v2/assessments/assessment-1/coverage",
        json={
            "asset_id": "asset-1",
            "capability_id": "tls",
            "outcome": "tested_negative",
            "evidence_ref": "evidence/tls.json",
            "expected_version": version,
        },
    )
    assert coverage.status_code == 201
    version = coverage.get_json()["version"]

    review = client.post(
        "/api/v2/assessments/assessment-1/reviews",
        json={
            "finding_id": "finding-1",
            "status": "triaged",
            "reason": "operator reviewed evidence",
            "expected_version": version,
        },
    )
    assert review.status_code == 201
    version = review.get_json()["version"]

    retest = client.post(
        "/api/v2/assessments/assessment-1/retests",
        json={
            "attempt_id": "attempt-1",
            "finding_id": "finding-1",
            "outcome": "inconclusive",
            "reason": "target unavailable",
            "evidence_ref": "evidence/retest-1.json",
            "expected_version": version,
        },
    )
    assert retest.status_code == 201

    restored = client.get("/api/v2/assessments/assessment-1/integrity")
    body = restored.get_json()
    assert restored.status_code == 200
    assert body["version"] == 4
    assert body["snapshot"]["dedup"]["total_seen"] == 1
    assert body["snapshot"]["coverage"]["entries"][0]["outcome"] == "tested_negative"
    assert body["snapshot"]["reviews"]["reviews"]["finding-1"]["status"] == "triaged"
    assert body["snapshot"]["retests"]["attempts"][0]["attempt_id"] == "attempt-1"

    findings_view = client.get("/api/v2/assessments/assessment-1/findings")
    assert findings_view.status_code == 200
    assert findings_view.get_json()["dedup"]["total_seen"] == 1
    retests_view = client.get("/api/v2/assessments/assessment-1/retests")
    assert retests_view.status_code == 200
    assert retests_view.get_json()["attempts"][0]["outcome"] == "inconclusive"


def test_integrity_api_returns_conflict_for_stale_version(tmp_path, monkeypatch):
    app = _app(tmp_path, monkeypatch)
    client = app.test_client()
    first = client.post(
        "/api/v2/assessments/assessment-2/coverage",
        json={
            "asset_id": "asset-2",
            "capability_id": "dns",
            "outcome": "skipped",
            "reason": "not requested",
            "expected_version": 0,
        },
    )
    assert first.status_code == 201
    stale = client.post(
        "/api/v2/assessments/assessment-2/coverage",
        json={
            "asset_id": "asset-2",
            "capability_id": "tls",
            "outcome": "unsupported",
            "reason": "provider unavailable",
            "expected_version": 0,
        },
    )
    assert stale.status_code == 409
    assert stale.get_json()["code"] == "version_conflict"
