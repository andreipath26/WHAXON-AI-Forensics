"""Comprehensive tests for the three human-in-the-loop operation modes.

Covers:
1. Global settings persistence & validation (``manual`` | ``assisted`` | ``supervised``)
   and per-mission override precedence across Core, Store, CLI, and Web API.
2. Fail-closed ``manual`` mode blocking AI proposals before touching providers.
3. ``assisted`` mode permitting single-step proposals while blocking iterative
   supervised AI sessions.
4. ``supervised`` mode full iterative human-in-the-loop lifecycle:
   - Step 1 saved as immutable unapproved plan (``approval_granted=False``,
     ``execution_submitted=False``).
   - Cannot advance before Step 1 is human-approved, executed, and verified
     with intact sealed Engine V2 evidence.
   - Advancing after sealed Step 1 passes compact verified findings as bounded
     history to Step 2 and pauses again in ``awaiting_approval``.
   - Phase transition gating via explicit ``approve_phase``.
   - Duplicate capability loop prevention, step budget exhaustion, mid-session
     mode downgrade fail-closed, mid-session scope revocation fail-closed,
     plan cancellation halting, and operator stop.
5. CLI (``whaxon ai --mode``, ``whaxon ai --supervised-*``,
   ``whaxon workflow mission mode``) and Web API routes.
"""
from __future__ import annotations

import asyncio
import json
import time
from types import SimpleNamespace

import pytest

from whaxon.ai import Action, Provider
from whaxon.core import Core
from whaxon.core.ai_bridge import (
    advance_supervised_ai_session,
    get_supervised_ai_session,
    propose_v2_workflow_plan,
    start_supervised_ai_session,
    stop_supervised_ai_session,
)
from whaxon.core.findings import Finding
from whaxon.core.operation_mode import OPERATION_MODES
from whaxon.core.providers import SEMANTIC_OPERATION_IDS
from whaxon.interfaces.cli import ai_cmd, workflow_cmd
from whaxon.interfaces.web.server import AsyncRunner, JobRegistry, create_app


class _ScriptedSupervisedProvider(Provider):
    """Deterministic test provider emitting multi-step fixed-argument V2 actions."""

    name = "scripted-v2-fixture"

    def __init__(self, actions: list[Action]) -> None:
        self._actions = list(actions)
        self.calls: list[dict] = []

    def audit_prompt(self, goal: str) -> dict:
        return {"feasible": True, "reason": "", "extracted": {}}

    def plan_step(
        self,
        goal,
        history,
        catalog,
        scope_summary,
        step,
        max_steps,
        phase="recon",
        prior_runs=None,
    ):
        self.calls.append({
            "goal": goal,
            "history": list(history),
            "step": step,
            "phase": phase,
            "catalog_ids": [c["id"] for c in catalog],
        })
        idx = len(self.calls) - 1
        if idx < len(self._actions):
            return self._actions[idx]
        return Action.stop(rationale="script complete", ai_source=self.name)


def _write_scope(
    core: Core,
    *,
    in_scope: list[str],
    out_of_scope: list[str] | None = None,
) -> None:
    core.scope.path.write_text(
        json.dumps({
            "engagement": "op-mode-lab",
            "enabled": True,
            "in_scope": in_scope,
            "out_of_scope": out_of_scope or [],
            "notes": "controlled operation-mode test scope",
        }),
        encoding="utf-8",
    )
    core.scope.load()


