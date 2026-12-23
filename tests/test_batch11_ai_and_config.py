"""Tests for Batch 11 items 1-4: shared worker context, workflow questions, provider config, structured cmd."""
from __future__ import annotations

import pytest

from whaxon.ai.provider_config import ProviderConfig, ProviderConfigStore
from whaxon.ai.shared_memory import SharedWorkerMemory
from whaxon.ai.shared_worker_context import build_shared_worker_context
from whaxon.ai.workflow_questions import WorkflowQuestionError, WorkflowQuestionQueue
from whaxon.core.command_policy import CommandPolicyError
from whaxon.core.structured_command_validator import validate_structured_tool_proposal


def test_shared_worker_context_questions_config_and_structured_cmd() -> None:
    mem = SharedWorkerMemory()
    mem.put(assessment_id="a1", worker_id="w1", key="waf", value="cloudflare")
    ctx = build_shared_worker_context(mem, assessment_id="a1", worker_id="w2")
    assert ctx["grants_authority"] is False
    assert ctx["shared_facts"][0]["value"] == "cloudflare"

    qq = WorkflowQuestionQueue()
    qq.ask(question_id="q1", mission_id="m1", task_id="t1", prompt="Proceed to port 8443?")
    with pytest.raises(WorkflowQuestionError, match="cross-mission"):
        qq.answer_and_resume("q1", mission_id="m2", operator_id="op1", answer="yes")
    resumed = qq.answer_and_resume("q1", mission_id="m1", operator_id="op1", answer="yes")
    assert resumed.status == "resumed"

    cfg_store = ProviderConfigStore()
    cfg_store.set(ProviderConfig(provider="anthropic", model="claude-3-5-sonnet", api_key="sk-secret"))
    safe = cfg_store.export_safe()
    assert safe["anthropic"]["api_key_configured"] is True
    assert "sk-secret" not in str(safe)

    argv = validate_structured_tool_proposal(
        tool_id="nmap",
        target="10.0.0.5",
        flags=("-sV",),
        allowed_flags=frozenset({"-sV", "-Pn"}),
        catalog={"nmap": {"id": "nmap"}},
    )
    assert argv == ["nmap", "-sV", "10.0.0.5"]
    with pytest.raises(CommandPolicyError, match="allowlist"):
        validate_structured_tool_proposal(
            tool_id="nmap",
            target="10.0.0.5",
            flags=("--script=exploit",),
            allowed_flags=frozenset({"-sV"}),
            catalog={"nmap": {"id": "nmap"}},
        )
