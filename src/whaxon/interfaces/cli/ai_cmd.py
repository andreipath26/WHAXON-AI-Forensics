"""AI CLI: create and advance reviewable Engine V2 plans only."""
from __future__ import annotations

import getpass
import json
import os
import sys
import uuid
from pathlib import Path

from whaxon.core import Core


def _next_plan_commands(plan_id: str, task_id: str, suffix: str,
                        *, mission_id: str | None = None) -> dict[str, str]:
    import shlex
    import time
    approval_id = f"approval-{suffix}"
    commands = {
        "review": shlex.join(["whaxon", "workflow", "plan", "show", "--id", plan_id]),
        "approve_after_review": shlex.join([
            "whaxon", "workflow", "plan", "approval", "grant", "--id", plan_id,
            "--task", task_id, "--approval-id", approval_id, "--actor", "local",
            "--expires-at", str(int(time.time()) + 3600),
        ]),
        "submit_after_approval": shlex.join(["whaxon", "workflow", "plan", "submit-run", "--id", plan_id]),
    }
    if mission_id:
        commands["advance_after_execution"] = shlex.join([
            "whaxon", "ai", "--supervised-advance", mission_id,
        ])
    return commands



def _stdin_ask_human(action) -> str:
    """Collect a human answer without dispatching or executing a tool."""
    try:
        return input(f"{action.rationale} [y/n or response] ").strip() or "skip"
    except EOFError:
        return "skip"


def _run_show_approvals(run_id: str, data_dir: Path) -> None:
    """Display persisted approval records; this is read-only."""
    core = Core(data_dir=data_dir)
    if core.store.get_ai_run(run_id) is None:
        raise SystemExit(f"AI run not found: {run_id}")
    rows = core.store.list_approvals(run_id)
    if not rows:
        print("no approvals")
        return
    for row in rows:
        print(
            f"step={row.get('step')} user={row.get('user')} "
            f"answer={row.get('answer')} rationale={row.get('rationale', '')}"
        )




def _run_resume(
    run_id: str, data_dir: Path, step: int, answer: str, *, user: str,
) -> None:
    """Record a human decision, but never resume legacy autonomous execution."""
    core = Core(data_dir=data_dir)
    if core.store.get_ai_run(run_id) is None:
        raise SystemExit(f"AI run not found: {run_id}")
    core.store.add_approval(
        run_id, step, user, answer,
        "legacy autonomous resume retired; use an Engine V2 workflow plan",
    )
    print(
        "legacy autonomous AI resume is retired; approval recorded without "
        "dispatch; use Engine V2 workflow proposals",
        file=sys.stderr,
    )



def _mode(arg: str, data_dir: Path) -> int:
    core = Core(data_dir=data_dir)
    if arg in ("", "show", "get"):
        print(json.dumps({**core.get_operation_mode(),
                          "catalog": core.operation_mode_catalog()["modes"]}, indent=2, sort_keys=True))
        return 0
    try:
        print(json.dumps(core.set_operation_mode(arg), indent=2, sort_keys=True))
    except ValueError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    return 0


def _supervised_status(mission_id: str, data_dir: Path) -> int:
    from whaxon.core.ai_bridge import get_supervised_ai_session
    try:
        result = get_supervised_ai_session(Core(data_dir=data_dir), mission_id)
    except ValueError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    print(json.dumps(result, indent=2, sort_keys=True))
    return 0


def _supervised_advance(mission_id: str, data_dir: Path, approve_phase: str | None) -> int:
    from whaxon.core.ai_bridge import advance_supervised_ai_session
    try:
        result = advance_supervised_ai_session(Core(data_dir=data_dir), mission_id=mission_id,
                                               approve_phase=approve_phase,
                                               principal_id=getpass.getuser())
    except ValueError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    output = dict(result)
    if result.get("status") == "awaiting_approval" and result.get("plan_id"):
        output["next_commands"] = _next_plan_commands(str(result["plan_id"]), "task-1",
                                                        uuid.uuid4().hex[:8], mission_id=mission_id)
    print(json.dumps(output, indent=2, sort_keys=True))
    return 0 if result.get("status") in {"awaiting_approval", "completed"} else 1


def _supervised_stop(mission_id: str, data_dir: Path, reason: str) -> int:
    from whaxon.core.ai_bridge import stop_supervised_ai_session
    try:
        result = stop_supervised_ai_session(Core(data_dir=data_dir), mission_id, reason=reason)
    except ValueError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    print(json.dumps(result, indent=2, sort_keys=True))
    return 0