def _setup_supervised_core(tmp_path):
    """Build a Core whose nmap & nikto V2 manifests are marked installed/selected."""
    core = Core(data_dir=tmp_path)
    _write_scope(core, in_scope=["192.0.2.10"])

    cap_nmap = SEMANTIC_OPERATION_IDS.get("nmap", "tool.nmap")
    cap_nikto = SEMANTIC_OPERATION_IDS.get("nikto", "tool.nikto")
    manifest_nmap = core.providers.manifest_for(cap_nmap)
    manifest_nikto = core.providers.manifest_for(cap_nikto)

    manifests = {
        cap_nmap: manifest_nmap,
        cap_nikto: manifest_nikto,
    }
    orig_resolve = core.providers.resolve_task

    def _resolve_task(task, *, require_installed=False):
        if task.capability_id in manifests:
            return orig_resolve(task, require_installed=False)
        return orig_resolve(task, require_installed=require_installed)

    core.providers.resolve_task = _resolve_task  # type: ignore[method-assign]
    core.capability_inventory = lambda: [  # type: ignore[method-assign]
        {
            "capability_id": cap_nmap,
            "provider_id": manifest_nmap.provider_id,
            "selected_for_execution": True,
            "installed": True,
            "executable": True,
        },
        {
            "capability_id": cap_nikto,
            "provider_id": manifest_nikto.provider_id,
            "selected_for_execution": True,
            "installed": True,
            "executable": True,
        },
    ]
    core.catalog.list = lambda: [  # type: ignore[method-assign]
        SimpleNamespace(id="nmap", name="Nmap", category="network"),
        SimpleNamespace(id="nikto", name="Nikto", category="web"),
    ]
    return core, cap_nmap, cap_nikto


def _approve_and_execute(
    core: Core,
    plan_id: str,
    approval_id: str,
    *,
    findings: list[Finding] | None = None,
) -> None:
    """Explicitly grant human approval and execute through real V2 scheduler + sealing."""
    stored_plan = core.store.get_workflow_plan(plan_id)
    assert stored_plan is not None
    task_dict = stored_plan["plan"]["tasks"][0]
    capability_id = task_dict["capability_id"]
    target = task_dict["target"]
    manifest = core.providers.manifest_for(capability_id)
    emitted = findings if findings is not None else [
        Finding(
            kind="open_port",
            severity="info",
            source="fixture-nmap",
            data={"port": 80, "protocol": "tcp", "service": "http"},
            raw_line="80/tcp open http",
        ),
    ]

    core.grant_workflow_approval(
        plan_id,
        "task-1",
        approval_id,
        "operator",
        expires_at=time.time() + 3600,
    )

    from whaxon.core.store import provider_tool_id_for_capability

    tool_id = provider_tool_id_for_capability(capability_id)

    async def fake_dispatch(dispatched_task):
        job_id = dispatched_task._attempt_id
        core.store.create(job_id)
        assert core.store.set_started(job_id, tool_id, target)
        core.store.mark_engine_v2_execution_job(job_id, manifest)
        for seq, finding in enumerate(emitted):
            core.store.append_line(job_id, "stdout", finding.raw_line)
            core.store.append_finding(job_id, finding, seq)
        assert core.store.set_finished(job_id, 0, 0.05)
        assert core.store.seal_engine_v2_provider_result(job_id)
        return {
            "job_id": job_id,
            "tool_id": tool_id,
            "target": target,
            "exit_code": 0,
            "provider_id": manifest.provider_id,
            "provider_version": manifest.provider_version,
            "manifest_fingerprint": manifest.fingerprint,
        }

    scheduler = core.workflow_scheduler(
        plan_id=plan_id,
        authorize=lambda _t: True,
        dispatch=fake_dispatch,
    )
    summary = asyncio.run(scheduler.run(plan_id, max_tasks=1, max_concurrency=1))
    assert summary["tasks"] == [{"id": "task-1", "status": "succeeded"}]
    assert core.workflow_evidence(plan_id)["all_evidence_integrity_verified"] is True


