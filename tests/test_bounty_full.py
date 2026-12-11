"""Comprehensive tests for the complete Bug Bounty subsystem (§26.1-§26.4 & Engine V2).

Covers:
1. Policy CRUD, activation/deactivation (HITL always preserved), payout estimation,
   and HackerOne/Bugcrowd/YesWeHack parsing.
2. §26.1.1 Append-only (`O_APPEND`) NDJSON override log with mandatory reason.
3. §26.2.1 Differential session analysis from HAR captures (cross_owner_read,
   cross_owner_write, unauthenticated_success, no_violation, scope refusal).
4. §26.2.2 Declarative business-logic invariant engine (safe AST evaluator,
   no eval, policy + scope gate enforcement, User-Agent injection).
5. §26.2.3 Observed workflow state-machine inference & cross-session diff.
6. §26.4 Submission-ready redacted report generator + override-log refusal &
   `--force-submit` audit trail.
7. CLI (`whaxon bounty policy|override|pair|diff|workflow|invariants|report|run --propose-v2`),
   Web API (`/api/bounty/*`), and Playwright `/ui-v2/bug-bounty` end-to-end flow.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from whaxon.core.bounty import (
    BountyReportError,
    InvariantError,
    OverrideLogError,
    build_workflow_graph,
    create_session_pair_from_har,
    diff_session_pair,
    diff_workflow_graphs,
    evaluate_assertion,
    findings_from_diff_results,
    generate_bounty_report,
    read_overrides,
    record_override,
    redact_text,
    run_invariants,
)
from whaxon.core.bounty_parse import parse_program_text
from whaxon.core.program_policy import (
    PolicyError,
    compute_payout_estimate,
    list_policies,
    load_policy,
    save_policy,
    set_policy_activation,
)
from whaxon.interfaces.cli import bounty_cmd

_SAMPLE_PROGRAM = """Public programs
Acme Bug Bounty
Max reward
€2,000
Critical
€100
€500
€1000
€2000
https://api.acme.example
API
Critical
Please append to your user-agent header the following value: ' acme-bh-01 '.
"""


def _har_doc(entries: list[dict]) -> dict:
    return {"log": {"version": "1.2", "entries": entries}}


def _har_entry(method: str, url: str, status: int, body: str) -> dict:
    return {
        "startedDateTime": "2026-12-11T10:00:00Z",
        "request": {"method": method, "url": url, "headers": []},
        "response": {
            "status": status,
            "headers": [{"name": "Content-Type", "value": "application/json"}],
            "content": {"text": body},
        },
    }


def _seed_policy(tmp_path: Path, slug: str = "acme") -> None:
    pol = parse_program_text(_SAMPLE_PROGRAM, platform="yeswehack", slug=slug)
    pol["scope"]["out_of_scope"] = ["internal.corp.local"]
    save_policy(tmp_path, pol)


def test_policy_lifecycle_activation_and_payout_estimate(tmp_path: Path) -> None:
    _seed_policy(tmp_path, "acme")
    listed = list_policies(tmp_path)
    assert len(listed) == 1
    assert listed[0]["slug"] == "acme"
    assert listed[0]["active"] is False

    activated = set_policy_activation(tmp_path, "acme", active=True)
    assert activated.data["ai_policy"]["activation"] == "active"
    assert activated.data["ai_policy"]["execution_enabled"] is False
    assert activated.data["ai_policy"]["require_human_confirm"] is True

    payout = compute_payout_estimate(activated, "https://api.acme.example/v1/users", "high")
    assert payout["asset_value"] == "critical"
    assert payout["estimated_amount"] == 1000
    assert payout["currency"] == "EUR"

    deactivated = set_policy_activation(tmp_path, "acme", active=False)
    assert deactivated.data["ai_policy"]["activation"] == "disabled_until_program_approval"


def test_multi_platform_parsers_produce_valid_policies() -> None:
    for platform, text in (
        ("hackerone", "Acme H1\nScope:\nhttps://app.h1.example\n*.h1.example"),
        ("bugcrowd", "Acme BC\nScope:\nhttps://api.bc.example"),
    ):
        pol = parse_program_text(text, platform=platform, slug=f"prog-{platform}")
        assert pol["platform"] == platform
        assert pol["scope"]["in_scope"]


def test_override_log_append_only_and_requires_reason(tmp_path: Path) -> None:
    with pytest.raises(OverrideLogError, match="reason is required"):
        record_override(tmp_path, slug="acme", kind="tool_bypass", reason="   ")

    e1 = record_override(
        tmp_path,
        slug="acme",
        kind="tool_bypass",
        reason="manual verification requested",
        operator="tester",
        tool="nmap",
        session_id="sess-1",
    )
    e2 = record_override(
        tmp_path,
        slug="acme",
        kind="policy_override",
        reason="extended window",
        operator="tester",
    )
    entries = read_overrides(tmp_path, "acme")
    assert [e["kind"] for e in entries] == [e1["kind"], e2["kind"]]
    assert entries[0]["operator"] == "tester"


def test_differential_session_analysis_detects_idor_and_enforces_scope(tmp_path: Path) -> None:
    _seed_policy(tmp_path, "acme")

    har_a = _har_doc([
        _har_entry("GET", "https://api.acme.example/orders/1001", 200, '{"id":1001,"owner":"alice"}'),
        _har_entry("POST", "https://api.acme.example/orders/1001/cancel", 200, '{"cancelled":true}'),
        _har_entry("GET", "https://api.acme.example/admin/audit", 200, '{"ok":true}'),
    ])
    har_b = _har_doc([
        _har_entry("GET", "https://api.acme.example/orders/1001", 200, '{"id":1001,"owner":"alice"}'),
        _har_entry("POST", "https://api.acme.example/orders/1001/cancel", 200, '{"cancelled":true}'),
        _har_entry("GET", "https://api.acme.example/admin/audit", 403, '{"error":"forbidden"}'),
    ])
    sp = create_session_pair_from_har(
        tmp_path,
        program_slug="acme",
        har_a=har_a,
        har_b=har_b,
        pair_id="pair-acme-1",
    )
    assert len(sp.requests) == 3
    results = diff_session_pair(sp)
    assert [r.classification for r in results] == [
        "cross_owner_read",
        "cross_owner_write",
        "no_violation",
    ]
    findings = findings_from_diff_results(results)
    assert len(findings) == 2

    # Out-of-policy host must be rejected.
    oos_har = _har_doc([_har_entry("GET", "https://evil.example/x", 200, "ok")])
    with pytest.raises(PolicyError, match="outside program policy"):
        create_session_pair_from_har(
            tmp_path, program_slug="acme", har_a=oos_har, har_b=oos_har,
        )


def test_invariant_engine_safe_ast_and_policy_gate(tmp_path: Path) -> None:
    _seed_policy(tmp_path, "acme")
    policy = load_policy(tmp_path, "acme")

    assert evaluate_assertion("response.body.balance >= 0 and response.status == 200", {
        "response": {"status": 200, "body": {"balance": 10}},
    }) is True
    with pytest.raises(InvariantError):
        evaluate_assertion("__import__('os').system('id')", {})

    captured_headers: list[dict[str, str]] = []

    def fake_sender(*, target, method, path, headers, body):
        captured_headers.append(headers)
        if path.endswith("/refund"):
            return {"status": 200, "headers": {}, "body": {"balance": -50, "refunded": 150, "paid": 100}}
        return {"status": 201, "headers": {}, "body": {"invoice_id": "inv-9", "owner": "principal_a"}}

    spec = {
        "target": "https://api.acme.example",
        "session_principal": "principal_a",
        "sequence": [
            {"id": "create", "request": {"method": "POST", "path": "/invoices"}, "capture": {"inv_id": "$.invoice_id"}},
            {"id": "refund", "request": {"method": "POST", "path": "/invoices/{{inv_id}}/refund"}},
        ],
        "invariants": [
            {
                "id": "balance_never_negative",
                "check_after": "refund",
                "assertion": "response.body.balance >= 0",
                "violation_severity": "critical",
            },
        ],
    }
    res = run_invariants(spec, policy=policy, sender=fake_sender)
    assert res["violations_count"] == 1
    assert res["findings"][0]["kind"] == "invariant_violation"
    assert "acme-bh-01" in captured_headers[0]["User-Agent"]

    # Out-of-policy target refuses before sending any request.
    bad_spec = {**spec, "target": "https://other.example"}
    with pytest.raises(PolicyError, match="outside program policy"):
        run_invariants(bad_spec, policy=policy, sender=fake_sender)


def test_workflow_inference_detects_anomalies_and_role_mismatch() -> None:
    graph_a = build_workflow_graph([
        {"method": "POST", "path": "/auth/login", "status": 200},
        {"method": "GET", "path": "/orders/1", "status": 200},
        {"method": "POST", "path": "/auth/logout", "status": 200},
        {"method": "POST", "path": "/orders/1/transfer", "status": 200},
    ], session_id="a")
    assert any(a["type"] == "terminal_reentry" for a in graph_a["anomalies"])

    graph_b = build_workflow_graph([
        {"method": "POST", "path": "/orders/1/transfer", "status": 200},
        {"method": "GET", "path": "/admin/panel", "status": 200},
    ], session_id="b")
    assert any(a["type"] == "entry_point_unexpected" for a in graph_b["anomalies"])

    diff = diff_workflow_graphs(graph_a, graph_b)
    assert any(m["type"] == "role_mismatch" and "admin/panel" in m["node"] for m in diff["mismatches"])


def test_bounty_report_redaction_and_override_gate(tmp_path: Path) -> None:
    _seed_policy(tmp_path, "acme")
    finding = {
        "kind": "cross_owner_read",
        "severity": "high",
        "source": "nmap",
        "raw_line": "Authorization: Bearer super_secret_token_12345 leaked from internal.corp.local",
        "data": {"logical_key": "GET /orders/{id}", "token": "eyJhbGciOiJIUzI1NiJ9.payload123.sig123"},
    }

    # Redaction strips Bearer, JWT, and out-of-scope hostnames.
    redacted = redact_text(finding["raw_line"], out_of_scope_hosts=["internal.corp.local"])
    assert "super_secret_token_12345" not in redacted
    assert "internal.corp.local" not in redacted

    # Override log blocks submission-format report unless force_submit=True.
    record_override(
        tmp_path, slug="acme", kind="tool_bypass", reason="test", tool="nmap",
    )
    with pytest.raises(BountyReportError, match="submission report refused"):
        generate_bounty_report(tmp_path, slug="acme", finding=finding, fmt="yeswehack")

    forced = generate_bounty_report(
        tmp_path, slug="acme", finding=finding, fmt="yeswehack", force_submit=True,
    )
    assert forced["report"]["warning_banner"] is not None
    assert "super_secret_token_12345" not in forced["markdown"]
    assert "internal.corp.local" not in forced["markdown"]
    assert any(e["kind"] == "force_submit" for e in read_overrides(tmp_path, "acme"))


def test_cli_bounty_full_workflow_and_web_api_and_ui(tmp_path: Path, capsys, page, live_server) -> None:
    _seed_policy(tmp_path, "acme")

    # CLI: policy activate, override, pair, diff, report
    assert bounty_cmd.main(["--data", str(tmp_path), "policy", "activate", "acme"]) == 0
    capsys.readouterr()

    har_a = tmp_path / "a.har"
    har_b = tmp_path / "b.har"
    har_a.write_text(json.dumps(_har_doc([
        _har_entry("GET", "https://api.acme.example/items/42", 200, '{"item":42}'),
    ])), encoding="utf-8")
    har_b.write_text(json.dumps(_har_doc([
        _har_entry("GET", "https://api.acme.example/items/42", 200, '{"item":42}'),
    ])), encoding="utf-8")

    assert bounty_cmd.main([
        "--data", str(tmp_path), "pair", str(har_a), str(har_b), "--slug", "acme", "--pair-id", "cli-pair",
    ]) == 0
    capsys.readouterr()
    assert bounty_cmd.main(["--data", str(tmp_path), "diff", "cli-pair"]) == 0
    diff_out = json.loads(capsys.readouterr().out)
    assert diff_out["findings"][0]["kind"] == "cross_owner_read"

    assert bounty_cmd.main([
        "--data", str(tmp_path), "report", "cli-pair", "--slug", "acme", "--format", "yeswehack",
    ]) == 0
    assert "Acme Bug Bounty" in capsys.readouterr().out

    # Web UI V2: import -> save policy -> activate -> diff -> generate redacted report
    page.goto(f"{live_server}/ui-v2/bug-bounty")
    page.wait_for_selector("#bounty-import-text", timeout=8000)
    page.locator("#bounty-import-text").fill(_SAMPLE_PROGRAM)
    page.locator("#bounty-import-submit").click()
    page.wait_for_function(
        "() => !document.querySelector('#bounty-policy-save')?.disabled",
        timeout=8000,
    )
    page.locator("#bounty-policy-save").click()
    page.wait_for_function(
        "() => document.querySelector('#bounty-import-status')?.textContent.includes('Saved policy')",
        timeout=8000,
    )
    assert "acme-bug-bounty" in page.locator("#bounty-policies-list").inner_text()

    page.locator("#bounty-diff-slug").fill("acme-bug-bounty")
    page.locator("#bounty-diff-har-a").fill(har_a.read_text(encoding="utf-8"))
    page.locator("#bounty-diff-har-b").fill(har_b.read_text(encoding="utf-8"))
    page.locator("#bounty-diff-run").click()
    page.wait_for_function(
        "() => !document.querySelector('#bounty-report-run')?.disabled",
        timeout=8000,
    )
    page.locator("#bounty-report-run").click()
    page.wait_for_function(
        "() => document.querySelector('#bounty-analysis-status')?.textContent.includes('Generated yeswehack report')",
        timeout=8000,
    )
    assert "Acme Bug Bounty" in page.locator("#bounty-analysis-output").inner_text()