def _propose(goal: str, target: str, data_dir: Path, mission_id: str | None, max_steps: int) -> int:
    from whaxon.core.ai_bridge import propose_v2_workflow_plan, start_supervised_ai_session
    from whaxon.core.workflow import WorkflowPlan
    core = Core(data_dir=data_dir)
    if os.environ.get("WHAXON_AI_ENABLED", "false").lower() not in {"1", "true", "yes"}:
        print("V2 AI planning is disabled; set WHAXON_AI_ENABLED=1 and configure a provider.", file=sys.stderr)
        return 2
    if (os.environ.get("WHAXON_AI_PROVIDER") or "null").lower() not in {"rules", "ollama", "openai", "anthropic", "google"}:
        print("WHAXON_AI_PROVIDER must be rules, ollama, openai, anthropic, or google.", file=sys.stderr)
        return 2
    if not target:
        print("V2 AI planning requires --target or a target in the goal.", file=sys.stderr)
        return 2
    suffix = uuid.uuid4().hex[:12]
    mission = mission_id or f"ai-mission-{suffix}"
    if core.store.get_mission(mission) is None:
        core.create_mission(mission, goal)
    try:
        if core.get_operation_mode(mission_id=mission)["effective_mode"] == "supervised":
            result = start_supervised_ai_session(core, mission_id=mission, goal=goal, target=target,
                                                 max_steps=max(1, min(12, int(max_steps))),
                                                 plan_id=f"ai-plan-{suffix}", principal_id=getpass.getuser())
            output = dict(result)
            if result.get("plan_id"):
                output["next_commands"] = _next_plan_commands(str(result["plan_id"]), "task-1", suffix,
                                                               mission_id=mission)
            print(json.dumps(output, indent=2, sort_keys=True))
            return 0 if result.get("status") in {"awaiting_approval", "completed"} else 1
        proposal = propose_v2_workflow_plan(core, mission_id=mission, plan_id=f"ai-plan-{suffix}",
                                            goal=goal, target=target, principal_id=getpass.getuser())
        if proposal.get("status") != "proposed":
            print(json.dumps(proposal, indent=2, sort_keys=True))
            return 1
        plan = WorkflowPlan.from_dict(proposal["plan"])
        core.save_workflow_plan(str(proposal["plan_id"]), plan)
        print(json.dumps({"status": "proposed", "mission_id": mission,
                          "plan_id": proposal["plan_id"], "plan_digest": plan.digest,
                          "approval_granted": False, "execution_submitted": False,
                          "next_commands": _next_plan_commands(str(proposal["plan_id"]),
                                                                 plan.tasks[0].id, suffix)},
                         indent=2, sort_keys=True))
        return 0
    except (ValueError, RuntimeError) as exc:
        print(f"V2 AI proposal failed: {exc}", file=sys.stderr)
        return 1


def main(args: list[str] | None = None) -> None:
    args = list(sys.argv[2:] if args is None else args)
    if any(flag in args for flag in ("--legacy", "--resume", "--answer")):
        print("legacy autonomous AI execution and resume are retired; use Engine V2 workflow proposals", file=sys.stderr)
        raise SystemExit(2)
    if not args or args[0] in {"-h", "--help"}:
        print('usage: whaxon ai "<goal>" [--data DIR] [--target HOST] [--mission-id ID]')
        print("       whaxon ai --mode [show|manual|assisted|supervised] [--data DIR]")
        print("       whaxon ai --supervised-status ID [--data DIR]")
        print("       whaxon ai --supervised-advance ID [--approve-phase PHASE] [--data DIR]")
        print("       whaxon ai --supervised-stop ID [--reason TEXT] [--data DIR]")
        return
    data_dir = Path(os.environ.get("WHAXON_DATA", "data"))
    goal = target = mission_id = mode_arg = status_id = advance_id = stop_id = None
    approve_phase = None
    reason = "stopped by operator"
    max_steps = 6
    i = 0
    while i < len(args):
        arg = args[i]
        if arg == "--data" and i + 1 < len(args): data_dir = Path(args[i + 1]); i += 2
        elif arg == "--target" and i + 1 < len(args): target = args[i + 1]; i += 2
        elif arg == "--mission-id" and i + 1 < len(args): mission_id = args[i + 1]; i += 2
        elif arg == "--max-steps" and i + 1 < len(args): max_steps = int(args[i + 1]); i += 2
        elif arg == "--mode":
            mode_arg = args[i + 1] if i + 1 < len(args) and not args[i + 1].startswith("--") else "show"
            i += 2 if mode_arg != "show" else 1
        elif arg == "--supervised-status" and i + 1 < len(args): status_id = args[i + 1]; i += 2
        elif arg == "--supervised-advance" and i + 1 < len(args): advance_id = args[i + 1]; i += 2
        elif arg == "--supervised-stop" and i + 1 < len(args): stop_id = args[i + 1]; i += 2
        elif arg == "--approve-phase" and i + 1 < len(args): approve_phase = args[i + 1]; i += 2
        elif arg == "--reason" and i + 1 < len(args): reason = args[i + 1]; i += 2
        elif not arg.startswith("--") and goal is None: goal = arg; i += 1
        else: i += 1
    if mode_arg is not None: raise SystemExit(_mode(mode_arg, data_dir))
    if status_id is not None: raise SystemExit(_supervised_status(status_id, data_dir))
    if advance_id is not None: raise SystemExit(_supervised_advance(advance_id, data_dir, approve_phase))
    if stop_id is not None: raise SystemExit(_supervised_stop(stop_id, data_dir, reason))
    if goal is None:
        print("a goal is required; legacy AI execution/resume is removed", file=sys.stderr)
        raise SystemExit(2)
    if target is None:
        from whaxon.core.targets import extract_target
        target = extract_target(goal) or ""
    raise SystemExit(_propose(goal, target, data_dir, mission_id, max_steps))
