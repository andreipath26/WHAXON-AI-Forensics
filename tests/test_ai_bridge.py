"""Integration tests for the core<->ai bridge."""
from __future__ import annotations

import asyncio
from pathlib import Path

import pytest

from whaxon.ai import ExecutorLimits, NullProvider
from whaxon.ai.actions import Action
from whaxon.ai.provider import Provider
from whaxon.core import Core
from whaxon.core.ai_bridge import build_executor


@pytest.fixture
def core(tmp_path: Path) -> Core:
    data = tmp_path / "data"
    data.mkdir()
    (data / "tools.json").write_text(
        "{\"tools\":[{\"id\":\"echo\",\"name\":\"Echo\","
        "\"category\":\"test\",\"binary\":\"/bin/echo\","
        "\"args\":\"{target}\"}]}"
    )
    return Core(data_dir=data)


def test_bridge_runs_null_provider_end_to_end(core: Core) -> None:
    ex = build_executor(core, provider=NullProvider())
    history = asyncio.run(ex.run("anything", job_id_prefix="aitest"))
    assert len(history) == 1
    assert history[0].action.kind == "stop"
    assert history[0].ok is True


def test_bridge_rejects_out_of_scope_before_runner(core: Core) -> None:
    calls: list[tuple] = []

    async def spy(*a, **kw):
        calls.append((a, kw))
        return "never"

    core.runner.run_tool = spy  # type: ignore[assignment]

    class OneShot(Provider):
        name = "one-shot"
        def plan_step(self, goal, history, catalog, scope_summary, step, max_steps, phase="recon", prior_runs=None):
            if step == 1:
                return Action.run_tool("echo", "8.8.8.8", rationale="t",
                                       confidence=0.9, ai_source="one-shot")
            return Action.stop("done", ai_source="one-shot")

    ex = build_executor(core, provider=OneShot(),
                        limits=ExecutorLimits(max_steps=3))
    history = asyncio.run(ex.run("scan something"))
    assert history[0].ok is False
    assert "out of scope" in history[0].error
    assert calls == []


def test_bridge_rejects_unknown_tool_before_runner(core: Core) -> None:
    calls: list[tuple] = []

    async def spy(*a, **kw):
        calls.append((a, kw))
        return "never"

    core.runner.run_tool = spy  # type: ignore[assignment]

    class OneShot(Provider):
        name = "one-shot"
        def plan_step(self, goal, history, catalog, scope_summary, step, max_steps, phase="recon", prior_runs=None):
            if step == 1:
                return Action.run_tool("ghost", "127.0.0.1", rationale="t",
                                       confidence=0.9, ai_source="one-shot")
            return Action.stop("done", ai_source="one-shot")

    ex = build_executor(core, provider=OneShot(),
                        limits=ExecutorLimits(max_steps=3))
    history = asyncio.run(ex.run("scan something"))
    assert history[0].ok is False
    assert "not in catalog" in history[0].error
    assert calls == []

def test_bridge_honours_rules_env(monkeypatch) -> None:
    from whaxon.ai.providers.rules import RulesProvider
    from whaxon.core.ai_bridge import build_executor
    monkeypatch.setenv("WHAXON_AI_ENABLED", "true")
    monkeypatch.setenv("WHAXON_AI_PROVIDER", "rules")
    import tempfile
    from pathlib import Path as _P
    with tempfile.TemporaryDirectory() as td:
        d = _P(td) / "data"
        d.mkdir()
        (d / "tools.json").write_text("{\"tools\":[]}")
        core = Core(data_dir=d)
        ex = build_executor(core)
        assert isinstance(ex.agent.provider, RulesProvider)
        assert ex.agent.provider.name == "rules"


def test_bridge_unknown_provider_falls_back(monkeypatch) -> None:
    from whaxon.ai.provider import NullProvider
    from whaxon.core.ai_bridge import build_executor
    monkeypatch.setenv("WHAXON_AI_ENABLED", "true")
    monkeypatch.setenv("WHAXON_AI_PROVIDER", "gpt-9000")
    import tempfile
    from pathlib import Path as _P
    with tempfile.TemporaryDirectory() as td:
        d = _P(td) / "data"
        d.mkdir()
        (d / "tools.json").write_text("{\"tools\":[]}")
        core = Core(data_dir=d)
        ex = build_executor(core)
        assert isinstance(ex.agent.provider, NullProvider)


