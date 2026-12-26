"""Regression coverage for the bounded E9 SARIF API import slice."""
from __future__ import annotations

import hashlib
import json

from whaxon.core import Core
from whaxon.interfaces.web.server import AsyncRunner, JobRegistry, create_app


def _document() -> dict:
    return {
        "version": "2.1.0",
        "runs": [{
            "tool": {"driver": {"name": "Fixture", "rules": [{"id": "RULE-1"}]}},
            "results": [{
                "ruleId": "RULE-1",
                "level": "error",
                "message": {"text": "offline observation"},
                "locations": [{"physicalLocation": {
                    "artifactLocation": {"uri": "src/app.py"},
                    "region": {"startLine": 7},
                }}],
            }],
        }],
    }


def _client(tmp_path):
    core = Core(data_dir=tmp_path / "data")
    app = create_app(core, JobRegistry(core), AsyncRunner(core))
    return core, app.test_client()


def test_api_sarif_import_persists_unverified_job_and_digest(tmp_path) -> None:
    document = _document()
    core, client = _client(tmp_path)

    response = client.post(
        "/api/v2/sarif/import",
        json={"document": document, "target": "checkout-service"},
    )

    assert response.status_code == 201
    payload = response.get_json()
    assert payload["target"] == "checkout-service"
    assert payload["imported_count"] == 1
    assert payload["unverified"] is True

    raw = json.dumps(document, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()
    assert payload["artifact_sha256"] == hashlib.sha256(raw).hexdigest()
    assert core.store.get_findings(payload["job_id"])[0]["data"]["imported_unverified"] is True
    assert core.store.get(payload["job_id"])["status"] == "completed"


def test_api_sarif_import_rejects_invalid_target_before_persisting(tmp_path) -> None:
    core, client = _client(tmp_path)

    response = client.post(
        "/api/v2/sarif/import",
        json={"document": _document(), "target": "bad\\nlabel"},
    )

    assert response.status_code == 400
    assert "control characters" in response.get_json()["error"]
    assert core.store.history(limit=10) == []


def test_api_sarif_import_rejects_empty_results(tmp_path) -> None:
    _core, client = _client(tmp_path)

    response = client.post(
        "/api/v2/sarif/import",
        json={"document": {"version": "2.1.0", "runs": []}},
    )

    assert response.status_code == 400
    assert "no results" in response.get_json()["error"]
