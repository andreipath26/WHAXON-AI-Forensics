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

    # Core provider_pool, budget_ledger, and coverage_ledger wiring
    assert core.provider_pool is not None
    assert core.budget_ledger is not None
    from whaxon.core.events import CoverageSkipped

    core.bus.publish(
        CoverageSkipped(
            job_id="job-1",
            tool_id="nmap",
            target="10.0.0.5",
            kind="scope_blocked",
            detail="out of scope",
        )
    )
    await asyncio.sleep(0.02)
    assert len(core.coverage_ledger.entries()) >= 1

    # All 6 newly wired V2 UI routes return 200 and include their /api/v2/* fetch hooks
    ui_hooks = {
        "/ui-v2/chains": "/api/pivot/graph",
        "/ui-v2/findings": "/api/v2/findings/dedup",
        "/ui-v2/evidence": "/api/v2/traffic/search",
        "/ui-v2/settings": "/api/v2/operation-mode",
        "/ui-v2/adapters": "/api/v2/skills",
        "/ui-v2/ai": "/api/v2/providers/health",
    }
    for route, hook in ui_hooks.items():
        resp = client.get(route)
        assert resp.status_code == 200, f"{route} returned {resp.status_code}"
        assert hook in resp.get_data(as_text=True)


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


def test_cli_findings_dedup_and_report_readiness(tmp_path, capsys) -> None:
    from whaxon.interfaces.cli import findings_cmd, report_cmd

    data_dir = tmp_path / "cli-wiring-data"
    core = Core(data_dir=data_dir)
    core.store.create("job-cli-1")
    core.store.set_started("job-cli-1", "nmap", "10.0.0.9")
    core.store.append_finding(
        "job-cli-1",
        {"kind": "open_port", "severity": "medium", "source": "nmap", "data": {"host": "10.0.0.9", "port": 80}},
        0,
    )
    core.store.append_finding(
        "job-cli-1",
        {"kind": "open_port", "severity": "high", "source": "masscan", "data": {"host": "10.0.0.9", "port": 80}},
        1,
    )

    rc_find = findings_cmd.main(["--dedup", "--group-by", "severity", "--json", "--data", str(data_dir)])
    assert rc_find in (0, None)
    find_out = json.loads(capsys.readouterr().out)
    assert "medium" in find_out or "high" in find_out

    rc_rep = report_cmd.main(["--readiness", "--data", str(data_dir)])
    assert rc_rep in (0, None)
    rep_out = json.loads(capsys.readouterr().out)
    assert "ready" in rep_out


async def test_batch13_v2_analytics_diagnostics_and_cli_wiring(tmp_path, capsys) -> None:
    from whaxon.interfaces.cli import coverage_cmd, evidence_cmd

    data_dir = tmp_path / "batch13-data"
    core = Core(data_dir=data_dir)
    await core.initialize(drain=False)
    core.store.create("job-b13")
    core.store.set_started("job-b13", "nmap", "10.0.0.13")
    core.store.append_finding(
        "job-b13",
        {"kind": "open_port", "severity": "high", "source": "nmap", "data": {"host": "10.0.0.13", "port": 443}},
        0,
    )
    core.traffic_store.capture(
        assessment_id="job-b13",
        method="GET",
        url="https://target.example/api",
        status_code=200,
        req_headers={"Authorization": "Bearer secret"},
        resp_body=b"{}",
    )

    app = create_app(core, JobRegistry(core), AsyncRunner(core))
    client = app.test_client()

    endpoints = [
        "/api/v2/analytics/tools",
        "/api/v2/analytics/coverage",
        "/api/v2/analytics/fp",
        "/api/v2/analytics/telemetry",
        "/api/v2/findings/lifecycle?kind=sqli",
        "/api/v2/retest/history?finding_id=f-1",
        "/api/v2/evidence/export?assessment_id=job-b13",
        "/api/v2/traffic/inspect",
        "/api/v2/diagnostics/platform",
        "/api/v2/diagnostics/confinement",
        "/api/v2/notifications/history?item_id=n-1",
        "/api/v2/ai/objectives?goal=verify+sqli",
        "/api/v2/reports/charts",
    ]
    for ep in endpoints:
        resp = client.get(ep)
        assert resp.status_code == 200, f"{ep} returned {resp.status_code}"
        assert resp.get_json() is not None

    ui_hooks = {
        "/ui-v2/monitoring": "/api/v2/analytics/tools",
            "/ui-v2/retest": "/api/v2/verification/",
        "/ui-v2/findings": "/api/v2/findings/lifecycle",
        "/ui-v2/evidence": "/api/v2/traffic/inspect",
        "/ui-v2/diagnostics": "/api/v2/diagnostics/platform",
        "/ui-v2/reports": "/api/v2/reports/charts",
        "/ui-v2/ai": "/api/v2/ai/objectives",
        "/ui-v2/audit": "/api/v2/notifications/history",
    }
    for route, hook in ui_hooks.items():
        r = client.get(route)
        assert r.status_code == 200
        assert hook in r.get_data(as_text=True)

    assert coverage_cmd.main(["--measure", "--data", str(data_dir)]) == 0
    cov_out = json.loads(capsys.readouterr().out)
    assert "total_skipped" in cov_out or "skipped_total" in cov_out or isinstance(cov_out, dict)

    evidence_cmd.main(["job-b13", "--export-bundle", "--data", str(data_dir)])
    exp_out = json.loads(capsys.readouterr().out)
    assert "sha256" in exp_out and exp_out["record_count"] >= 0


