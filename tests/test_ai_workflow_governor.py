from __future__ import annotations

from whaxon.ai.ai_workflow_governor import AIWorkflowGovernor


def test_ai_workflow_governor_persists_questions_and_keeps_advisories_non_authoritative(tmp_path) -> None:
    gov = AIWorkflowGovernor(tmp_path)
    objective = gov.objective("scan the attack surface")
    assert objective["verb"] == "scan"
    advisory = gov.triage_advisory(
        finding_id="f-1",
        evidence_refs=("ev-1",),
        rationale="evidence requires deterministic validation",
        confidence=0.8,
    )
    assert advisory.grants_authority is False
    question = gov.ask(
        question_id="q-1",
        mission_id="m-1",
        task_id="t-1",
        prompt="Confirm scope",
    )
    resumed = gov.answer(
        "q-1",
        mission_id="m-1",
        operator_id="operator",
        answer="confirmed",
    )
    assert question.status == "resumed"
    assert resumed.answer == "confirmed"