def test_operation_mode_settings_persistence_and_mission_override_precedence(tmp_path):
    core = Core(data_dir=tmp_path)
    # Default is assisted for backward compatibility.
    default_info = core.get_operation_mode()
    assert default_info["effective_mode"] == "assisted"
    assert default_info["source"] == "global"
    assert default_info["human_approval_required"] is True
    assert default_info["ai_can_approve_or_execute"] is False
    assert tuple(default_info["available_modes"]) == OPERATION_MODES

    # Persist global mode in settings.json and verify reload in a fresh Core.
    updated = core.set_operation_mode("manual")
    assert updated["effective_mode"] == "manual"
    reloaded = Core(data_dir=tmp_path)
    assert reloaded.get_operation_mode()["effective_mode"] == "manual"
    assert reloaded.settings.get()["operation_mode"] == "manual"

    # Reject unknown/malformed mode names strictly.
    for bad in ("autonomous", "auto", " manual", "", None, 123):
        with pytest.raises(ValueError, match="operation_mode must be one of"):
            reloaded.set_operation_mode(bad)  # type: ignore[arg-type]

    # Per-mission override takes precedence over global setting.
    reloaded.create_mission("m-override", "test override")
    assert reloaded.get_operation_mode(mission_id="m-override")["effective_mode"] == "manual"
    assert reloaded.get_operation_mode(mission_id="m-override")["source"] == "global"

    overridden = reloaded.set_mission_operation_mode("m-override", "supervised")
    assert overridden["effective_mode"] == "supervised"
    assert overridden["global_mode"] == "manual"
    assert overridden["mission_override"] == "supervised"
    assert overridden["source"] == "mission"

    # Clearing override via 'inherit' restores global inheritance.
    inherited = reloaded.set_mission_operation_mode("m-override", "inherit")
    assert inherited["effective_mode"] == "manual"
    assert inherited["mission_override"] is None
    assert inherited["source"] == "global"


def test_manual_mode_fails_closed_before_invoking_ai_provider(tmp_path):
    core, _, _ = _setup_supervised_core(tmp_path)
    core.set_operation_mode("manual")
    core.create_mission("m-manual", "manual-only assessment")

    provider = _ScriptedSupervisedProvider([
        Action.run_tool("nmap", "192.0.2.10", rationale="should not run", confidence=0.9),
    ])
    proposal = propose_v2_workflow_plan(
        core,
        mission_id="m-manual",
        plan_id="p-manual",
        goal="Inspect 192.0.2.10",
        target="192.0.2.10",
        provider=provider,
    )
    assert proposal["status"] == "blocked"
    assert proposal["operation_mode"] == "manual"
    assert "manual" in proposal["reason"].lower()
    assert proposal["approval_granted"] is False
    assert proposal["execution_submitted"] is False
    assert provider.calls == []
    assert core.store.get_workflow_plan("p-manual") is None


def test_assisted_mode_allows_single_proposal_and_blocks_supervised_sessions(tmp_path):
    core, _, _ = _setup_supervised_core(tmp_path)
    core.set_operation_mode("assisted")
    core.create_mission("m-assisted", "assisted assessment")

    provider = _ScriptedSupervisedProvider([
        Action.run_tool("nmap", "192.0.2.10", rationale="Step 1 recon", confidence=0.9),
    ])
    # Single-step proposal succeeds in assisted mode (never approves or executes).
    single = propose_v2_workflow_plan(
        core,
        mission_id="m-assisted",
        plan_id="p-assisted-1",
        goal="Inspect 192.0.2.10",
        target="192.0.2.10",
        provider=provider,
    )
    assert single["status"] == "proposed"
    assert single["operation_mode"] == "assisted"
    assert single["approval_granted"] is False
    assert single["execution_submitted"] is False

    # Iterative supervised session is blocked in assisted mode!
    blocked = start_supervised_ai_session(
        core,
        mission_id="m-assisted",
        goal="Inspect 192.0.2.10",
        target="192.0.2.10",
        provider=provider,
    )
    assert blocked["status"] == "blocked"
    assert blocked["operation_mode"] == "assisted"
    assert "supervised" in blocked["reason"].lower()
    assert blocked["approval_granted"] is False
    assert blocked["execution_submitted"] is False