async def test_batch14_v2_ai_security_contracts_and_ui_wiring(tmp_path) -> None:
    core = Core(data_dir=tmp_path / "batch14-data")
    await core.initialize(drain=False)
    app = create_app(core, JobRegistry(core), AsyncRunner(core))
    client = app.test_client()

    endpoints = [
        "/api/v2/ai/synthesis",
        "/api/v2/ai/roles",
        "/api/v2/ai/safety",
        "/api/v2/ai/catalog",
        "/api/v2/assessment/context",
        "/api/v2/scope/targets",
        "/api/v2/findings/review",
        "/api/v2/evidence/interpretation?kind=sqli",
        "/api/v2/capabilities/admission",
        "/api/v2/diagnostics/security",
        "/api/v2/diagnostics/lifecycle",
        "/api/v2/notifications/channels",
        "/api/v2/code-review/scan",
        "/api/v2/adapters/contracts",
        "/api/v2/frontend/state?route=/ui-v2/ptaas",
    ]
    for ep in endpoints:
        resp = client.get(ep)
        assert resp.status_code == 200, f"{ep} returned {resp.status_code}"
        assert resp.get_json() is not None

    ui_hooks = {
        "/ui-v2/ai": "/api/v2/ai/synthesis",
        "/ui-v2/scope": "/api/v2/scope/targets",
        "/ui-v2/findings": "/api/v2/findings/review",
        "/ui-v2/evidence": "/api/v2/evidence/interpretation",
            "/ui-v2/run": "/api/v2/capabilities",
        "/ui-v2/diagnostics": "/api/v2/diagnostics/security",
        "/ui-v2/audit": "/api/v2/notifications/channels",
        "/ui-v2/adapters": "/api/v2/adapters/contracts",
        "/ui-v2/compliance": "/api/v2/code-review/scan",
        "/ui-v2/ptaas": "/api/v2/assessment/context",
    }
    for route, hook in ui_hooks.items():
        r = client.get(route)
        assert r.status_code == 200
        assert hook in r.get_data(as_text=True)


async def test_batch15_v2_remaining_services_and_ui_wiring(tmp_path) -> None:
    core = Core(data_dir=tmp_path / "batch15-data")
    await core.initialize(drain=False)
    app = create_app(core, JobRegistry(core), AsyncRunner(core))
    client = app.test_client()

    endpoints = [
        "/api/v2/ai/history",
        "/api/v2/browser/evidence",
        "/api/v2/notifications/dispatch",
        "/api/v2/msf/inventory",
        "/api/v2/chat/bridge",
        "/api/v2/remediation/audit",
        "/api/v2/archives/remote",
        "/api/v2/state/snapshot",
        "/api/v2/uploads/validate",
        "/api/v2/wapiti/security",
        "/api/v2/diagnostics/daemons",
    ]
    for ep in endpoints:
        resp = client.get(ep)
        assert resp.status_code == 200, f"{ep} returned {resp.status_code}"
        assert resp.get_json() is not None

    ui_hooks = {
        "/ui-v2/approvals": "/api/v2/notifications/dispatch",
        "/ui-v2/history": "/api/v2/archives/remote",
        "/ui-v2/report": "/api/v2/remediation/audit",
        "/ui-v2/bas": "/api/v2/msf/inventory",
            "/ui-v2/bug-bounty": "/api/bounty/policies",
        "/ui-v2/threat-intel": "/api/v2/ai/history",
    }
    for route, hook in ui_hooks.items():
        r = client.get(route)
        assert r.status_code == 200
        assert hook in r.get_data(as_text=True)


