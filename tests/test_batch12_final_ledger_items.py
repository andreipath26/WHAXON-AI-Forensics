"""Tests for Batch 12: A109, A173, A174, A190, A264, A269, A272, A274."""
from __future__ import annotations

import pytest

from whaxon.ai.agent_accounting import HierarchicalBudgetLedger
from whaxon.ai.conversation_store import ConversationStore
from whaxon.ai.conversation_workspace import build_ai_conversation_workspace
from whaxon.ai.execution_viz import build_execution_visualization
from whaxon.ai.operator_intervention import OperatorInterventionLog
from whaxon.ai.provider_health import (
    ProviderHealthMonitor,
    ProviderQuota,
    ProviderQuotaExceededError,
)
from whaxon.ai.workflow_questions import WorkflowQuestionQueue
from whaxon.core.archive_journal import ArchiveTransactionJournal
from whaxon.core.browser_evidence import package_browser_evidence
from whaxon.core.browser_workspace import BrowserWorkspaceManager
from whaxon.core.coverage_ledger import CoverageEntry, CoverageLedger
from whaxon.core.coverage_measurement import measure_assessment_coverage
from whaxon.core.finding_traffic_links import FindingTrafficLinkStore
from whaxon.core.traffic_inspector import build_traffic_inspection_view
from whaxon.core.traffic_store import TrafficStore
from whaxon.interfaces.web.frontend_state import build_frontend_state_envelope


def test_traffic_inspector_ai_workspace_exec_viz_and_frontend_state(tmp_path) -> None:
    tstore = TrafficStore(tmp_path / "traffic.db")
    rec = tstore.capture(
        assessment_id="a1",
        method="GET",
        url="https://app.test/api",
        status_code=200,
        req_headers={"Authorization": "Bearer secret"},
        resp_body=b'{"ok":true}',
    )
    links = FindingTrafficLinkStore(tmp_path / "links.db")
    links.link(finding_id="f1", traffic_record_id=rec.record_id)
    tview = build_traffic_inspection_view(rec, links=links, finding_id="f1")
    assert tview["req_headers"]["Authorization"] == "[REDACTED]"
    assert len(tview["linked_traffic"]) == 1

    cstore = ConversationStore(tmp_path / "convo.db")
    cstore.append(session_id="s1", role="user", content="check /api")
    qq = WorkflowQuestionQueue()
    qq.ask(question_id="q1", mission_id="m1", task_id="t1", prompt="Confirm scope?")
    ilog = OperatorInterventionLog()
    ilog.add_note(operator_id="op1", mission_id="m1", note="Stay read-only")
    ws = build_ai_conversation_workspace(
        session_id="s1",
        mission_id="m1",
        conversations=cstore,
        questions=qq,
        interventions=ilog,
    )
    assert ws["ai_grants_authority"] is False
    assert len(ws["pending_questions"]) == 1
    assert len(ws["operator_notes"]) == 1

    ledger = HierarchicalBudgetLedger(mission_max_tokens=1000, mission_max_usd=1.0)
    ledger.record_step("planner", tokens_in=100, tokens_out=50, usd_cost=0.01)
    viz = build_execution_visualization(
        mission_id="m1",
        phase="recon",
        steps=[{"step_id": "s1", "action": "nmap", "status": "done"}],
        budget_ledger=ledger,
    )
    assert viz["nodes"][0]["id"] == "s1"

    env = build_frontend_state_envelope(route="/ui-v2/ai", state="ready", data=ws)
    assert env["state"] == "ready"


def test_quality_suites_a264_a269_a272_a274(tmp_path) -> None:
    # A264: Coverage completeness
    cov = CoverageLedger()
    cov.record(CoverageEntry("h1", "nmap", "tested_positive", evidence_ref="ev-1"))
    cov.record(CoverageEntry("h1", "sqli", "tested_negative", evidence_ref="ev-2"))
    cov.record(CoverageEntry("h2", "nikto", "blocked_by_scope", reason="out of scope"))
    m = measure_assessment_coverage(cov)
    assert m["completeness_ratio"] == round(2 / 3, 4)

    # A269: Provider failure & quota
    mon = ProviderHealthMonitor(failure_threshold=1, cooldown_seconds=30.0)
    mon.set_quota("openai", ProviderQuota(max_tokens=10, max_usd=0.01))
    mon.record_success("openai", tokens_in=8, tokens_out=5, usd_cost=0.005)
    with pytest.raises(ProviderQuotaExceededError):
        mon.check_quota("openai")

    # A272: Archive interruption recovery
    stage = tmp_path / "interrupted_stage"
    stage.mkdir()
    (stage / "partial.tar").write_bytes(b"incomplete")
    journal = ArchiveTransactionJournal(tmp_path / "journal.db")
    tx = journal.begin(assessment_id="a1", operation="restore", staging_dir=stage, initial_status="restoring")
    assert journal.recover_interrupted() == [tx]
    assert not stage.exists()

    # A274: Integrated browser workspace + evidence packaging
    bm = BrowserWorkspaceManager(tmp_path / "browser")
    sess = bm.create_session(assessment_id="a1", allowed_origins=("https://lab.example.com",))
    bm.record_navigation(sess.session_id, url="https://lab.example.com/login", status_code=200)
    ev = package_browser_evidence(
        session_id=sess.session_id,
        url="https://lab.example.com/login",
        dom_html="<form></form>",
        screenshot_bytes=b"png-bytes",
    )
    assert len(ev.package_sha256) == 64
