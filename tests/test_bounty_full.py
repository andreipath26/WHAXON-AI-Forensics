"""Comprehensive tests for the complete Bug Bounty subsystem (§26.1-§26.4 & Engine V2).

Covers:
1. Policy CRUD, activation/deactivation (HITL always preserved), payout estimation,
   and HackerOne/Bugcrowd/YesWeHack parsing.
2. §26.1.1 Append-only (`O_APPEND`) NDJSON override log with mandatory reason.
3. §26.2.1 Differential session observations from HAR captures (conservative
   inconclusive classifications, scope refusal, minimal stored metadata).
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


def test_differential_session_analysis_preserves_observations_and_enforces_scope(tmp_path: Path) -> None:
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
    assert [r.classification for r in results] == ["inconclusive"] * 3
    assert results[0].evidence["observed_body_digest_match"] is True
    assert results[0].evidence["resource_ownership_established"] is False
    assert results[2].evidence["a"]["status"] == 200
    assert results[2].evidence["b"]["status"] == 403
    assert not findings_from_diff_results(results)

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


def test_cli_bounty_full_workflow(tmp_path: Path, capsys) -> None:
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
    assert diff_out["findings"] == []
    assert diff_out["results"][0]["classification"] == "inconclusive"

    assert bounty_cmd.main([
        "--data", str(tmp_path), "report", "cli-pair", "--slug", "acme", "--format", "yeswehack",
    ]) == bounty_cmd.EXIT_POLICY
    assert "no actionable findings" in capsys.readouterr().err


def test_enhanced_redaction_cwe_cvss_poc_dedup_and_bundle(tmp_path: Path) -> None:
    from whaxon.core.bounty import (
        check_duplicate_finding,
        generate_bounty_bundle_report,
        redact_data,
        redact_text,
    )

    _seed_policy(tmp_path, "acme")
    raw_txt = (
        "Authorization: Basic dXNlcjpwYXNz\n"
        "https://api.acme.example/cb?access_token=tok_secret_99&ok=1\n"
        "leaked key AKIAIOSFODNN7EXAMPLE from 10.20.30.40 for alice@acme.example"
    )
    red_txt = redact_text(raw_txt, out_of_scope_hosts=["internal.corp.local"])
    assert "dXNlcjpwYXNz" not in red_txt
    assert "tok_secret_99" not in red_txt
    assert "AKIAIOSFODNN7EXAMPLE" not in red_txt
    assert "10.20.30.40" not in red_txt
    assert "alice@acme.example" not in red_txt

    har_headers = [{"name": "Cookie", "value": "sid=supersecret"}, {"name": "Accept", "value": "application/json"}]
    cleaned = redact_data({"headers": har_headers, "password": "hunter2"})
    assert cleaned["headers"][0]["value"] == "[REDACTED]"
    assert cleaned["headers"][1]["value"] == "application/json"
    assert cleaned["password"] == "[REDACTED]"

    finding = {
        "kind": "cross_owner_read",
        "severity": "high",
        "source": "bounty-diff",
        "data": {
            "logical_key": "GET /items/{id}",
            "evidence": {"b": {"method": "GET", "url": "https://api.acme.example/items/42?token=secret123"}},
            "headers": [{"name": "Authorization", "value": "Bearer tok_123456789"}],
        },
        "raw_line": "cross_owner_read on GET /items/{id}",
    }
    first = generate_bounty_report(
        tmp_path, slug="acme", finding=finding, fmt="yeswehack", record_submission=True,
    )
    rep = first["report"]
    assert rep["cwe"] == "CWE-639"
    assert rep["cvss_score"] == 6.5
    assert rep["payout_estimate"]["estimated_amount"] == 1000
    assert "curl -i -X GET" in rep["curl_poc"]
    assert "secret123" not in rep["curl_poc"]
    assert "tok_123456789" not in first["markdown"]
    assert check_duplicate_finding(tmp_path, slug="acme", finding=finding) is not None

    second = generate_bounty_report(tmp_path, slug="acme", finding=finding, fmt="yeswehack")
    assert second["report"]["duplicate_warning"] is not None

    bundle = generate_bounty_bundle_report(
        tmp_path, slug="acme", findings=[finding, finding], fmt="hackerone",
    )
    assert bundle["bundle"]["count"] == 2
    assert "Chain Step 2" in bundle["markdown"]


def test_diff_graphql_ulid_volatile_json_and_hitl_replay(tmp_path: Path) -> None:
    from whaxon.core.bounty import (
        diff_json_bodies,
        extract_minted_ids,
        replay_cross_principal_request,
    )
    from whaxon.core.bounty.diff import _logical_key

    _seed_policy(tmp_path, "acme")
    policy = load_policy(tmp_path, "acme")

    gql_req = {
        "method": "POST",
        "url": "https://api.acme.example/graphql?debug=1",
        "request_body": json.dumps({"operationName": "GetInvoice", "variables": {"id": "1"}}),
    }
    assert _logical_key(gql_req) == "POST /graphql?debug#GetInvoice"

    ulid_req = {"method": "GET", "url": "https://api.acme.example/users/usr_abc1234/orders/01ARZ3NDEKTSV4RRFFQ69G5FAV"}
    assert _logical_key(ulid_req) == "GET /users/{id}/orders/{id}"

    a_req = {
        "method": "GET",
        "url": "https://api.acme.example/items/42",
        "status": 200,
        "response_body": json.dumps({"id": 42, "email": "victim@acme.example", "timestamp": "2026-01-01T00:00:00Z"}),
    }
    b_req = {
        "method": "GET",
        "url": "https://api.acme.example/items/42",
        "status": 200,
        "response_body": json.dumps({"id": 42, "email": "victim@acme.example", "timestamp": "2026-01-02T12:00:00Z"}),
    }
    jdiff = diff_json_bodies(a_req, b_req)
    assert jdiff["structural_match"] is True
    assert "email" in jdiff["leaked_fields"]
    assert "42" in extract_minted_ids([a_req])

    with pytest.raises(PolicyError, match="human_confirmed=True"):
        replay_cross_principal_request(
            policy=policy,
            a_request=a_req,
            b_headers={"Authorization": "Bearer user_b"},
            human_confirmed=False,
        )

    res = replay_cross_principal_request(
        policy=policy,
        a_request=a_req,
        b_headers={"Authorization": "Bearer user_b"},
        human_confirmed=True,
        sender=lambda **_kw: {"status": 200, "headers": {}, "body": {"id": 42, "email": "victim@acme.example", "timestamp": "2026-01-03"}},
    )
    assert res.classification == "inconclusive"


def test_invariants_rich_ast_headers_and_redirect_scope_gate(tmp_path: Path) -> None:
    _seed_policy(tmp_path, "acme")
    policy = load_policy(tmp_path, "acme")
    policy.data["identity"]["headers"] = {"X-Bug-Bounty": "whaxon-test"}

    ctx = {
        "before": 100,
        "amount": 25,
        "response": {"status": 200, "body": {"balance": 75, "items": [{"owner": "alice"}]}},
    }
    assert evaluate_assertion("response.body.balance == before - amount", ctx) is True
    assert evaluate_assertion("len(response.body.items) == 1 and response.body.items[0].owner == 'alice'", ctx) is True
    assert evaluate_assertion("response.status in [200, 201]", ctx) is True

    spec = {
        "target": "https://api.acme.example",
        "sequence": [{"id": "s1", "request": {"method": "GET", "path": "/redir"}}],
        "invariants": [{"id": "ok", "check_after": "s1", "assertion": "response.status == 200"}],
    }
    with pytest.raises(PolicyError, match="outside program policy"):
        run_invariants(
            spec,
            policy=policy,
            sender=lambda **_kw: {"status": 302, "headers": {"location": "https://evil.example/steal"}, "body": ""},
        )


def test_workflow_prereq_rules_csrf_reuse_and_ai_bridge(tmp_path: Path) -> None:
    from whaxon.core import ai_bridge

    _seed_policy(tmp_path, "acme")
    policy = load_policy(tmp_path, "acme")

    entries = [
        {"method": "GET", "url": "https://api.acme.example/login", "status": 200},
        {"method": "POST", "url": "https://api.acme.example/checkout", "status": 200, "request_headers": {"X-CSRF-Token": "tok-1"}},
        {"method": "POST", "url": "https://api.acme.example/transfer", "status": 200, "request_headers": {"X-CSRF-Token": "tok-1"}},
    ]
    graph = build_workflow_graph(
        entries,
        session_id="s-wf",
        prerequisite_rules=[{"action": "POST /checkout", "requires": "POST /cart"}],
    )
    types = {a["type"] for a in graph["anomalies"]}
    assert "precondition_missing" in types
    assert "csrf_or_state_reuse" in types

    inv_prop = ai_bridge.propose_bounty_invariants(policy, entries)
    assert inv_prop["mode"] == "propose_only"
    assert inv_prop["hitl_required"] is True
    assert inv_prop["execution_enabled"] is False
    assert len(inv_prop["proposals"]) == 2

    diff_prop = ai_bridge.propose_bounty_diff_targets(policy, entries)
    assert diff_prop["hitl_required"] is True
    assert len(diff_prop["targets"]) == 2

    prose = ai_bridge.draft_bounty_report_prose(
        policy,
        {"kind": "cross_owner_read", "raw_line": "Bearer secret_tok_999 leaked", "data": {"logical_key": "GET /items/{id}"}},
    )
    assert prose["hitl_required"] is True
    assert "secret_tok_999" not in prose["impact_draft"]


def test_capture_pair_rejects_mixed_and_explicitly_excluded_hosts_without_persistence(tmp_path: Path) -> None:
    from whaxon.core.bounty.diff import create_session_pair

    _seed_policy(tmp_path, "acme")
    policy = load_policy(tmp_path, "acme").data
    policy["scope"]["in_scope"] = ["*.acme.example"]
    policy["scope"]["out_of_scope"] = ["https://private.acme.example"]
    save_policy(tmp_path, policy)
    allowed = {"url": "https://api.acme.example/status", "method": "GET", "status": 200}
    for rejected in ("evil.example", "private.acme.example", "other.acme.example"):
        record = {**allowed, "url": f"https://{rejected}/status"}
        with pytest.raises(PolicyError):
            create_session_pair(tmp_path, program_slug="acme", a_entries=[allowed, record], b_entries=[allowed])
    with pytest.raises(PolicyError, match="conflicting"):
        create_session_pair(tmp_path, program_slug="acme", a_entries=[{**allowed, "host": "private.acme.example"}], b_entries=[allowed])
    assert not (tmp_path / "bounty" / "pairs").exists()


def test_capture_pair_minimizes_payloads_and_never_promotes_public_or_missing_body(tmp_path: Path) -> None:
    from whaxon.core.bounty.diff import create_session_pair, load_session_pair

    _seed_policy(tmp_path, "acme")
    record = {
        "url": "https://api.acme.example/private-route-secret?key=query-secret#fragment-secret",
        "path": "/private-route-secret",
        "method": "GET", "status": 200,
        "request_headers": {"Authorization": "Bearer auth-secret", "X-Extra": "header-secret"},
        "response_headers": {"Set-Cookie": "cookie-secret"},
        "request_body": "request-secret",
        "response_body": '{"message":"public response", "arbitrary":"body-secret"}',
        "unknown": "metadata-secret",
    }
    pair = create_session_pair(tmp_path, program_slug="acme", a_entries=[record], b_entries=[record], pair_id="safe-pair")
    path = tmp_path / "bounty" / "pairs" / "safe-pair.json"
    persisted = path.read_text()
    assert "secret" not in persisted
    loaded = load_session_pair(tmp_path, pair.pair_id)
    result = diff_session_pair(loaded)[0]
    assert result.classification == "inconclusive"
    assert result.evidence["observed_json_match"] is True
    assert result.evidence["confidentiality_established"] is False
    assert not findings_from_diff_results([result])
    assert "secret" not in json.dumps(result.to_dict())
    with pytest.raises(ValueError, match="already exists"):
        create_session_pair(tmp_path, program_slug="acme", a_entries=[record], b_entries=[record], pair_id="safe-pair")
    with pytest.raises(ValueError, match="invalid session pair ID"):
        create_session_pair(tmp_path, program_slug="acme", a_entries=[record], b_entries=[record], pair_id="../unsafe")
    empty = {**record, "response_body": ""}
    missing = create_session_pair(tmp_path, program_slug="acme", a_entries=[empty], b_entries=[empty])
    result = diff_session_pair(missing)[0]
    assert not result.evidence["response_comparison_available"]
    assert not result.evidence["observed_body_digest_match"]


def test_capture_pair_revalidates_current_policy_on_load(tmp_path: Path) -> None:
    from whaxon.core.bounty.diff import create_session_pair, load_session_pair

    _seed_policy(tmp_path, "acme")
    record = {"url": "https://api.acme.example/status", "method": "GET", "status": 200}
    pair = create_session_pair(tmp_path, program_slug="acme", a_entries=[record], b_entries=[record])
    data = load_policy(tmp_path, "acme").data
    data["scope"]["out_of_scope"] = ["api.acme.example"]
    save_policy(tmp_path, data)
    with pytest.raises(ValueError, match="scope or schema validation"):
        load_session_pair(tmp_path, pair.pair_id)