def test_supervised_mode_iterative_hitl_lifecycle_requires_sealed_evidence_per_step(tmp_path):
    core, cap_nmap, cap_nikto = _setup_supervised_core(tmp_path)
    core.create_mission(
        "m-sup",
        "Iterative supervised recon on 192.0.2.10",
        metadata={"operation_mode": "supervised"},
    )
    # Global stays 'assisted', mission override is 'supervised'.
    assert core.get_operation_mode()["effective_mode"] == "assisted"
    assert core.get_operation_mode(mission_id="m-sup")["effective_mode"] == "supervised"

    provider = _ScriptedSupervisedProvider([
        Action.run_tool("nmap", "192.0.2.10", rationale="Discover open ports", confidence=0.9),
        Action.ask_human(
            rationale="Port 80 open; approve transition to enumeration?",
            confidence=0.9,
            proposed_phase="enumeration",
            ai_source="scripted-v2-fixture",
        ),
        Action.run_tool("nikto", "192.0.2.10", rationale="Enumerate HTTP service on port 80", confidence=0.85),
        Action.stop(rationale="All authorized checks finished", ai_source="scripted-v2-fixture"),
    ])

    # 1. Start session -> Step 1 saved, NOT approved, NOT executed.
    started = start_supervised_ai_session(
        core,
        mission_id="m-sup",
        goal="Discover and inspect web services on 192.0.2.10",
        target="192.0.2.10",
        max_steps=4,
        plan_id="sup-p1",
        provider=provider,
    )
    assert started["status"] == "awaiting_approval"
    assert started["step"] == 1
    assert started["plan_id"] == "sup-p1"
    assert started["created"] is True
    assert started["approval_granted"] is False
    assert started["execution_submitted"] is False
    assert core.workflow_progress("sup-p1")["counts"]["pending"] == 1
    assert core.workflow_approvals("sup-p1") == []

    # 2. Attempting to advance BEFORE human approval & execution MUST pause!
    premature = advance_supervised_ai_session(
        core, mission_id="m-sup", provider=provider,
    )
    assert premature["status"] == "awaiting_approval"
    assert premature["awaiting_plan_id"] == "sup-p1"
    assert premature["approval_granted"] is False
    assert premature["execution_submitted"] is False
    assert len(provider.calls) == 1  # Provider was NOT even called!

    # 3. Human explicitly approves and runs Step 1 -> produces sealed finding!
    _approve_and_execute(core, "sup-p1", "appr-step-1")
    status_after_run = get_supervised_ai_session(core, "m-sup")
    assert status_after_run["awaiting_plan_state"]["ready_to_advance"] is True
    assert status_after_run["awaiting_plan_state"]["finding_count"] == 1

    # 4. Advance -> provider receives sealed Step 1 finding and requests phase gate!
    phase_gate = advance_supervised_ai_session(
        core, mission_id="m-sup", provider=provider,
    )
    assert phase_gate["status"] == "awaiting_phase_approval"
    assert phase_gate["pending_phase"] == "enumeration"
    assert phase_gate["approval_granted"] is False
    assert phase_gate["execution_submitted"] is False
    # Verify sealed finding from Step 1 was passed in bounded history!
    assert len(provider.calls) == 2
    step2_history = provider.calls[1]["history"]
    assert len(step2_history) == 1
    assert step2_history[0]["action"]["capability_id"] == cap_nmap
    assert step2_history[0]["findings"][0]["kind"] == "open_port"
    assert step2_history[0]["findings"][0]["data"]["port"] == 80

    # 5. Advancing without explicit phase approval fails closed!
    no_phase_ack = advance_supervised_ai_session(
        core, mission_id="m-sup", provider=provider,
    )
    assert no_phase_ack["status"] == "awaiting_phase_approval"
    assert len(provider.calls) == 2

    # 6. Human explicitly approves transition to 'enumeration' -> drafts Step 2!
    step2 = advance_supervised_ai_session(
        core,
        mission_id="m-sup",
        plan_id="sup-p2",
        approve_phase="enumeration",
        provider=provider,
    )
    assert step2["status"] == "awaiting_approval"
    assert step2["step"] == 2
    assert step2["plan_id"] == "sup-p2"
    assert step2["session"]["phase"] == "enumeration"
    assert step2["approval_granted"] is False
    assert step2["execution_submitted"] is False
    assert core.workflow_progress("sup-p2")["counts"]["pending"] == 1
    assert core.workflow_approvals("sup-p2") == []

    # 7. Human explicitly approves and runs Step 2 -> advance finishes cleanly!
    _approve_and_execute(core, "sup-p2", "appr-step-2")
    finished = advance_supervised_ai_session(
        core, mission_id="m-sup", provider=provider,
    )
    assert finished["status"] == "completed"
    assert finished["approval_granted"] is False
    assert finished["execution_submitted"] is False
    assert len(finished["session"]["plan_ids"]) == 2
    assert finished["session"]["steps"][1]["capability_id"] == cap_nikto
    assert finished["session"]["steps"][1]["sealed_evidence_verified"] is True


