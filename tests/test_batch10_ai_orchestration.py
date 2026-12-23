"""Tests for Batch 10 items 1-6: planner context, synthesis, briefing, conversation, digest, intervention."""
from __future__ import annotations

from whaxon.ai.assessment_synthesis import synthesize_assessment_summary
from whaxon.ai.context_digest import generate_context_digest
from whaxon.ai.conversation_store import ConversationStore
from whaxon.ai.operator_intervention import OperatorInterventionLog
from whaxon.ai.planner_context import PlannerContextStore
from whaxon.ai.task_briefing import build_task_briefing
from whaxon.core.findings import Finding


def test_planner_context_conversation_digest_and_briefing(tmp_path) -> None:
    pstore = PlannerContextStore(tmp_path / "planner.db")
    pstore.save_checkpoint(mission_id="m-1", phase="enumeration", step=3, decisions=[{"action": "run_tool"}])
    loaded = pstore.load_checkpoint("m-1")
    assert loaded is not None
    assert loaded["phase"] == "enumeration"

    cstore = ConversationStore(tmp_path / "convo.db")
    cstore.append(session_id="s-1", role="user", content="check 10.0.0.5")
    cstore.append(session_id="s-1", role="assistant", content="proposing nmap")
    assert len(cstore.recent_turns("s-1")) == 2

    dig = generate_context_digest(mission_id="m-1", phase="enumeration", step=3, evidence_count=2, finding_count=1)
    assert len(dig["digest_sha256"]) == 64

    brief = build_task_briefing(
        task_id="t-1",
        objective="Enumerate HTTP",
        target="10.0.0.5",
        allowed_tools=["httpx"],
        prior_observations=["80/tcp open"],
    )
    assert brief["grants_authority"] is False

    synth = synthesize_assessment_summary(
        assessment_id="a-1",
        verified_findings=[Finding(kind="sqli", severity="high", source="sqlmap", data={})],
        candidate_count=2,
        coverage_summary={"executed": 1},
    )
    assert synth["verified_finding_count"] == 1
    assert synth["unverified_candidate_count"] == 2

    log = OperatorInterventionLog()
    note = log.add_note(operator_id="op-1", mission_id="m-1", note="Focus on /api")
    assert note.bypasses_approval is False
    assert len(log.for_mission("m-1")) == 1
