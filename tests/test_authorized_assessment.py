from __future__ import annotations

import socket

import pytest

from whaxon.core.authorized_assessment import (
    AuthorizedAssessmentError,
    add_authorized_candidate,
    build_authorized_plan,
    discover_authorized_dns,
    plan_checks,
    record_check_result,
)
from whaxon.core.coverage_ledger import CoverageLedger


def test_domain_plan_resolves_only_authorized_domain(monkeypatch):
    plan = build_authorized_plan("a1", ["example.com"], authorization="engagement-1")

    def fake_resolver(host, *_args):
        assert host == "example.com"
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("192.0.2.10", 443))]

    discovered = discover_authorized_dns(plan, resolver=fake_resolver)
    assert discovered[0].resolved_ips == ("192.0.2.10",)
    assert plan.target_set.discovery_expanded is False


def test_discovery_candidate_requires_explicit_authorization():
    plan = build_authorized_plan("a1", ["example.com"], authorization="engagement-1")
    with pytest.raises(AuthorizedAssessmentError):
        add_authorized_candidate(plan, "api.example.com", authorization="")
    candidate = add_authorized_candidate(plan, "api.example.com", authorization="engagement-1")
    assert candidate.identity == "api.example.com"


def test_plan_accounts_for_unsupported_checks_and_records_results():
    plan = build_authorized_plan("a1", ["192.0.2.10"], authorization="engagement-1")
    checks = plan_checks(plan, [{"id": "web", "target_types": ["domain"]}, {"id": "nmap", "target_types": ["ip"]}])
    assert [(c.capability_id, c.status) for c in checks] == [("web", "unsupported"), ("nmap", "planned")]
    ledger = CoverageLedger()
    record_check_result(ledger, checks[0], outcome="tested_negative", reason="not applicable")
    assert ledger.completeness_summary()["by_outcome"] == {"unsupported": 1}