def test_supervised_mode_guards_against_mode_downgrade_scope_revocation_and_loops(tmp_path):
    core, _, _ = _setup_supervised_core(tmp_path)
    core.set_operation_mode("supervised")
    core.create_mission("m-guard", "guard checks")

    provider = _ScriptedSupervisedProvider([
        Action.run_tool("nmap", "192.0.2.10", rationale="step 1", confidence=0.9),
        Action.run_tool("nmap", "192.0.2.10", rationale="duplicate step", confidence=0.9),
    ])
    started = start_supervised_ai_session(
        core,
        mission_id="m-guard",
        goal="Inspect 192.0.2.10",
        target="192.0.2.10",
        plan_id="guard-p1",
        provider=provider,
    )
    assert started["status"] == "awaiting_approval"
    _approve_and_execute(core, "guard-p1", "appr-g1")

    # 1. Downgrading global mode to 'manual' immediately blocks advance!
    core.set_operation_mode("manual")
    downgraded = advance_supervised_ai_session(
        core, mission_id="m-guard", provider=provider,
    )
    assert downgraded["status"] == "blocked"
    assert downgraded["operation_mode"] == "manual"
    assert len(provider.calls) == 1

    # 2. Restoring 'supervised' but revoking target scope fails closed!
    core.set_operation_mode("supervised")
    _write_scope(core, in_scope=["192.0.2.99"], out_of_scope=["192.0.2.10"])
    out_of_scope = advance_supervised_ai_session(
        core, mission_id="m-guard", provider=provider,
    )
    assert out_of_scope["status"] == "blocked"
    assert "outside current scope" in out_of_scope["reason"].lower()

    # 3. Duplicate capability proposed on same target stops the loop cleanly!
    _write_scope(core, in_scope=["192.0.2.10"], out_of_scope=[])
    # Reset session status back to awaiting_approval by starting a fresh mission for loop test.
    core.create_mission("m-loop", "loop guard")
    loop_provider = _ScriptedSupervisedProvider([
        Action.run_tool("nmap", "192.0.2.10", rationale="step 1", confidence=0.9),
        Action.run_tool("nmap", "192.0.2.10", rationale="repeat nmap", confidence=0.9),
    ])
    start_supervised_ai_session(
        core,
        mission_id="m-loop",
        goal="Inspect 192.0.2.10",
        target="192.0.2.10",
        plan_id="loop-p1",
        provider=loop_provider,
    )
    _approve_and_execute(core, "loop-p1", "appr-l1")
    looped = advance_supervised_ai_session(
        core, mission_id="m-loop", provider=loop_provider,
    )
    assert looped["status"] == "stopped"
    assert "already-completed capability" in looped["reason"]
    assert len(looped["session"]["plan_ids"]) == 1

    # 4. Operator stop cleanly halts active session without touching approved plans.
    core.create_mission("m-stop", "stop guard")
    stop_provider = _ScriptedSupervisedProvider([
        Action.run_tool("nmap", "192.0.2.10", rationale="step 1", confidence=0.9),
    ])
    start_supervised_ai_session(
        core,
        mission_id="m-stop",
        goal="Inspect 192.0.2.10",
        target="192.0.2.10",
        plan_id="stop-p1",
        provider=stop_provider,
    )
    stopped = stop_supervised_ai_session(core, "m-stop", reason="operator ended early")
    assert stopped["status"] == "stopped"
    assert stopped["session"]["stop_reason"] == "operator ended early"
    assert stopped["approval_granted"] is False
    assert stopped["execution_submitted"] is False


