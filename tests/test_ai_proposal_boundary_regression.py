"""Regression coverage for deterministic proposal and V2 executor boundaries."""

from __future__ import annotations

import asyncio

from whaxon.ai import Agent, Executor
from whaxon.ai.actions import Action, ActionResult
from whaxon.ai.providers.rules import RulesProvider


class RecordingSubmissionService:
    def __init__(self) -> None:
        self.submitted: list[Action] = []

    async def submit_action(self, action, *, goal, job_id_prefix, step, phase):
        self.submitted.append(action)
        return ActionResult(action=action, ok=True, pending_approval=True)


def _executor(service: RecordingSubmissionService) -> Executor:
    return Executor(
        agent=Agent(provider=RulesProvider(), max_steps=2),
        catalog_lookup=lambda name: (
            {"id": name, "transport": "msf_session" if name == "msf_sysinfo" else "cli"}
            if name in {"nmap", "msf_sysinfo"} else None
        ),
        scope_check=lambda _target: (True, ""),
        execution_service=service,
        catalog_all=lambda: [{"id": "nmap"}, {"id": "msf_sysinfo"}],
        scope_summary=lambda: {"enabled": True},
        session_check=lambda _sid: True,
    )


def test_deterministic_discovery_reaches_v2_submission_without_extra_args():
    service = RecordingSubmissionService()
    history = asyncio.run(_executor(service).run("assess 192.0.2.10"))
    assert len(service.submitted) == 1
    assert service.submitted[0].tool_id == "nmap"
    assert service.submitted[0].target == "192.0.2.10"
    assert service.submitted[0].extra_args == ""
    assert history[0].pending_approval is True


def test_explicit_port_does_not_silently_broaden_scan():
    service = RecordingSubmissionService()
    history = asyncio.run(_executor(service).run("assess 192.0.2.10:8443"))
    assert service.submitted == []
    assert history[0].action.kind == "ask_human"
    assert "typed port selector" in history[0].summary


def test_session_proposal_with_free_form_args_is_rejected_before_submission():
    service = RecordingSubmissionService()
    executor = _executor(service)
    executor._current_goal = "enumerate approved session"
    action = Action.propose_session_tool(
        "msf_sysinfo", "session-1", extra_args="--target 203.0.113.99",
    )
    result = asyncio.run(executor._validate_and_run(action, "audit", 1, []))
    assert result.ok is False
    assert "extra_args are disabled" in result.error
    assert service.submitted == []


def test_session_proposal_without_extra_args_reaches_v2_submission():
    service = RecordingSubmissionService()
    executor = _executor(service)
    executor._current_goal = "enumerate approved session"
    action = Action.propose_session_tool("msf_sysinfo", "session-1")
    result = asyncio.run(executor._validate_and_run(action, "audit", 1, []))
    assert result.pending_approval is True
    assert service.submitted == [action]


def test_malformed_non_string_args_fail_closed_without_submission():
    service = RecordingSubmissionService()
    executor = _executor(service)
    executor._current_goal = "enumerate approved session"
    for malformed in (None, 42, ["--target", "203.0.113.99"], {"target": "203.0.113.99"}):
        action = Action(
            kind="run_tool", tool_id="msf_sysinfo", session_id="session-1",
            extra_args=malformed,
        )
        result = asyncio.run(executor._validate_and_run(action, "audit", 1, []))
        assert result.ok is False
        assert "extra_args are disabled" in result.error
    assert service.submitted == []


def test_missing_session_validator_defaults_to_deny():
    service = RecordingSubmissionService()
    executor = Executor(
        agent=Agent(provider=RulesProvider()),
        catalog_lookup=lambda name: {"id": name, "transport": "msf_session"},
        scope_check=lambda _target: (True, ""),
        execution_service=service,
    )
    executor._current_goal = "enumerate unknown session"
    action = Action.propose_session_tool("msf_sysinfo", "session-unverified")
    result = asyncio.run(executor._validate_and_run(action, "audit", 1, []))
    assert result.ok is False
    assert "not found" in result.error
    assert service.submitted == []


def _locked_session_executor(service, target_lock, lookup):
    executor = Executor(
        agent=Agent(provider=RulesProvider()),
        catalog_lookup=lambda name: {"id": name, "transport": "msf_session"},
        scope_check=lambda _target: (True, ""),
        execution_service=service,
        target_lock=target_lock,
        session_check=lambda _sid: True,
        session_target_lookup=lookup,
    )
    executor._current_goal = "enumerate locked session"
    return executor


def test_locked_session_rejects_different_approved_peer_without_submission():
    service = RecordingSubmissionService()
    executor = _locked_session_executor(
        service, "192.0.2.10", lambda _sid: "192.0.2.11",
    )
    result = asyncio.run(executor._validate_and_run(
        Action.propose_session_tool("msf_sysinfo", "session-1"), "audit", 1, [],
    ))
    assert result.ok is False
    assert "session target mismatch" in result.error
    assert service.submitted == []