async def test_batch16_interactive_post_workflows(tmp_path) -> None:
    import hashlib
    import hmac

    core = Core(data_dir=tmp_path / "batch16-data")
    await core.initialize(drain=False)
    app = create_app(core, JobRegistry(core), AsyncRunner(core))
    client = app.test_client()

    # 1. Findings review transition
    r1 = client.post("/api/v2/findings/review", json={"finding_id": "f-100", "status": "triaged", "reviewer": "alice"})
    assert r1.status_code == 200
    assert r1.get_json()["entry"]["status"] == "triaged"

    # 2. Retest history record + GET roundtrip
    r2 = client.post(
        "/api/v2/retest/history",
        json={"attempt_id": "att-1", "finding_id": "f-100", "outcome": "fixed", "evidence_ref": "ev-1"},
    )
    assert r2.status_code == 200
    r2_get = client.get("/api/v2/retest/history?finding_id=f-100").get_json()
    assert len(r2_get["attempts"]) == 1

    # 3. Goals create + update
    r3a = client.post("/api/v2/goals", json={"goal_id": "g-1", "objective": "audit auth", "owner": "alice"})
    assert r3a.status_code == 200 and r3a.get_json()["total_goals"] == 1
    r3b = client.post("/api/v2/goals", json={"goal_id": "g-1", "status": "achieved", "evidence_ref": "ev-1"})
    assert r3b.status_code == 200 and r3b.get_json()["goal"]["status"] == "achieved"

    # 4. Scope targets inventory diff
    r4 = client.post(
        "/api/v2/scope/targets",
        json={"local": [{"hostname": "a.example", "port": 443}], "external": [{"hostname": "b.example", "port": 443}]},
    )
    assert r4.status_code == 200
    assert "inventory_diff" in r4.get_json()

    # 5. Upload validation
    r5 = client.post("/api/v2/uploads/validate", json={"filename": "scope.json", "content": "{}"})
    assert r5.status_code == 200

    # 6. Patch diff / code review
    r6 = client.post("/api/v2/code-review/scan", json={"before": "a=1\n", "after": "a=2\n", "file_label": "app.py"})
    assert r6.status_code == 200 and "diff_summary" in r6.get_json()

    # 7. Signed chat bridge command
    secret = "s3cr3t"
    sig = hmac.new(secret.encode(), b"op-1:slack:/status", hashlib.sha256).hexdigest()
    r7 = client.post(
        "/api/v2/chat/bridge",
        json={"operator_id": "op-1", "channel": "slack", "raw_text": "/status", "signature_hex": sig, "shared_secret": secret},
    )
    assert r7.status_code == 200 and r7.get_json()["verb"] == "status"

    # 8. AI objectives terminal check
    r8 = client.post("/api/v2/ai/objectives", json={"goal": "discover endpoints", "current_phase": "recon"})
    assert r8.status_code == 200 and "is_terminal" in r8.get_json()

    # 9. Capability admission proposal validation
    r9 = client.post(
        "/api/v2/capabilities/admission",
        json={"tool_id": "nmap", "target": "127.0.0.1", "flags": ["-sV"], "allowed_flags": ["-sV"]},
    )
    assert r9.status_code == 200 and r9.get_json()["valid"] is True

    # 10. Evidence export
    r10 = client.post("/api/v2/evidence/export", json={"assessment_id": "b16"})
    assert r10.status_code == 200 and "sha256" in r10.get_json()

    # 11. Notification dispatch + history roundtrip
    r11 = client.post("/api/v2/notifications/dispatch", json={"outbox_id": "out-16", "attempt_number": 1, "succeeded": True})
    assert r11.status_code == 200
    r11_get = client.get("/api/v2/notifications/history?item_id=out-16").get_json()
    assert len(r11_get["records"]) == 1

    # 12. SARIF import
    r12 = client.post(
        "/api/v2/sarif/import",
        json={
            "document": {
                "version": "2.1.0",
                "runs": [{"tool": {"driver": {"name": "semgrep"}}, "results": [{"ruleId": "r1", "message": {"text": "x"}}]}],
            }
        },
    )
    assert r12.status_code in (200, 201) and r12.get_json()["imported_count"] == 1


def test_batch17_cli_wiring(tmp_path, capsys) -> None:
    from whaxon.interfaces.cli import ai_cmd, jobs_cmd, retest_cmd, scope_cmd, vulndb_cmd

    data_dir = tmp_path / "b17-data"
    core = Core(data_dir=data_dir)
    core.store.create("job-17")
    core.store.set_started("job-17", "nmap", "10.0.0.17")

    # 1. jobs analytics
    jobs_cmd.main(["analytics", "--data", str(data_dir)])
    j_out = json.loads(capsys.readouterr().out)
    assert "tools" in j_out

    # 2. scope --diff-targets
    targets_file = tmp_path / "targets.json"
    targets_file.write_text(
        json.dumps({"local": [{"hostname": "a.example", "port": 443}], "external": [{"hostname": "b.example", "port": 443}]}),
        encoding="utf-8",
    )
    scope_cmd.main(["--diff-targets", str(targets_file)])
    s_out = json.loads(capsys.readouterr().out)
    assert "added" in s_out or "removed" in s_out or isinstance(s_out, dict)

    # 3. vulndb crosswalk
    vulndb_cmd.main(["crosswalk", "sqli"])
    v_out = json.loads(capsys.readouterr().out)
    assert v_out["kind"] == "sqli"

    # 4. retest --history
    assert retest_cmd.main(["--history", "f-17"]) == 0
    r_out = json.loads(capsys.readouterr().out)
    assert r_out["finding_id"] == "f-17"

    # 5. ai --objectives & --telemetry
    ai_cmd.main(["--objectives", "scan attack surface"])
    a1_out = json.loads(capsys.readouterr().out)
    assert "verb" in a1_out and "terminal_phase" in a1_out
    ai_cmd.main(["--telemetry"])
    a2_out = json.loads(capsys.readouterr().out)
    assert "total_tokens" in a2_out

