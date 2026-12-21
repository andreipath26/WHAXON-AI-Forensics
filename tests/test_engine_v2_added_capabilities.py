"""Tests for newly added Engine V2 capabilities: CLI scanners, standalone recon,
CMDI/open-port/TLS verifiers, and bounded MSF/SMB session providers."""
from __future__ import annotations

import asyncio
import json
import re
import socket
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer
from types import SimpleNamespace
from urllib.parse import parse_qs, urlsplit

import pytest

from whaxon.core import Core
from whaxon.core.findings import Finding
from whaxon.core.provider_execution import provider_supports_result_only_recovery
from whaxon.core.web_recon_checks_v2 import (
    COOKIES_CAPABILITY_ID,
    TECH_CAPABILITY_ID,
    WAF_CAPABILITY_ID,
    _collect_mode_findings,
    _decode_findings,
)
from whaxon.core.workflow import WorkflowPlan, WorkflowTask
from whaxon.core.workflow_proposals import (
    propose_finding_verification_plan,
    propose_passive_cookies_recon_plan,
    propose_passive_tech_recon_plan,
    propose_passive_waf_recon_plan,
)


def _write_loopback_scope(
    core: Core,
    *,
    extra_in_scope: list[str] | None = None,
    out_of_scope: list[str] | None = None,
) -> None:
    in_scope = ["127.0.0.1", "127.0.0.1", "example.test", *(extra_in_scope or [])]
    core.scope.path.write_text(
        json.dumps({
            "engagement": "v2-added-capabilities-test",
            "enabled": True,
            "in_scope": in_scope,
            "out_of_scope": out_of_scope if out_of_scope is not None else ["out-of-scope.test"],
            "notes": "controlled unit test scope",
        }),
        encoding="utf-8",
    )
    core.scope.load()


def _bound_plan(core: Core, *, plan_id: str, capability_id: str, target: str, inputs: dict | None = None):
    if core.store.get_mission(plan_id) is None:
        core.create_mission(plan_id, f"Test {capability_id}")
    manifest = core.providers.manifest_for(capability_id)
    task = WorkflowTask(
        id="task-1",
        capability_id=capability_id,
        target=target,
        inputs=inputs or {},
        permissions=manifest.permissions,
        impact=manifest.impact,
        timeout_s=min(60.0, manifest.timeout_s),
    )
    plan = WorkflowPlan(
        mission_id=plan_id,
        tasks=(task,),
        metadata={
            "provider_bindings": {
                task.id: {
                    "provider_id": manifest.provider_id,
                    "provider_version": manifest.provider_version,
                    "manifest_fingerprint": manifest.fingerprint,
                }
            }
        },
    )
    core.save_workflow_plan(plan_id, plan)
    core.grant_workflow_approval(
        plan_id, task.id, f"approval-{plan_id}", "ci-operator",
        expires_at=time.time() + 120,
    )
    return task


async def _run_plan(core: Core, plan_id: str) -> tuple[dict, dict]:
    scheduler = core.workflow_scheduler(plan_id=plan_id)
    summary = await scheduler.run(plan_id, max_tasks=1, max_concurrency=1)
    evidence = core.workflow_evidence(plan_id)
    return summary, evidence