def test_ai_plan_persists_a_typed_inference_trace(core: Core, monkeypatch) -> None:
    from types import SimpleNamespace

    from whaxon.ai import Action as ProposedAction
    from whaxon.ai import Provider as BaseProvider
    from whaxon.core.ai_bridge import propose_v2_workflow_plan
    from whaxon.core.capabilities import CapabilityManifest
    from whaxon.core.providers import SEMANTIC_OPERATION_IDS

    capability_id = SEMANTIC_OPERATION_IDS.get("nmap", "tool.nmap")

    class OneShot(BaseProvider):
        name = "trace-fixture"

        def plan_step(self, *args, **kwargs):
            return ProposedAction.run_tool(
                "nmap", "192.0.2.10", rationale="Inventory the authorized lab.",
                confidence=0.8, ai_source="trace-fixture",
            )

    observed_context = {}

    class OneShotAgent:
        def __init__(self, provider):
            self.provider = provider

        def audit(self, _goal):
            return {"feasible": True}

        def next_action(self, **kwargs):
            observed_context.update(kwargs)
            return self.provider.plan_step(**kwargs)

    manifest = CapabilityManifest(
        capability_id, "trace-fixture", "1", ("local_process",),
        impact="moderate", input_schema={
            "type": "object", "properties": {}, "required": [],
            "additionalProperties": False,
        },
    )

    class Providers:
        def manifest_for(self, _capability_id):
            return manifest

        def resolve_task(self, _task, *, require_installed=False):
            assert require_installed is True
            return SimpleNamespace(manifest=manifest)

    core.create_mission("trace-mission", "authorized lab")
    core.scope.check = lambda _target: SimpleNamespace(allowed=True, reason="")
    core.providers = Providers()
    core.capability_inventory = lambda: [{
        "capability_id": capability_id, "provider_id": manifest.provider_id,
        "selected_for_execution": True, "installed": True, "executable": True,
    }]
    core.catalog.list = lambda: [SimpleNamespace(
        id="nmap", name="Nmap", category="network",
    )]
    monkeypatch.setattr("whaxon.ai.Agent", OneShotAgent)

    reviewed_lesson = {
        "lesson_id": "lesson-1", "revision_id": "a" * 64,
        "outcome": "positive", "statement": "Reviewed observation for this asset.",
        "confidence_score": 0.9, "matched_capability_ids": [capability_id],
        "source_refs": [{
            "record_type": "finding", "record_id": "finding-1",
            "record_digest": "b" * 64,
        }],
        "statement_truncated": False, "source_refs_truncated": False,
    }
    core.assessment_store.planning_lessons_for_mission = (
        lambda _mission, _principal, _target, _capabilities: [reviewed_lesson]
    )
    result = propose_v2_workflow_plan(
        core, mission_id="trace-mission", plan_id="trace-plan",
        goal="Inventory my authorized lab", target="192.0.2.10",
        provider=OneShot(),
        principal_id="owner",
    )
    assert result["status"] == "proposed", result
    assert observed_context["scope_summary"]["reviewed_lessons"] == [reviewed_lesson]
    assert observed_context["scope_summary"]["reviewed_lessons_policy"].endswith(
        "never grants authorization"
    )
    trace = result["proposal_trace"]
    assert trace["schema_version"] == "whaxon.ai-proposal.v1"
    assert trace["inference"]["rationale"] == "Inventory the authorized lab."
    assert trace["source_record_refs"] == reviewed_lesson["source_refs"]
    assert trace["observations"] == []
    assert trace["uncertainty"] == [
        "Cited source records are context; the proposed action is still an inference."
    ]
    import json
    saved_trace = json.loads(json.dumps(result["plan"]["metadata"]["ai_proposal"]))
    assert saved_trace == trace
    assert result["approval_granted"] is False
    assert result["execution_submitted"] is False