def test_locked_session_accepts_matching_peer_without_bypassing_v2():
    service = RecordingSubmissionService()
    executor = _locked_session_executor(
        service, "192.0.2.10:8443", lambda _sid: "192.0.2.10",
    )
    result = asyncio.run(executor._validate_and_run(
        Action.propose_session_tool("msf_sysinfo", "session-1"), "audit", 1, [],
    ))
    assert result.pending_approval is True
    assert len(service.submitted) == 1


def test_locked_session_missing_or_unavailable_peer_fails_closed():
    for lookup in (None, lambda _sid: None, lambda _sid: (_ for _ in ()).throw(RuntimeError("offline"))):
        service = RecordingSubmissionService()
        executor = _locked_session_executor(service, "192.0.2.10", lookup)
        result = asyncio.run(executor._validate_and_run(
            Action.propose_session_tool("msf_sysinfo", "session-1"), "audit", 1, [],
        ))
        assert result.ok is False
        assert service.submitted == []


def test_distinct_typed_capabilities_are_not_falsely_treated_as_repeats():
    service = RecordingSubmissionService()
    executor = _executor(service)
    executor._current_goal = "assess approved host"
    earlier = Action.propose_capability("network.services.discover", "192.0.2.10")
    current = Action.propose_capability("web.recon.passive", "192.0.2.10")
    history = [ActionResult(action=earlier, ok=True)]
    result = asyncio.run(executor._validate_and_run(current, "audit", 2, history))
    assert result.pending_approval is True
    assert service.submitted == [current]


def test_repeated_typed_capability_still_denied_before_submission():
    service = RecordingSubmissionService()
    executor = _executor(service)
    executor._current_goal = "assess approved host"
    earlier = Action.propose_capability("network.services.discover", "192.0.2.10")
    current = Action.propose_capability("network.services.discover", "192.0.2.10")
    history = [ActionResult(action=earlier, ok=False)]
    result = asyncio.run(executor._validate_and_run(current, "audit", 2, history))
    assert result.ok is False
    assert "repeated action" in result.error
    assert service.submitted == []


def test_malformed_typed_planner_fields_fail_before_any_submission():
    service = RecordingSubmissionService()
    executor = _executor(service)
    executor._current_goal = "assess approved host"
    invalid = (
        Action(kind="run_tool", capability_id="network.services.discover",
               target="192.0.2.10", inputs=["unexpected"]),
        Action(kind="run_tool", capability_id=42, target="192.0.2.10"),
        Action(kind="run_tool", tool_id="nmap", target=["192.0.2.10"]),
        Action(kind="run_tool", tool_id="nmap", target="192.0.2.10",
               session_id={"forged": "session"}),
        Action(kind="run_tool", tool_id="", target="192.0.2.10"),
        Action(kind="run_tool", tool_id=" nmap", target="192.0.2.10"),
        Action(kind="run_tool", tool_id="nmap", target="192.0.2.10 "),
    )
    for action in invalid:
        result = asyncio.run(executor._validate_and_run(action, "audit", 1, []))
        assert result.ok is False
        assert result.error
    assert service.submitted == []


def test_locked_session_accepts_canonical_ipv6_peer():
    service = RecordingSubmissionService()
    executor = _locked_session_executor(
        service, "[2001:db8::10]:8443", lambda _sid: "2001:0db8::10",
    )
    result = asyncio.run(executor._validate_and_run(
        Action.propose_session_tool("msf_sysinfo", "session-1"), "audit", 1, [],
    ))
    assert result.pending_approval is True
    assert len(service.submitted) == 1


def test_locked_target_accepts_canonical_hostname_without_broadening_scope():
    service = RecordingSubmissionService()
    executor = Executor(
        agent=Agent(provider=RulesProvider()),
        catalog_lookup=lambda name: {"id": name, "transport": "cli"},
        scope_check=lambda _target: (True, ""),
        execution_service=service,
        target_lock="Example.TEST.",
    )
    executor._current_goal = "assess approved host"
    action = Action.propose_tool("nmap", "example.test")
    result = asyncio.run(executor._validate_and_run(action, "audit", 1, []))
    assert result.pending_approval is True
    assert service.submitted == [action]


def test_oversized_and_non_json_planner_inputs_fail_before_submission():
    service = RecordingSubmissionService()
    executor = _executor(service)
    executor._current_goal = "assess approved host"
    recursive = {}
    recursive["self"] = recursive
    for inputs in (
        {"payload": "x" * 70000},
        {"threshold": float("nan")},
        {"unsupported": object()},
        recursive,
    ):
        result = asyncio.run(executor._validate_and_run(
            Action.propose_capability(
                "network.services.discover", "192.0.2.10", inputs=inputs,
            ), "audit", 1, [],
        ))
        assert result.ok is False
        assert "inputs" in result.error
    assert service.submitted == []


def test_oversized_identifier_rejected_before_catalog_resolution():
    service = RecordingSubmissionService()
    executor = _executor(service)
    executor._current_goal = "assess approved host"
    result = asyncio.run(executor._validate_and_run(
        Action.propose_tool("nmap", "x" * 2050), "audit", 1, [],
    ))
    assert result.ok is False
    assert "exceeds allowed limits" in result.error
    assert service.submitted == []
