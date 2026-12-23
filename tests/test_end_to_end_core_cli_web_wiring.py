"""End-to-end integration tests wiring Core, EventBus, CLI, and V2 Web API."""
from __future__ import annotations

import json

from whaxon.core import Core
from whaxon.core.events import JobFindings, JobStarted
from whaxon.interfaces.cli import doctor_cmd, sarif_cmd
from whaxon.interfaces.web.server import AsyncRunner, JobRegistry, create_app


async def test_core_eventbus_populates_graph_and_v2_endpoints_serve_live_state(tmp_path) -> None:
    core = Core(data_dir=tmp_path / "data")
    # Seed an interrupted archive restore before initialize()
    stage = tmp_path / "stale-stage"
    stage.mkdir()
    (stage / "partial.bin").write_bytes(b"123")
    tx_id = core.archive_journal.begin(
        assessment_id="a-1", operation="restore", staging_dir=stage, initial_status="restoring"
    )

    await core.initialize(drain=False)
    # Startup recovery cleaned up interrupted restore
    assert not stage.exists()
    assert core.archive_journal.get(tx_id).status == "aborted"  # type: ignore[union-attr]

    import asyncio

    # Emit live job + duplicate findings through EventBus
    core.bus.publish(JobStarted(job_id="job-1", tool_id="nmap", target="10.0.0.5"))
    await asyncio.sleep(0.02)
    from whaxon.core.events import JobFinished

    core.bus.publish(
        JobFindings(
            job_id="job-1",
            findings=[
                {"kind": "open_port", "severity": "medium", "source": "nmap", "data": {"host": "10.0.0.5", "port": 22}},
                {"kind": "open_port", "severity": "high", "source": "masscan", "data": {"host": "10.0.0.5", "port": 22}},
            ],
        )
    )
    core.bus.publish(JobFinished(job_id="job-1", exit_code=0, duration_s=0.1))
    await asyncio.sleep(0.02)

    # Capture traffic & register archive on Core
    core.traffic_store.capture(
        assessment_id="a-1",
        method="GET",
        url="https://api.example.com/v1/users",
        status_code=200,
        req_headers={"Authorization": "Bearer topsecret"},
        resp_body=b'{"users":[]}',
    )
    arch_file = core.archive_catalog.archive_dir / "a1.tar.gz"
    arch_file.write_bytes(b"tar-bytes")
    core.archive_catalog.register_archive(assessment_id="a-1", file_path=arch_file)

    app = create_app(core, JobRegistry(core), AsyncRunner(core))
    client = app.test_client()

    # Live graph projection reflects JobFindings
    g = client.get("/api/v2/graph").get_json()
    assert any(n["id"] == "asset:10.0.0.5" for n in g["nodes"])
    assert any(e["source"] == "asset:10.0.0.5" and e["type"] == "exposes" for e in g["edges"])

    # Live traffic search redacts Authorization
    tr = client.get("/api/v2/traffic/search?host=api.example.com").get_json()
    assert len(tr["records"]) == 1
    assert tr["records"][0]["req_headers"]["Authorization"] == "[REDACTED]"

    # Live archive catalog
    ar = client.get("/api/v2/archives").get_json()
    assert ar["statistics"]["archive_count"] == 1

    # Live finding deduplication (Suggester may also emit a suggestion finding)
    dd = client.get("/api/v2/findings/dedup").get_json()
    assert dd["total_seen"] >= 2
    assert dd["duplicate_count"] >= 1
    open_ports = [f for f in dd["unique_findings"] if f["kind"] == "open_port"]
    assert len(open_ports) == 1
    assert open_ports[0]["severity"] == "high"


def test_cli_sarif_dedup_and_doctor_isolation(tmp_path, capsys) -> None:
    sarif_file = tmp_path / "scan.sarif"
    sarif_file.write_text(
        json.dumps({
            "version": "2.1.0",
            "runs": [{
                "tool": {"driver": {"name": "semgrep"}},
                "results": [
                    {
                        "ruleId": "py.sqli",
                        "level": "warning",
                        "message": {"text": "SQLi"},
                        "locations": [{"physicalLocation": {"artifactLocation": {"uri": "db.py"}, "region": {"startLine": 10}}}],
                    },
                    {
                        "ruleId": "py.sqli",
                        "level": "error",
                        "message": {"text": "SQLi"},
                        "locations": [{"physicalLocation": {"artifactLocation": {"uri": "db.py"}, "region": {"startLine": 10}}}],
                    },
                ],
            }],
        }),
        encoding="utf-8",
    )
    rc = sarif_cmd.main([str(sarif_file), "--data", str(tmp_path / "cli-data"), "--dedup"])
    assert rc == 0
    out = capsys.readouterr().out
    assert "findings: 1 (unverified)" in out

    rc_doc = doctor_cmd.main(["--isolation", "--json"])
    assert rc_doc == 0
    doc_json = json.loads(capsys.readouterr().out)
    assert "checks" in doc_json