def test_bridge_session_peer_lookup_binds_msf_session_to_verified_host(
    core: Core, monkeypatch,
) -> None:
    monkeypatch.setattr(core.msf, "is_up", lambda: True)
    monkeypatch.setattr(
        core.msf, "sessions",
        lambda: {
            "7": {"target_host": "192.0.2.10"},
            "8": {"target_host": "192.0.2.11"},
            "9": {"target_host": ""},
        },
    )
    executor = build_executor(core, target_lock="192.0.2.10")
    assert executor.session_check("msf:7") is True
    assert executor.session_target_lookup("msf:7") == "192.0.2.10"
    assert executor.session_target_lookup("8") == "192.0.2.11"
    assert executor.session_target_lookup("9") is None
    assert executor.session_check("msf:missing") is False
    assert executor.session_target_lookup("msf:missing") is None


def test_v2_ai_session_service_canonicalizes_namespaced_msf_id(
    core: Core, monkeypatch,
) -> None:
    from whaxon.core.ai_bridge import _V2AIExecutionService

    captured = []
    monkeypatch.setattr(
        core.msf, "sessions",
        lambda: {"7": {"target_host": "192.0.2.10"}},
    )

    def capture_plan(*args, **kwargs):
        captured.append(kwargs)
        return {"status": "blocked", "reason": "captured before persistence"}

    monkeypatch.setattr(
        "whaxon.core.workflow_proposals.propose_capability_workflow_plan",
        capture_plan,
    )
    action = Action.propose_session_tool("msf_sysinfo", "msf:7")
    result = asyncio.run(_V2AIExecutionService(core, "test-mission").submit_action(
        action, goal="inspect session", job_id_prefix="ai", step=1,
        phase="post-access",
    ))
    assert result.ok is False
    assert len(captured) == 1
    assert captured[0]["capability_id"] == "session.msf.sysinfo"
    assert captured[0]["inputs"]["session_id"] == "7"
    assert captured[0]["target"] == "192.0.2.10"


def test_v2_ai_session_service_rejects_dynamic_args_even_when_called_directly(
    core: Core, monkeypatch,
) -> None:
    from whaxon.core.ai_bridge import _V2AIExecutionService

    calls = []
    monkeypatch.setattr(core.msf, "sessions", lambda: calls.append("sessions"))
    action = Action.propose_session_tool(
        "msf_sysinfo", "msf:7", extra_args="--target 203.0.113.99",
    )
    result = asyncio.run(_V2AIExecutionService(core, "test-mission").submit_action(
        action, goal="inspect session", job_id_prefix="ai", step=1,
        phase="post-access",
    ))
    assert result.ok is False
    assert "typed inputs" in result.error
    assert calls == []


def test_v2_ai_session_service_denies_mismatched_tool_and_capability(
    core: Core, monkeypatch,
) -> None:
    from whaxon.core.ai_bridge import _V2AIExecutionService

    called = []
    monkeypatch.setattr(core.msf, "sessions", lambda: called.append("sessions"))
    action = Action(
        kind="run_tool", tool_id="msf_sysinfo",
        capability_id="session.msf.hashdump", session_id="msf:7",
    )
    result = asyncio.run(_V2AIExecutionService(core, "test-mission").submit_action(
        action, goal="inspect session", job_id_prefix="ai", step=1,
        phase="post-access",
    ))
    assert result.ok is False
    assert "identities do not match" in result.error
    assert called == []


def test_v2_ai_session_service_denies_conflicting_session_input(
    core: Core, monkeypatch,
) -> None:
    from whaxon.core.ai_bridge import _V2AIExecutionService

    intercepted = []
    monkeypatch.setattr(
        core.msf, "sessions",
        lambda: {"7": {"target_host": "192.0.2.10"}},
    )
    monkeypatch.setattr(
        "whaxon.core.workflow_proposals.propose_capability_workflow_plan",
        lambda *a, **k: intercepted.append(k),
    )
    action = Action(
        kind="run_tool", tool_id="msf_sysinfo",
        session_id="msf:7", inputs={"session_id": "8"},
    )
    result = asyncio.run(_V2AIExecutionService(core, "test-mission").submit_action(
        action, goal="inspect session", job_id_prefix="ai", step=1,
        phase="post-access",
    ))
    assert result.ok is False
    assert "identity conflicts" in result.error
    assert intercepted == []