async def _seed_v2_source_finding(
    core: Core, *, plan_id: str, capability_id: str, tool_id: str, target: str, finding: Finding,
) -> str:
    """Persist a sealed V2 source finding through the real scheduler attempt seal path."""
    core.create_mission(plan_id, f"Seed {capability_id}")
    manifest = core.providers.manifest_for(capability_id)
    task = WorkflowTask(
        id="scan",
        capability_id=capability_id,
        target=target,
        permissions=manifest.permissions,
        impact=manifest.impact,
    )
    core.save_workflow_plan(
        plan_id,
        WorkflowPlan(
            mission_id=plan_id,
            tasks=(task,),
            metadata={
                "provider_bindings": {
                    task.id: {
                        "provider_id": manifest.provider_id,
                        "provider_version": manifest.provider_version,
                        "manifest_fingerprint": manifest.fingerprint,
                    }
                }
            },
        ),
    )
    source_job = ""

    async def fake_scan(dispatched_task):
        nonlocal source_job
        source_job = dispatched_task._attempt_id
        core.store.create(source_job)
        assert core.store.set_started(source_job, tool_id, target)
        core.store.mark_engine_v2_execution_job(source_job, manifest)
        core.store.append_line(source_job, "stdout", finding.raw_line)
        core.store.append_finding(source_job, finding, 0)
        assert core.store.set_finished(source_job, 0, 0.05)
        assert core.store.seal_engine_v2_provider_result(source_job)
        return {
            "job_id": source_job,
            "tool_id": tool_id,
            "target": target,
            "exit_code": 0,
            "provider_id": manifest.provider_id,
            "provider_version": manifest.provider_version,
            "manifest_fingerprint": manifest.fingerprint,
        }

    scheduler = core.workflow_scheduler(
        plan_id=plan_id, authorize=lambda _t: True, dispatch=fake_scan,
    )
    res = await scheduler.run(plan_id, max_tasks=1, max_concurrency=1)
    assert res["tasks"] == [{"id": "scan", "status": "succeeded"}]
    assert core.workflow_evidence(plan_id)["all_evidence_integrity_verified"] is True
    return source_job


def test_new_cli_scanners_registered_and_portfolio_audit_updated(tmp_path):
    core = Core(tmp_path)
    for cap_id in (
        "tool.whatweb", "web.technologies.fingerprint",
        "tool.netexec", "network.smb.enumerate",
        "tool.commix", "web.command_injection.assess",
    ):
        manifest = core.providers.manifest_for(cap_id)
        assert manifest.capability_id == cap_id
        assert manifest.scope_mode == "pinned_network"

    assert provider_supports_result_only_recovery("tool.whatweb") is True
    assert provider_supports_result_only_recovery("web.technologies.fingerprint") is True
    assert provider_supports_result_only_recovery("tool.netexec") is True
    assert provider_supports_result_only_recovery("network.smb.enumerate") is True
    # Commix probes command injection and must remain manual-reconciliation-only.
    assert provider_supports_result_only_recovery("tool.commix") is False
    assert provider_supports_result_only_recovery("web.command_injection.assess") is False

    netexec = core.catalog.get("netexec")
    assert netexec is not None and "--port 445" in netexec.args

    audit = core.capability_portfolio_audit()
    assert audit["summary"]["bound"] == 19
    assert audit["summary"]["not_admitted"] == 2
    rows_by_id = {row["tool_id"]: row for row in audit["rows"]}
    assert rows_by_id["whatweb"]["state"] == "bound"
    assert rows_by_id["netexec"]["state"] == "bound"
    assert rows_by_id["commix"]["state"] == "bound"
    assert core.providers.manifest_for("network.packet.inject").provider_id == "whaxon.nemesis"


