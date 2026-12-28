"""Tests for Batch 9 items 16-20: asset sync, categories, schema compat, platform compat, V2 API."""
from __future__ import annotations

import sqlite3

from whaxon.core import Core
from whaxon.core.assessment_categories import get_assessment_category
from whaxon.core.assessment_records import Assessment, Organization
from whaxon.core.asset_sync import TargetIdentity, diff_external_inventory
from whaxon.core.platform_compat import check_docker_desktop_compatibility
from whaxon.core.schema_compat import verify_sqlite_schema_and_indexes
from whaxon.interfaces.web.server import AsyncRunner, JobRegistry, create_app


def test_asset_sync_categories_schema_and_platform(tmp_path) -> None:
    t1 = TargetIdentity(hostname="api.example.com", ip="192.0.2.10", port=443)
    t2 = TargetIdentity(hostname="new.example.com", ip="192.0.2.11", port=443)
    diff = diff_external_inventory([t1], [t1, t2])
    assert diff["unchanged"] == [t1.fingerprint()]
    assert diff["added_candidates"] == [t2.fingerprint()]

    cat = get_assessment_category("bounty_program")
    assert cat.requires_programme_gate is True

    db = tmp_path / "schema.db"
    conn = sqlite3.connect(db)
    conn.execute("CREATE TABLE jobs (id TEXT PRIMARY KEY)")
    conn.execute("CREATE INDEX idx_jobs_id ON jobs (id)")
    conn.close()
    res = verify_sqlite_schema_and_indexes(db, required_tables=("jobs",), required_indexes=("idx_jobs_id",))
    assert res["ok"] is True

    plat = check_docker_desktop_compatibility(system="Windows", docker_socket=tmp_path / "no.sock", is_wsl=False)
    assert plat["ready"] is False
    assert any("WSL2" in str(n) for n in plat["notes"])  # type: ignore[attr-defined]


async def test_v2_services_extended_endpoints(tmp_path, monkeypatch) -> None:
    key_file = tmp_path / "vault.key"
    key_file.write_bytes(b"k" * 32)
    key_file.chmod(0o600)
    monkeypatch.setenv("WHAXON_SENSITIVE_VAULT_KEY_FILE", str(key_file))
    core = Core(data_dir=tmp_path / "data")
    await core.initialize(drain=False)
    core.assessment_store.create_organization(Organization("org", "Org"), "local")
    core.assessment_store.create_assessment(Assessment("api-plan", "org", "API plan"), "local")
    app = create_app(core, JobRegistry(core), AsyncRunner(core))
    client = app.test_client()

    assert client.get("/api/v2/skills").status_code == 200
    assert client.get("/api/v2/graph").status_code == 200
    assert client.get("/api/v2/traffic/search?host=example.com").status_code == 200
    assert client.get("/api/v2/archives").status_code == 200

    response = client.post(
        "/api/v2/assessment/plan",
        json={
            "assessment_id": "api-plan",
            "authorization": "engagement-2026-001",
            "targets": ["127.0.0.1"],
            "capabilities": [{"id": "port-scan", "target_types": ["ip"]}],
            "persist": True,
        },
    )
    assert response.status_code == 201
    assert response.json["checks"][0]["status"] == "planned"
    core.assessment_plans.pop("api-plan")
    persisted = client.get("/api/v2/assessment/plan/api-plan")
    assert persisted.status_code == 200
    assert persisted.json["schema_version"] == "whaxon.authorized-assessment-plan.v1"
    assert client.get("/api/v2/assessment/plan/api-plan/coverage").status_code == 200
    assert client.get("/api/v2/assessment/attack-paths?assessment_id=api-plan").status_code == 200

    remediation = client.post(
        "/api/v2/findings/remediation",
        json={
            "remediation_id": "rem-api-1",
            "finding_id": "finding-api-1",
            "action": "deploy patch",
            "owner": "operator",
            "state": "accepted",
        },
    )
    assert remediation.status_code == 201
    assert client.get("/api/v2/findings/remediation/rem-api-1").json["remediation"]["state"] == "accepted"