def test_v2_ai_session_service_denies_untyped_session_inputs(
    core: Core, monkeypatch,
) -> None:
    from whaxon.core.ai_bridge import _V2AIExecutionService

    intercepted = []
    monkeypatch.setattr(
        core.msf, "sessions",
        lambda: {"7": {"target_host": "192.0.2.10"}},
    )
    monkeypatch.setattr(
        "whaxon.core.workflow_proposals.propose_capability_workflow_plan",
        lambda *a, **k: intercepted.append(k),
    )
    action = Action(
        kind="run_tool", tool_id="msf_sysinfo",
        session_id="msf:7", inputs=["unexpected"],
    )
    result = asyncio.run(_V2AIExecutionService(core, "test-mission").submit_action(
        action, goal="inspect session", job_id_prefix="ai", step=1,
        phase="post-access",
    ))
    assert result.ok is False
    assert "JSON object" in result.error
    assert intercepted == []


def test_v2_ai_ssh_proposal_uses_live_durable_session_peer_and_native_schema(
    core: Core, monkeypatch,
) -> None:
    from whaxon.core.ai_bridge import _V2AIExecutionService

    session_id = "ssh:alice@192.0.2.10"
    monkeypatch.setattr(core.store, "get_session", lambda sid: {
        "id": session_id,
        "host": "192.0.2.10",
        "transport": "ssh",
        "status": "open",
        "identity_confidence": "strong",
        "durable_identity": "whaxon-session:ssh:verified",
    } if sid == session_id else None)
    proposals = []

    def capture_plan(*a, **k):
        proposals.append(k)
        return {"status": "blocked", "reason": "captured before persistence"}

    monkeypatch.setattr(
        "whaxon.core.workflow_proposals.propose_capability_workflow_plan",
        capture_plan,
    )
    action = Action.propose_session_capability(
        "session.ssh.identity", session_id, inputs={"username": "alice"},
    )
    result = asyncio.run(_V2AIExecutionService(core, "test-mission").submit_action(
        action, goal="inspect SSH session", job_id_prefix="ai", step=1,
        phase="enumeration",
    ))
    assert result.ok is False
    assert len(proposals) == 1
    assert proposals[0]["target"] == "192.0.2.10"
    assert proposals[0]["inputs"] == {"username": "alice"}
    assert proposals[0]["capability_id"] == "session.ssh.identity"


@pytest.mark.parametrize("record", [
    None,
    {"status": "closed", "transport": "ssh", "host": "192.0.2.10",
     "identity_confidence": "strong", "durable_identity": "id"},
    {"status": "open", "transport": "wmi", "host": "192.0.2.10",
     "identity_confidence": "strong", "durable_identity": "id"},
    {"status": "open", "transport": "ssh", "host": "192.0.2.10",
     "identity_confidence": "weak", "durable_identity": "id"},
])
def test_v2_ai_non_msf_session_requires_open_strong_matching_identity(
    core: Core, monkeypatch, record,
) -> None:
    from whaxon.core.ai_bridge import _V2AIExecutionService

    calls = []
    monkeypatch.setattr(core.store, "get_session", lambda _sid: record)
    monkeypatch.setattr(
        "whaxon.core.workflow_proposals.propose_capability_workflow_plan",
        lambda *a, **k: calls.append(k),
    )
    action = Action.propose_session_capability(
        "session.ssh.identity", "ssh:alice@192.0.2.10",
        inputs={"username": "alice"},
    )
    result = asyncio.run(_V2AIExecutionService(core, "test-mission").submit_action(
        action, goal="inspect SSH session", job_id_prefix="ai", step=1,
        phase="enumeration",
    ))
    assert result.ok is False
    assert "verified live peer" in result.error
    assert calls == []