def test_standalone_web_recon_tech_cookies_waf_collectors_and_proposals(tmp_path):
    core = Core(tmp_path)
    _write_loopback_scope(core)
    core.create_mission("m-recon", "standalone web recon checks")

    for cap_id in (TECH_CAPABILITY_ID, COOKIES_CAPABILITY_ID, WAF_CAPABILITY_ID):
        manifest = core.providers.manifest_for(cap_id)
        assert manifest.scope_mode == "pinned_network"
        assert provider_supports_result_only_recovery(cap_id) is True

    headers = [
        ("Server", "nginx/1.24.0"),
        ("X-Powered-By", "PHP/8.2.1"),
        ("CF-Ray", "123456-IAD"),
        ("Set-Cookie", "sid=abc123; Path=/"),
    ]
    tech_findings = _collect_mode_findings("tech", "example.test", "example.test", headers)
    assert any(f.kind == "tech_detected" and f.data["product"] == "nginx" for f in tech_findings)
    assert any(f.kind == "open_port" and f.data["port"] == 443 for f in tech_findings)
    decoded_tech = _decode_findings("tech", [f.to_dict() for f in tech_findings], "example.test")
    assert len(decoded_tech) == len(tech_findings)

    cookie_findings = _collect_mode_findings("cookies", "example.test", "example.test", headers)
    assert {f.data["missing"] for f in cookie_findings} == {"secure", "httponly", "samesite"}
    decoded_cookies = _decode_findings("cookies", [f.to_dict() for f in cookie_findings], "example.test")
    assert len(decoded_cookies) == 3

    waf_findings = _collect_mode_findings("waf", "example.test", "example.test", headers)
    assert any(f.kind == "waf_detected" and f.data["waf"] == "cloudflare" for f in waf_findings)
    decoded_waf = _decode_findings("waf", [f.to_dict() for f in waf_findings], "example.test")
    assert len(decoded_waf) == len(waf_findings)

    for fn, expected_cap in (
        (propose_passive_tech_recon_plan, TECH_CAPABILITY_ID),
        (propose_passive_cookies_recon_plan, COOKIES_CAPABILITY_ID),
        (propose_passive_waf_recon_plan, WAF_CAPABILITY_ID),
    ):
        proposed = fn(core, mission_id="m-recon", plan_id=f"plan-{expected_cap}", target="example.test")
        assert proposed["status"] == "proposed", proposed
        assert proposed["capability_id"] == expected_cap
        assert proposed["approval_granted"] is False
        assert proposed["execution_submitted"] is False

        blocked = fn(core, mission_id="m-recon", plan_id=f"plan-oob-{expected_cap}", target="out-of-scope.test")
        assert blocked["status"] == "blocked"


def test_v2_cmdi_verify_and_retest_end_to_end(tmp_path):
    class _CmdiHandler(BaseHTTPRequestHandler):
        vulnerable = True

        def do_GET(self):
            q = parse_qs(urlsplit(self.path).query)
            val = q.get("ip", [""])[0]
            body = b"ok"
            if type(self).vulnerable and "whaxon_cmdi_" in val:
                m = re.search(r"whaxon_cmdi_\$\(printf ([0-9a-f]{8})\)", val)
                if m:
                    body = f"whaxon_cmdi_{m.group(1)}".encode()
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *_args):
            pass

    server = HTTPServer(("127.0.0.1", 0), _CmdiHandler)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        async def exercise():
            core = Core(tmp_path)
            await core.initialize(drain=False)
            _write_loopback_scope(core)
            target_url = f"http://127.0.0.1:{port}/ping?ip=127.0.0.1"
            source_job_id = await _seed_v2_source_finding(
                core,
                plan_id="seed-cmdi",
                capability_id="tool.commix",
                tool_id="commix",
                target=target_url,
                finding=Finding(
                    kind="command_injection",
                    severity="critical",
                    source="commix",
                    data={"parameter": "ip"},
                    raw_line="GET parameter 'ip' is vulnerable to command injection",
                    request_context={"method": "GET", "url": target_url, "parameter": "ip"},
                ),
            )
            core.create_mission("m-cmdi", "verify cmdi")
            proposal = propose_finding_verification_plan(
                core, mission_id="m-cmdi", plan_id="p-cmdi-prop",
                source_job_id=source_job_id, finding_seq=0, mode="verify",
            )
            assert proposal["status"] == "proposed", proposal
            assert proposal["capability_id"] == "tool.verify_cmdi"

            _bound_plan(
                core, plan_id="verify-cmdi", capability_id="tool.verify_cmdi",
                target=target_url, inputs={"source_job_id": source_job_id, "finding_seq": 0},
            )
            summary, evidence = await _run_plan(core, "verify-cmdi")
            assert summary["tasks"] == [{"id": "task-1", "status": "succeeded"}], summary
            assert evidence["all_evidence_integrity_verified"] is True
            verify_job_id = evidence["attempts"][0]["job_id"]
            verify_findings = core.store.get_findings(verify_job_id)
            assert verify_findings[0]["verification_status"] == "verified"

            retest_proposal = propose_finding_verification_plan(
                core, mission_id="m-cmdi", plan_id="p-cmdi-retest-prop",
                source_job_id=verify_job_id, finding_seq=0, mode="retest",
            )
            assert retest_proposal["status"] == "proposed", retest_proposal
            assert retest_proposal["capability_id"] == "tool.retest_cmdi"

            _bound_plan(
                core, plan_id="retest-cmdi", capability_id="tool.retest_cmdi",
                target=target_url, inputs={"source_job_id": verify_job_id, "finding_seq": 0},
            )
            retest_summary, retest_ev = await _run_plan(core, "retest-cmdi")
            assert retest_summary["tasks"] == [{"id": "task-1", "status": "succeeded"}], retest_summary
            retest_job_id = retest_ev["attempts"][0]["job_id"]
            assert core.store.get_findings(retest_job_id)[0]["verification_status"] == "still_vulnerable"

            assert provider_supports_result_only_recovery("tool.verify_cmdi") is False
            assert provider_supports_result_only_recovery("tool.retest_cmdi") is False

        asyncio.run(exercise())
    finally:
        server.shutdown()
        server.server_close()