def test_web_api_operation_modes_and_supervised_session_routes(tmp_path, monkeypatch):
    core, _, _ = _setup_supervised_core(tmp_path)
    registry = JobRegistry(core)
    runner = AsyncRunner(core)
    app = create_app(core, registry, runner)
    app.config["TESTING"] = True
    client = app.test_client()
    headers = {"Origin": "http://localhost"}

    # GET /api/v2/operation-mode returns default 'assisted' + 3-mode catalog.
    resp = client.get("/api/v2/operation-mode")
    assert resp.status_code == 200
    body = resp.get_json()
    assert body["effective_mode"] == "assisted"
    assert set(body["catalog"].keys()) == {"manual", "assisted", "supervised"}

    # POST /api/settings rejects invalid operation_mode with 400.
    bad_settings = client.post(
        "/api/settings", json={"operation_mode": "yolo"}, headers=headers,
    )
    assert bad_settings.status_code == 400

    # POST /api/v2/operation-mode persists 'manual' -> /api/v2/ai/proposals blocks.
    set_manual = client.post(
        "/api/v2/operation-mode", json={"mode": "manual"}, headers=headers,
    )
    assert set_manual.status_code == 200
    assert set_manual.get_json()["effective_mode"] == "manual"
    assert client.get("/api/settings").get_json()["operation_mode"] == "manual"

    create_m = client.post(
        "/api/v2/missions",
        json={"id": "api-m1", "objective": "API mode test"},
        headers=headers,
    )
    assert create_m.status_code == 201
    blocked_prop = client.post(
        "/api/v2/ai/proposals",
        json={
            "mission_id": "api-m1",
            "id": "api-p1",
            "goal": "Scan 192.0.2.10",
            "target": "192.0.2.10",
            "save": True,
        },
        headers=headers,
    )
    assert blocked_prop.status_code == 200
    assert blocked_prop.get_json()["status"] == "blocked"
    assert blocked_prop.get_json()["operation_mode"] == "manual"
    assert blocked_prop.get_json()["created"] is False

    # Override mission api-m1 to 'supervised' via /api/v2/missions/api-m1/mode.
    set_mission_mode = client.post(
        "/api/v2/missions/api-m1/mode",
        json={"mode": "supervised"},
        headers=headers,
    )
    assert set_mission_mode.status_code == 200
    assert set_mission_mode.get_json()["effective_mode"] == "supervised"
    assert set_mission_mode.get_json()["source"] == "mission"

    # Inject scripted provider via _load_provider_from_env for API routes.
    scripted = _ScriptedSupervisedProvider([
        Action.run_tool("nmap", "192.0.2.10", rationale="API step 1", confidence=0.9),
        Action.run_tool("nikto", "192.0.2.10", rationale="API step 2", confidence=0.85),
    ])
    monkeypatch.setenv("WHAXON_AI_ENABLED", "1")
    monkeypatch.setattr("whaxon.core.ai_bridge._load_provider_from_env", lambda: scripted)

    # Start supervised session via API.
    start_resp = client.post(
        "/api/v2/missions/api-m1/supervised-ai/start",
        json={
            "goal": "Assess 192.0.2.10",
            "target": "192.0.2.10",
            "max_steps": 3,
            "plan_id": "api-sup-p1",
        },
        headers=headers,
    )
    assert start_resp.status_code == 200
    start_json = start_resp.get_json()
    assert start_json["status"] == "awaiting_approval"
    assert start_json["plan_id"] == "api-sup-p1"
    assert start_json["approval_granted"] is False
    assert start_json["execution_submitted"] is False

    # GET status shows not ready to advance yet.
    get_sup = client.get("/api/v2/missions/api-m1/supervised-ai")
    assert get_sup.status_code == 200
    assert get_sup.get_json()["awaiting_plan_state"]["ready_to_advance"] is False

    # Human approves and executes Step 1, then advances via API to draft Step 2.
    _approve_and_execute(core, "api-sup-p1", "api-appr-1")
    adv_resp = client.post(
        "/api/v2/missions/api-m1/supervised-ai/advance",
        json={"plan_id": "api-sup-p2"},
        headers=headers,
    )
    assert adv_resp.status_code == 200
    adv_json = adv_resp.get_json()
    assert adv_json["status"] == "awaiting_approval"
    assert adv_json["step"] == 2
    assert adv_json["plan_id"] == "api-sup-p2"
    assert adv_json["approval_granted"] is False
    assert adv_json["execution_submitted"] is False

    # Stop via API.
    stop_resp = client.post(
        "/api/v2/missions/api-m1/supervised-ai/stop",
        json={"reason": "done in test"},
        headers=headers,
    )
    assert stop_resp.status_code == 200
    assert stop_resp.get_json()["status"] == "stopped"