def test_v2_ai_session_transport_capability_mismatch_is_rejected(
    core: Core, monkeypatch,
) -> None:
    from whaxon.core.ai_bridge import _V2AIExecutionService

    monkeypatch.setattr(core.store, "get_session", lambda _sid: {
        "status": "open", "transport": "ssh", "host": "192.0.2.10",
        "identity_confidence": "strong", "durable_identity": "id",
    })
    action = Action.propose_session_capability(
        "session.wmi.identity", "ssh:alice@192.0.2.10",
        inputs={"username": "alice", "rpc_port_min": 49152, "rpc_port_max": 49153},
    )
    result = asyncio.run(_V2AIExecutionService(core, "test-mission").submit_action(
        action, goal="inspect session", job_id_prefix="ai", step=1,
        phase="enumeration",
    ))
    assert result.ok is False
    assert "transport conflicts" in result.error


def test_bridge_admits_only_verified_ssh_session_identity(
    core: Core, monkeypatch,
) -> None:
    sid = "ssh:alice@192.0.2.10"
    monkeypatch.setattr(core.store, "get_session", lambda _sid: {
        "status": "open", "transport": "ssh", "host": "192.0.2.10",
        "identity_confidence": "strong", "durable_identity": "id",
    } if _sid == sid else None)
    executor = build_executor(core, target_lock="192.0.2.10")
    assert executor.session_check(sid) is True
    assert executor.session_target_lookup(sid) == "192.0.2.10"
    assert executor.session_check("ssh:bob@192.0.2.11") is False


@pytest.mark.parametrize("action", [
    Action(kind="ask_human", rationale="not a workflow proposal"),
    Action(kind="run_tool", capability_id="session.ssh.identity",
           session_id="ssh:alice@192.0.2.10", inputs=["not-object"]),
    Action(kind="run_tool", tool_id="msf_sysinfo",
           session_id="msf:7", target="203.0.113.99"),
])
def test_v2_ai_service_rejects_malformed_direct_caller_before_lookups(
    core: Core, monkeypatch, action,
) -> None:
    from whaxon.core.ai_bridge import _V2AIExecutionService

    called = []
    monkeypatch.setattr(core.msf, "sessions", lambda: called.append("msf"))
    monkeypatch.setattr(core.store, "get_session", lambda _sid: called.append("store"))
    result = asyncio.run(_V2AIExecutionService(core, "test-mission").submit_action(
        action, goal="inspect session", job_id_prefix="ai", step=1,
        phase="enumeration",
    ))
    assert result.ok is False
    assert called == []


@pytest.mark.parametrize("action, expected", [
    (
        Action(kind="run_tool", tool_id="echo",
               capability_id="tool.nmap", target="192.0.2.10"),
        "cannot combine tool and capability identities",
    ),
    (
        Action(kind="run_tool", capability_id="tool.nmap",
               target=["192.0.2.10"]),
        "target must be normalized",
    ),
    (
        Action(kind="run_tool", tool_id=" echo", target="192.0.2.10"),
        "identifiers must be normalized",
    ),
    (
        Action(kind="run_tool", tool_id="echo", target="192.0.2.10 ",
               inputs={}),
        "target must be normalized",
    ),
])
def test_v2_ai_core_service_direct_non_session_callers_fail_closed(
    core: Core, action, expected,
) -> None:
    from whaxon.core.ai_bridge import _V2AIExecutionService

    result = asyncio.run(_V2AIExecutionService(core, "test-mission").submit_action(
        action, goal="inspect approved host", job_id_prefix="ai", step=1,
        phase="recon",
    ))
    assert result.ok is False
    assert expected in result.error


@pytest.mark.parametrize("inputs, expected", [
    ({"payload": "x" * 70000}, "64 KiB"),
    ({"threshold": float("nan")}, "finite JSON"),
    ({"unsupported": object()}, "finite JSON"),
])
def test_v2_core_ai_rejects_unbounded_or_unserializable_payloads(
    core: Core, inputs, expected,
) -> None:
    from whaxon.core.ai_bridge import _V2AIExecutionService

    action = Action.propose_capability(
        "network.services.discover", "192.0.2.10", inputs=inputs,
    )
    result = asyncio.run(_V2AIExecutionService(core, "test-mission").submit_action(
        action, goal="inspect approved host", job_id_prefix="ai", step=1,
        phase="recon",
    ))
    assert result.ok is False
    assert expected in result.error