def test_v2_open_port_verify_and_retest_with_ip_literal(tmp_path):
    listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    listener.bind(("127.0.0.1", 0))
    listener.listen(5)
    open_port = listener.getsockname()[1]
    try:
        async def exercise():
            core = Core(tmp_path)
            await core.initialize(drain=False)
            _write_loopback_scope(core)
            source_job_id = await _seed_v2_source_finding(
                core,
                plan_id="seed-port",
                capability_id="tool.nmap",
                tool_id="nmap",
                target="127.0.0.1",
                finding=Finding(
                    kind="open_port",
                    severity="info",
                    source="nmap",
                    data={"port": open_port, "protocol": "tcp", "state": "open", "service": "http"},
                    raw_line=f"{open_port}/tcp open http",
                ),
            )
            core.create_mission("m-port", "verify open port")
            prop = propose_finding_verification_plan(
                core, mission_id="m-port", plan_id="p-port-prop",
                source_job_id=source_job_id, finding_seq=0, mode="verify",
            )
            assert prop["status"] == "proposed", prop
            assert prop["capability_id"] == "tool.verify_open_port"

            _bound_plan(
                core, plan_id="verify-port", capability_id="tool.verify_open_port",
                target="127.0.0.1", inputs={"source_job_id": source_job_id, "finding_seq": 0},
            )
            summary, evidence = await _run_plan(core, "verify-port")
            assert summary["tasks"] == [{"id": "task-1", "status": "succeeded"}], summary
            verify_job_id = evidence["attempts"][0]["job_id"]
            assert core.store.get_findings(verify_job_id)[0]["verification_status"] == "verified"

            _bound_plan(
                core, plan_id="retest-port", capability_id="tool.retest_open_port",
                target="127.0.0.1", inputs={"source_job_id": verify_job_id, "finding_seq": 0},
            )
            retest_summary, retest_ev = await _run_plan(core, "retest-port")
            assert retest_summary["tasks"] == [{"id": "task-1", "status": "succeeded"}], retest_summary
            retest_job_id = retest_ev["attempts"][0]["job_id"]
            assert core.store.get_findings(retest_job_id)[0]["verification_status"] == "still_vulnerable"

        asyncio.run(exercise())
    finally:
        listener.close()