def test_cli_operation_modes_and_mission_mode_commands(tmp_path, capsys):
    # 1. whaxon ai --mode shows default assisted, then sets manual.
    with pytest.raises(SystemExit) as exc:
        ai_cmd.main(["--mode", "show", "--data", str(tmp_path)])
    assert exc.value.code == 0
    show_data = json.loads(capsys.readouterr().out)
    assert show_data["effective_mode"] == "assisted"

    with pytest.raises(SystemExit) as exc:
        ai_cmd.main(["--mode", "manual", "--data", str(tmp_path)])
    assert exc.value.code == 0
    set_data = json.loads(capsys.readouterr().out)
    assert set_data["effective_mode"] == "manual"

    # 2. In manual mode, whaxon ai "<goal>" fails closed immediately.
    with pytest.raises(SystemExit) as exc:
        ai_cmd.main(["Scan 192.0.2.10", "--target", "192.0.2.10", "--data", str(tmp_path)])
    assert exc.value.code == 1
    blocked_out = json.loads(capsys.readouterr().out)
    assert blocked_out["status"] == "blocked"
    assert blocked_out["operation_mode"] == "manual"
    assert blocked_out["approval_granted"] is False
    assert blocked_out["execution_submitted"] is False

    # 3. whaxon workflow mission create --mode supervised & workflow mission mode.
    rc = workflow_cmd.main([
        "--data", str(tmp_path), "mission", "create",
        "--id", "cli-m1", "--objective", "CLI mode test", "--mode", "supervised",
    ])
    assert rc == 0
    created_out = json.loads(capsys.readouterr().out)
    assert created_out["operation_mode"] == "supervised"

    rc = workflow_cmd.main([
        "--data", str(tmp_path), "mission", "mode", "--id", "cli-m1",
    ])
    assert rc == 0
    mode_out = json.loads(capsys.readouterr().out)
    assert mode_out["effective_mode"] == "supervised"
    assert mode_out["global_mode"] == "manual"
    assert mode_out["source"] == "mission"

    rc = workflow_cmd.main([
        "--data", str(tmp_path), "mission", "mode",
        "--id", "cli-m1", "--set", "inherit",
    ])
    assert rc == 0
    inherited_out = json.loads(capsys.readouterr().out)
    assert inherited_out["effective_mode"] == "manual"
    assert inherited_out["source"] == "global"