def test_v2_tls_observation_verifier_registration_and_contract(tmp_path):
    async def exercise():
        core = Core(tmp_path)
        await core.initialize(drain=False)
        _write_loopback_scope(core)
        for cap_id in ("tool.verify_tls_observation", "tool.retest_tls_observation"):
            manifest = core.providers.manifest_for(cap_id)
            assert manifest.target_types == ("ip", "url")
            assert provider_supports_result_only_recovery(cap_id) is False

        source_job_id = await _seed_v2_source_finding(
            core,
            plan_id="seed-tls",
            capability_id="tool.nmap",
            tool_id="nmap",
            target="127.0.0.1",
            finding=Finding(
                kind="ssl_cert_invalid",
                severity="medium",
                source="recon:ssl",
                data={"host": "127.0.0.1", "port": 8443},
                raw_line="TLS certificate invalid on 127.0.0.1:8443",
            ),
        )
        core.create_mission("m-tls", "verify tls")
        prop = propose_finding_verification_plan(
            core, mission_id="m-tls", plan_id="p-tls-prop",
            source_job_id=source_job_id, finding_seq=0, mode="verify",
        )
        assert prop["status"] == "proposed", prop
        assert prop["capability_id"] == "tool.verify_tls_observation"

    asyncio.run(exercise())


def test_v2_msf_session_capabilities_enforce_scope_peer_type_and_seal(tmp_path):
    async def exercise():
        core = Core(tmp_path)
        await core.initialize(drain=False)
        _write_loopback_scope(core)

        calls: list[tuple[str, str]] = []

        class _FakeMsf:
            config = SimpleNamespace(host="127.0.0.1")

            def is_up(self):
                return True

            def sessions(self):
                return {
                    "7": {"type": "meterpreter", "target_host": "127.0.0.1"},
                    "8": {"type": "shell", "target_host": "127.0.0.1"},
                    "9": {"type": "meterpreter", "target_host": "198.51.100.99"},
                }

            def session_exec(self, sid, cmd, timeout=30.0):
                calls.append((sid, cmd))
                if cmd == "sysinfo":
                    return "Computer        : LAB01\nOS              : Linux 5.15\n"
                if cmd == "getuid":
                    return "Server username: root\n"
                return ""

        core.msf = _FakeMsf()
        for prov in core.providers._providers:
            if getattr(prov, "PROVIDER_ID", "") == "whaxon.session.msf":
                prov.msf = core.msf

        _bound_plan(
            core, plan_id="msf-sysinfo-ok", capability_id="session.msf.sysinfo",
            target="127.0.0.1", inputs={"session_id": "7"},
        )
        summary, evidence = await _run_plan(core, "msf-sysinfo-ok")
        assert summary["tasks"] == [{"id": "task-1", "status": "succeeded"}], summary
        assert calls == [("7", "sysinfo")]
        assert evidence["all_evidence_integrity_verified"] is True
        job_id = evidence["attempts"][0]["job_id"]
        assert any(f["kind"] == "sysinfo" for f in core.store.get_findings(job_id))

        # Shell session must be rejected by meterpreter-only sysinfo.
        _bound_plan(
            core, plan_id="msf-wrong-type", capability_id="session.msf.sysinfo",
            target="127.0.0.1", inputs={"session_id": "8"},
        )
        wrong_type, _ = await _run_plan(core, "msf-wrong-type")
        assert wrong_type["tasks"][0]["status"] in {"failed", "uncertain"}
        assert calls == [("7", "sysinfo")]

        # Mismatched live peer host must be rejected.
        _bound_plan(
            core, plan_id="msf-wrong-peer", capability_id="session.msf.getuid",
            target="127.0.0.1", inputs={"session_id": "9"},
        )
        wrong_peer, _ = await _run_plan(core, "msf-wrong-peer")
        assert wrong_peer["tasks"][0]["status"] in {"failed", "uncertain"}
        assert calls == [("7", "sysinfo")]

        for cap_id in ("session.msf.sysinfo", "session.msf.getuid", "session.msf.hashdump"):
            assert provider_supports_result_only_recovery(cap_id) is False

    asyncio.run(exercise())


def test_v2_smb_session_capabilities_validate_inputs_and_seal(tmp_path, monkeypatch):
    async def exercise():
        core = Core(tmp_path)
        await core.initialize(drain=False)
        _write_loopback_scope(core)
        monkeypatch.setenv("WHAXON_SMB_PASS", "test-password")
        monkeypatch.setattr("whaxon.core.session_v2.shutil.which", lambda name: "/usr/bin/impacket-smbclient")

        seen: list[tuple[str, str]] = []

        async def _fake_smb(session_id: str, command: str, timeout_s: float, *, network_lease=None, job_id="") -> str:
            seen.append((session_id, command))
            if command == "shares":
                return "Sharename       Type      Comment\nADMIN$          Disk      Remote Admin\npublic          Disk      Public\n"
            return "-rw-r--r-- 1 root root 42 report.txt\n"

        monkeypatch.setattr(core.runner, "_run_smb_session", _fake_smb)

        _bound_plan(
            core, plan_id="smb-shares-ok", capability_id="session.smb.shares",
            target="127.0.0.1", inputs={"username": "analyst", "port": 445},
        )
        shares_summary, shares_ev = await _run_plan(core, "smb-shares-ok")
        assert shares_summary["tasks"] == [{"id": "task-1", "status": "succeeded"}], shares_summary
        assert seen[-1] == ("smb:analyst@127.0.0.1:445", "shares")
        shares_job = shares_ev["attempts"][0]["job_id"]
        assert any(f["kind"] == "smb_share" and f["data"]["name"] == "public" for f in core.store.get_findings(shares_job))
        assert shares_ev["all_evidence_integrity_verified"] is True

        _bound_plan(
            core, plan_id="smb-list-ok", capability_id="session.smb.list",
            target="127.0.0.1", inputs={"username": "analyst", "share": "public"},
        )
        list_summary, list_ev = await _run_plan(core, "smb-list-ok")
        assert list_summary["tasks"] == [{"id": "task-1", "status": "succeeded"}], list_summary
        assert seen[-1] == ("smb:analyst@127.0.0.1", "use public\nls")
        list_job = list_ev["attempts"][0]["job_id"]
        assert any(f["kind"] == "smb_entry" for f in core.store.get_findings(list_job))

        # Command injection attempt in share name must be rejected at resolve_task.
        from whaxon.core.capabilities import CapabilityUnavailable

        manifest = core.providers.manifest_for("session.smb.list")
        with pytest.raises((CapabilityUnavailable, ValueError)):
            core.providers.resolve_task(
                WorkflowTask(
                    id="bad",
                    capability_id="session.smb.list",
                    target="127.0.0.1",
                    inputs={"username": "analyst", "share": "public;id"},
                    permissions=manifest.permissions,
                    impact=manifest.impact,
                )
            )
        assert provider_supports_result_only_recovery("session.smb.shares") is False
        assert provider_supports_result_only_recovery("session.smb.list") is False

    asyncio.run(exercise())

def test_v2_command_session_persists_failure_before_provider_returns(tmp_path, monkeypatch):
    """A provider crash after dispatch still leaves a durable failed job."""
    async def exercise():
        key_file = tmp_path / "sensitive-vault.key"
        key_file.write_bytes(b"k" * 32)
        key_file.chmod(0o600)
        monkeypatch.setenv("WHAXON_SENSITIVE_VAULT_KEY_FILE", str(key_file))
        core = Core(tmp_path)
        await core.initialize(drain=False)
        _write_loopback_scope(core)
        monkeypatch.setattr("whaxon.core.session_v2.shutil.which", lambda name: "/usr/bin/ssh")

        async def _crash(**_kwargs):
            raise TimeoutError("remote client disconnected")

        monkeypatch.setattr(core.runner, "run_in_session", _crash)
        _bound_plan(
            core,
            plan_id="ssh-provider-crash",
            capability_id="session.ssh.command",
            target="127.0.0.1",
            inputs={"username": "analyst", "command": "id"},
        )
        summary, evidence = await _run_plan(core, "ssh-provider-crash")
        assert summary["tasks"][0]["status"] in {"failed", "uncertain"}
        attempt = evidence["attempts"][0]
        job = core.store.get(attempt["attempt_id"])
        assert job["status"] == "failed"
        assert "remote client disconnected" in (job.get("error") or "")

    asyncio.run(exercise())
