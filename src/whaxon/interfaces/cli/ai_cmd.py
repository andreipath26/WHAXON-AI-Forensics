"""whaxon ai: create reviewable V2 plans; legacy execution is retired."""
from __future__ import annotations

import asyncio
import getpass
import json
import os
import shlex
import sys
import time
from pathlib import Path

from whaxon.ai.actions import Action, ActionResult
from whaxon.core import Core
from whaxon.core.ai_bridge import build_executor
from whaxon.core.async_compat import run_sync


def _print_action(a: Action, step: int) -> None:
    tag = a.ai_source or "ai"
    line = f"[{step}] {tag} -> {a.kind}"
    if a.tool_id:
        line += f" {a.tool_id}@{a.target}" if a.target else f" {a.tool_id}@session:{a.session_id}"
    print(line)
    if a.rationale:
        print(f"      reason: {a.rationale}")


def _print_result(r: ActionResult) -> None:
    if r.job_id:
        print(f"      job: {r.job_id}")
    if r.findings:
        print(f"      findings: {len(r.findings)}")
    if r.error:
        print(f"      error: {r.error}")


def _subscribe_job_output(core) -> None:
    """Print each tool output line as it arrives during an AI run.

    Without this the AI trace shows 'run_tool X' and then silence until
    the tool finishes. The executor publishes JobOutput events; the CLI
    listens and prints them prefixed so a long tool run is visible.
    """
    from whaxon.core.events import JobFailed, JobOutput, JobStarted

    def _on_started(e):
        print(f"      [verbose] job {e.job_id} started: {e.tool_id} -> {e.target}")

    def _on_output(e):
        text = (e.line or '').rstrip()
        if text:
            print(f"      | {text}")

    def _on_failed(e):
        print(f"      [verbose] job {e.job_id} FAILED: {e.error}")

    core.bus.subscribe(JobStarted, _on_started)
    core.bus.subscribe(JobOutput, _on_output)
    core.bus.subscribe(JobFailed, _on_failed)


def _stdin_ask_human(action: Action) -> str:
    """Prompt the human for an answer. Returns y / n / skip / freeform text."""
    print()
    print(f"[ai] asking: {action.rationale or 'need input'}")
    if action.confidence:
        print(f"[ai] confidence: {action.confidence:.2f}")
    try:
        return input("[ai] approve? [y/n/skip/text] > ").strip()
    except EOFError:
        return "skip"


def _make_auto_ask():
    """Return an async callback that answers ask_human via auto_answers."""
    from whaxon.ai.auto_answers import answer_question
    async def _ask(action: Action) -> str:
        ans = answer_question(action)
        tag = action.ai_source or "ai"
        print(f"[auto] {tag} asked: {action.rationale or 'need input'}")
        print(f"[auto] answer: {ans!r}")
        return ans
    return _ask


def _question_json(action: Action) -> str:
    """Serialise the pending ask_human Action for storage."""
    return json.dumps({
        "kind": action.kind,
        "rationale": action.rationale,
        "confidence": action.confidence,
        "proposed_phase": action.proposed_phase,
        "session_id": action.session_id,
    })


def _run_fresh(goal: str, data_dir: Path, max_steps: int, target_lock,
               auto: bool = False, verbose: bool = False):
    import uuid as _uuid

    from whaxon.ai import ExecutorLimits
    core = Core(data_dir=data_dir)
    run_id = "ai-" + _uuid.uuid4().hex[:12]
    core.store.create_ai_run(run_id, goal)
    if auto:
        try:
            c = core.store._conn()
            try:
                c.execute("UPDATE ai_runs SET auto=1 WHERE id=?", (run_id,))
            finally:
                c.close()
        except Exception:
            pass

    if auto:
        _ask = _make_auto_ask()
    else:
        async def _ask(action: Action) -> str:
            return await asyncio.to_thread(_stdin_ask_human, action)

    if verbose:
        _subscribe_job_output(core)
    ex = build_executor(core, limits=ExecutorLimits(max_steps=max_steps),
                        on_action=lambda a: None, target_lock=target_lock,
                        ask_human=_ask,
                        ask_human_source="auto" if auto else "human",
                        ai_run_id=run_id)

    step_counter = {"n": 0}

    def on_action(a):
        step_counter["n"] += 1
        _print_action(a, step_counter["n"])

    def on_result(r):
        _print_result(r)
        core.store.append_ai_run_step(
            run_id, step_counter["n"], r.action.to_dict(), r.to_dict(),
        )

    ex.on_action = on_action
    ex.on_result = on_result

    print(f"goal: {goal}")
    print(f"run:  {run_id}")
    print(f"data: {data_dir}")
    if target_lock:
        print(f"lock: {target_lock}")
    print()
    try:
        history: list[ActionResult] = run_sync(ex.run(goal, job_id_prefix=run_id))
    except Exception as e:
        core.store.set_ai_run_finished(run_id, status="error", error=repr(e))
        raise
    _finalise(core, run_id, history, ex)
    print()
    print(f"done: {len(history)} step(s)")
    return run_id


def _record_usage(core: Core, run_id: str, executor) -> None:
    """Write tokens + cost to the store if the provider tracked them."""
    if executor is None:
        return
    try:
        provider = executor.agent.provider
    except Exception:
        return
    usage = getattr(provider, "usage", None)
    if not isinstance(usage, dict):
        return
    tin = int(usage.get("tokens_in", 0) or 0)
    tout = int(usage.get("tokens_out", 0) or 0)
    if tin == 0 and tout == 0:
        return
    cost = None
    try:
        from whaxon.ai.costs import estimate_cost
        model = getattr(provider, "model_name", None) or getattr(
            getattr(provider, "backend", None), "model", "")
        if model:
            cost = estimate_cost(model, tin, tout)
    except Exception:
        cost = None
    try:
        core.store.set_ai_run_usage(run_id, tin, tout, cost)
    except Exception:
        pass


def _finalise(core: Core, run_id: str, history: list[ActionResult], executor=None) -> None:
    """Mark the run done, failed, or waiting based on the last step."""
    _record_usage(core, run_id, executor)
    if not history:
        core.store.set_ai_run_finished(run_id, status="done")
        return
    last = history[-1]
    if last.action.kind == "ask_human":
        core.store.set_ai_run_waiting(run_id, _question_json(last.action))
        print()
        print(f"paused: awaiting human input for {run_id}")
        print(f"resume with: whaxon ai --resume {run_id} --answer <y|n|skip|text>")
        return
    last_err = "" if last.ok else (last.error or "")
    core.store.set_ai_run_finished(
        run_id, status="done" if not last_err else "failed", error=last_err,
    )


def _run_show_approvals(run_id: str, data_dir: Path) -> None:
    core = Core(data_dir=data_dir)
    run = core.store.get_ai_run(run_id)
    if run is None:
        print(f"no such run: {run_id}", file=sys.stderr)
        sys.exit(1)
    rows = core.store.list_approvals(run_id)
    if not rows:
        print(f"no approvals for {run_id}")
        return
    print(f"approvals for {run_id}:")
    for r in rows:
        print("  seq=" + str(r['seq']) + " user=" + r['user'] + " answer=" + r['answer'] + " note=" + (r['note'] or ""))


def _next_plan_commands(
    plan_id: str,
    task_id: str,
    suffix: str,
    *,
    mission_id: str | None = None,
    supervised: bool = False,
) -> dict[str, str]:
    approval_id = f"approval-{suffix}"
    approval_expires = int(time.time()) + 3600
    review = ["whaxon", "workflow", "plan", "show", "--id", plan_id]
    approve = [
        "whaxon", "workflow", "plan", "approval", "grant", "--id", plan_id,
        "--task", task_id, "--approval-id", approval_id, "--actor", "local",
        "--expires-at", str(approval_expires),
    ]
    submit = ["whaxon", "workflow", "plan", "submit-run", "--id", plan_id]
    commands = {
        "review": shlex.join(review),
        "approve_after_review": shlex.join(approve),
        "submit_after_approval": shlex.join(submit),
    }
    if supervised and mission_id:
        commands["advance_after_execution"] = shlex.join([
            "whaxon", "ai", "--supervised-advance", mission_id,
        ])
    return commands


def _handle_mode_command(mode_arg: str, data_dir: Path) -> int:
    core = Core(data_dir=data_dir)
    if mode_arg in ("", "show", "get"):
        payload = {
            **core.get_operation_mode(),
            "catalog": core.operation_mode_catalog()["modes"],
        }
        print(json.dumps(payload, indent=2, sort_keys=True))
        return 0
    try:
        updated = core.set_operation_mode(mode_arg)
    except ValueError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    print(json.dumps(updated, indent=2, sort_keys=True))
    return 0


def _handle_supervised_status(mission_id: str, data_dir: Path) -> int:
    from whaxon.core.ai_bridge import get_supervised_ai_session

    core = Core(data_dir=data_dir)
    try:
        state = get_supervised_ai_session(core, mission_id)
    except ValueError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    print(json.dumps(state, indent=2, sort_keys=True))
    return 0


def _handle_supervised_advance(
    mission_id: str, data_dir: Path, *, approve_phase: str | None = None,
) -> int:
    from whaxon.core.ai_bridge import advance_supervised_ai_session

    core = Core(data_dir=data_dir)
    try:
        result = advance_supervised_ai_session(
            core, mission_id=mission_id, approve_phase=approve_phase,
            principal_id=getpass.getuser(),
        )
    except ValueError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    output = dict(result)
    if result.get("status") == "awaiting_approval" and result.get("plan_id"):
        import uuid

        output["next_commands"] = _next_plan_commands(
            str(result["plan_id"]),
            "task-1",
            uuid.uuid4().hex[:8],
            mission_id=mission_id,
            supervised=True,
        )
    print(json.dumps(output, indent=2, sort_keys=True))
    return 0 if result.get("status") in {"awaiting_approval", "completed"} else 1


def _handle_supervised_stop(
    mission_id: str, data_dir: Path, *, reason: str = "stopped by operator",
) -> int:
    from whaxon.core.ai_bridge import stop_supervised_ai_session

    core = Core(data_dir=data_dir)
    try:
        result = stop_supervised_ai_session(core, mission_id, reason=reason)
    except ValueError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    print(json.dumps(result, indent=2, sort_keys=True))
    return 0


def _propose_v2(
    goal: str,
    target: str,
    data_dir: Path,
    *,
    mission_id: str | None = None,
    max_steps: int = 6,
) -> int:
    """Create a persisted V2 plan; this path never approves or dispatches it."""
    core = Core(data_dir=data_dir)
    try:
        mode_info = core.get_operation_mode(
            mission_id=mission_id if mission_id and core.store.get_mission(mission_id) else None,
        )
    except ValueError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    effective_mode = str(mode_info["effective_mode"])
    if effective_mode == "manual":
        print(json.dumps({
            "status": "blocked",
            "operation_mode": "manual",
            "operation_mode_source": mode_info["source"],
            "reason": (
                "operation mode is 'manual'; AI workflow proposals are disabled. "
                "Switch to 'assisted' or 'supervised' mode via "
                "'whaxon ai --mode assisted' or 'whaxon ai --mode supervised'."
            ),
            "approval_granted": False,
            "execution_submitted": False,
        }, indent=2, sort_keys=True))
        return 1

    if os.environ.get("WHAXON_AI_ENABLED", "false").strip().lower() not in (
        "1", "true", "yes",
    ):
        print(
            "V2 AI planning is disabled. Set WHAXON_AI_ENABLED=1 and configure "
            "WHAXON_AI_PROVIDER, then retry.",
            file=sys.stderr,
        )
        return 2
    provider_name = (os.environ.get("WHAXON_AI_PROVIDER") or "null").strip().lower()
    if provider_name not in ("rules", "ollama", "openai", "anthropic", "google"):
        print(
            "V2 AI planning needs WHAXON_AI_PROVIDER set to rules, ollama, "
            "openai, anthropic, or google.",
            file=sys.stderr,
        )
        return 2
    if not target:
        print(
            "V2 AI planning requires an explicit --target or a target in the goal.",
            file=sys.stderr,
        )
        return 2

    import uuid

    from whaxon.core.ai_bridge import (
        propose_v2_workflow_plan,
        start_supervised_ai_session,
    )
    from whaxon.core.workflow import WorkflowPlan

    try:
        scope = core.scope.check(target)
    except Exception as exc:
        print(f"blocked: scope evaluation failed: {exc}", file=sys.stderr)
        return 1
    if not getattr(scope, "allowed", False):
        print(
            f"blocked: target is outside current scope: "
            f"{getattr(scope, 'reason', '')}",
            file=sys.stderr,
        )
        return 1

    suffix = uuid.uuid4().hex[:12]
    resolved_mission_id = mission_id or f"ai-mission-{suffix}"
    plan_id = f"ai-plan-{suffix}"
    try:
        if core.store.get_mission(resolved_mission_id) is None:
            core.create_mission(resolved_mission_id, goal)
    except Exception as exc:
        print(f"V2 AI proposal failed: {exc}", file=sys.stderr)
        return 1

    effective_mode = str(core.get_operation_mode(mission_id=resolved_mission_id)["effective_mode"])
    if effective_mode == "supervised":
        bounded_steps = max(1, min(12, int(max_steps)))
        try:
            result = start_supervised_ai_session(
                core,
                mission_id=resolved_mission_id,
                goal=goal,
                target=target,
                max_steps=bounded_steps,
                plan_id=plan_id,
                principal_id=getpass.getuser(),
            )
        except Exception as exc:
            print(f"Supervised AI session failed: {exc}", file=sys.stderr)
            return 1
        output = dict(result)
        if result.get("status") == "awaiting_approval" and result.get("plan_id"):
            output["next_commands"] = _next_plan_commands(
                str(result["plan_id"]),
                "task-1",
                suffix,
                mission_id=resolved_mission_id,
                supervised=True,
            )
        print(json.dumps(output, indent=2, sort_keys=True))
        return 0 if result.get("status") in {"awaiting_approval", "completed"} else 1

    try:
        proposal = propose_v2_workflow_plan(
            core, mission_id=resolved_mission_id, plan_id=plan_id, goal=goal,
            target=target, step=1, history=[],
            principal_id=getpass.getuser(),
        )
    except Exception as exc:
        print(f"V2 AI proposal failed: {exc}", file=sys.stderr)
        return 1
    if proposal.get("status") != "proposed" or not isinstance(proposal.get("plan"), dict):
        print(json.dumps({
            "mission_id": resolved_mission_id,
            "operation_mode": effective_mode,
            "status": proposal.get("status", "blocked"),
            "reason": proposal.get("reason", "V2 AI proposal was not created"),
            "approval_granted": False,
            "execution_submitted": False,
        }, indent=2, sort_keys=True))
        return 1

    try:
        plan = WorkflowPlan.from_dict(proposal["plan"])
        core.save_workflow_plan(plan_id, plan)
    except Exception as exc:
        print(f"V2 AI plan could not be saved: {exc}", file=sys.stderr)
        return 1
    task_id = plan.tasks[0].id
    print(json.dumps({
        "mission_id": resolved_mission_id,
        "operation_mode": effective_mode,
        "plan_id": plan_id,
        "plan_digest": plan.digest,
        "status": "proposed",
        "approval_granted": False,
        "execution_submitted": False,
        "next_commands": _next_plan_commands(plan_id, task_id, suffix),
    }, indent=2, sort_keys=True))
    return 0


def _run_resume(run_id: str, data_dir: Path, max_steps: int, answer: str,
                user: str = "local"):
    """Acquire a per-run lock, then delegate to _resume_body."""
    lock_dir = Path(data_dir) / "locks"
    lock_dir.mkdir(parents=True, exist_ok=True)
    lock_path = lock_dir / (run_id + ".lock")
    if lock_path.exists():
        print(f"run {run_id} is already being resumed "
              f"(lock {lock_path})", file=sys.stderr)
        sys.exit(3)
    lock_path.write_text(str(os.getpid()))
    try:
        return _resume_body(run_id, data_dir, max_steps, answer, user=user)
    finally:
        try:
            lock_path.unlink()
        except Exception:
            pass


def _resume_body(run_id: str, data_dir: Path, max_steps: int, answer: str,
                 user: str = "local"):
    from whaxon.ai import ExecutorLimits
    core = Core(data_dir=data_dir)
    run = core.store.get_ai_run(run_id)
    if run is None:
        print(f"no such run: {run_id}", file=sys.stderr)
        sys.exit(1)
    goal = run.get("goal") or ""
    steps = run.get("steps") or []
    # Record the CLI answer in the approvals table so the CLI and
    # the web UI share one audit trail.
    try:
        next_seq = len(steps) + 1
        core.store.add_approval(run_id, next_seq, user, answer, "cli --resume")
    except Exception:
        pass
    if not steps:
        print(f"run {run_id} has no steps to resume from", file=sys.stderr)
        sys.exit(1)

    # Build initial history from stored steps, converting each step's
    # action/result dicts back into ActionResult objects.
    initial: list[ActionResult] = []
    for s in steps:
        action = Action(**{k: v for k, v in (s.get("action") or {}).items()
                           if k in ("kind", "tool_id", "target", "extra_args",
                                    "rationale", "confidence", "ai_source",
                                    "proposed_phase", "session_id")})
        result = ActionResult(action=action,
                              ok=bool(s.get("result", {}).get("ok")),
                              job_id=s.get("result", {}).get("job_id"),
                              summary=s.get("result", {}).get("summary", ""),
                              findings=s.get("result", {}).get("findings") or [],
                              error=s.get("result", {}).get("error", ""))

        # The last stored step should be the ask_human that paused the run.
        # Convert it to the synthetic ack the loop expects, using the
        # supplied --answer, so the loop's next step sees the human's reply.
        if s is steps[-1] and action.kind == "ask_human":
            initial.append(result)
            ack = ActionResult(
                action=Action.stop(
                    rationale=f"human answered: {answer!r}",
                    ai_source="human"),
                ok=True,
                summary=answer,
            )
            initial.append(ack)
        else:
            initial.append(result)

    # The next real step number is len(initial) + 1 (the loop computes it).

    is_auto = bool(run.get("auto"))

    if is_auto:
        _ask = _make_auto_ask()
    else:
        async def _ask(action: Action) -> str:
            return await asyncio.to_thread(_stdin_ask_human, action)

    _subscribe_job_output(core)
    ex = build_executor(core, limits=ExecutorLimits(max_steps=max_steps),
                        on_action=lambda a: None,
                        ask_human=_ask, ai_run_id=run_id)

    ex.on_consecutive_failures = lambda n: core.store.set_ai_run_consecutive_failures(
        run_id, n)

    step_counter = {"n": len(initial)}

    def on_action(a):
        step_counter["n"] += 1
        _print_action(a, step_counter["n"])

    def on_result(r):
        _print_result(r)
        core.store.append_ai_run_step(
            run_id, step_counter["n"], r.action.to_dict(), r.to_dict(),
        )

    ex.on_action = on_action
    ex.on_result = on_result

    print(f"resume: {run_id}")
    print(f"goal:   {goal}")
    print(f"answer: {answer!r}")
    print()
    try:
        resume_state = {"consecutive_failures":
                        int(run.get("consecutive_failures") or 0)}
        history: list[ActionResult] = run_sync(ex.run(goal, job_id_prefix=run_id,
                                                      initial_history=initial,
                                                      resume_state=resume_state))
    except Exception as e:
        core.store.set_ai_run_finished(run_id, status="error", error=repr(e))
        raise
    _finalise(core, run_id, history, ex)
    print()
    print(f"done: {len(history)} step(s)")


def main(args: list[str] | None = None) -> None:
    args = list(sys.argv[2:] if args is None else args)
    if not args or args[0] in ("-h", "--help"):
        print('usage: whaxon ai "<goal>" [--data DIR] [--target HOST] [--mission-id ID] [--max-steps N]')
        print('       whaxon ai --mode [show|manual|assisted|supervised] [--data DIR]')
        print('       whaxon ai --supervised-status <mission_id> [--data DIR]')
        print('       whaxon ai --supervised-advance <mission_id> [--approve-phase PHASE] [--data DIR]')
        print('       whaxon ai --supervised-stop <mission_id> [--reason TEXT] [--data DIR]')
        print('       whaxon ai --approvals <run_id> [--data DIR]  (read-only legacy history)')
        return

    data_dir = Path(os.environ.get("WHAXON_DATA", "data"))
    max_steps = 6
    target_lock = None
    mission_id: str | None = None
    mode_arg: str | None = None
    supervised_status_id: str | None = None
    supervised_advance_id: str | None = None
    supervised_stop_id: str | None = None
    approve_phase: str | None = None
    stop_reason: str = "stopped by operator"
    resume_id: str | None = None
    answer: str | None = None
    user: str = "local"
    approvals_id: str | None = None
    override: bool = False
    auto: bool = False
    verbose: bool = False
    legacy: bool = False
    goal: str | None = None

    i = 0
    while i < len(args):
        if args[i] == "--data" and i + 1 < len(args):
            data_dir = Path(args[i + 1]); i += 2
        elif args[i] == "--max-steps" and i + 1 < len(args):
            max_steps = int(args[i + 1]); i += 2
        elif args[i] == "--target" and i + 1 < len(args):
            target_lock = args[i + 1]; i += 2
        elif args[i] == "--mission-id" and i + 1 < len(args):
            mission_id = args[i + 1]; i += 2
        elif args[i] == "--mode":
            if i + 1 < len(args) and not args[i + 1].startswith("--"):
                mode_arg = args[i + 1]; i += 2
            else:
                mode_arg = "show"; i += 1
        elif args[i] == "--supervised-status" and i + 1 < len(args):
            supervised_status_id = args[i + 1]; i += 2
        elif args[i] == "--supervised-advance" and i + 1 < len(args):
            supervised_advance_id = args[i + 1]; i += 2
        elif args[i] == "--supervised-stop" and i + 1 < len(args):
            supervised_stop_id = args[i + 1]; i += 2
        elif args[i] == "--approve-phase" and i + 1 < len(args):
            approve_phase = args[i + 1]; i += 2
        elif args[i] == "--reason" and i + 1 < len(args):
            stop_reason = args[i + 1]; i += 2
        elif args[i] == "--resume" and i + 1 < len(args):
            resume_id = args[i + 1]; i += 2
        elif args[i] == "--answer" and i + 1 < len(args):
            answer = args[i + 1]; i += 2
        elif args[i] == "--user" and i + 1 < len(args):
            user = args[i + 1]; i += 2
        elif args[i] == "--override":
            override = True; i += 1
        elif args[i] == "--auto":
            auto = True; i += 1
        elif args[i] == "--verbose":
            verbose = True; i += 1
        elif args[i] == "--legacy":
            legacy = True; i += 1
        elif args[i] == "--approvals" and i + 1 < len(args):
            approvals_id = args[i + 1]; i += 2
        elif not args[i].startswith("--") and goal is None:
            goal = args[i]; i += 1
        else:
            i += 1

    if "--objectives" in args:
        import json as _json

        from whaxon.ai.objectives import parse_verb, terminal_phase

        idx = args.index("--objectives")
        obj_goal = args[idx + 1] if idx + 1 < len(args) else "discover attack surface"
        print(_json.dumps({"goal": obj_goal, "verb": parse_verb(obj_goal), "terminal_phase": terminal_phase(obj_goal)}, indent=2))
        return
    if "--telemetry" in args:
        import json as _json

        from whaxon.ai.telemetry_measurement import measure_ai_efficiency

        print(_json.dumps(measure_ai_efficiency(total_tokens_in=0, total_tokens_out=0, total_usd=0.0, steps=0, max_context_tokens=128000), indent=2))
        return

    if legacy or resume_id is not None:
        print(
            "legacy autonomous AI execution and resume are retired; no action "
            "was dispatched. Create a V2 proposal, review it, and approve its "
            "exact plan before execution.",
            file=sys.stderr,
        )
        sys.exit(2)

    if auto:
        _flag = (os.environ.get("WHAXON_AI_AUTO_ALLOW") or "").strip().lower()
        if _flag not in ("1", "true", "yes"):
            print("--auto requires WHAXON_AI_AUTO_ALLOW=1", file=sys.stderr)
            sys.exit(2)
        from whaxon.ai.auto_answers import warn_high_risk
        for _p in warn_high_risk():
            print(f"[auto] WARNING: high-risk phase {_p!r} is in "
                  f"WHAXON_AI_AUTO_PHASES", file=sys.stderr)
        max_steps = int(os.environ.get("WHAXON_AI_AUTO_MAX_STEPS", "50"))

    if mode_arg is not None:
        sys.exit(_handle_mode_command(mode_arg, data_dir))

    if supervised_status_id is not None:
        sys.exit(_handle_supervised_status(supervised_status_id, data_dir))

    if supervised_advance_id is not None:
        sys.exit(
            _handle_supervised_advance(
                supervised_advance_id, data_dir, approve_phase=approve_phase,
            )
        )

    if supervised_stop_id is not None:
        sys.exit(
            _handle_supervised_stop(
                supervised_stop_id, data_dir, reason=stop_reason,
            )
        )

    if approvals_id is not None:
        _run_show_approvals(approvals_id, data_dir)
        return

    if (resume_id is not None or goal is not None) and not legacy:
        if resume_id is not None:
            print(
                "--resume operates on legacy AI-run state; pass --legacy to "
                "resume it. New AI goals create V2 review plans by default.",
                file=sys.stderr,
            )
            sys.exit(2)
        if auto:
            print("--auto is available only with explicit --legacy", file=sys.stderr)
            sys.exit(2)

    if resume_id is not None:
        if override:
            user = user + "+override"
        if answer is None:
            core = Core(data_dir=data_dir)
            last = core.store.last_approval(resume_id)
            if last is None:
                print("--resume requires --answer <text> "
                      "(no prior approval found)", file=sys.stderr)
                sys.exit(2)
            answer = last["answer"]
        _run_resume(resume_id, data_dir, max_steps, answer, user=user)
        return

    if goal is None:
        print('usage: whaxon ai "<goal>" [--data DIR] [--target HOST]')
        return

    if target_lock is None:
        from whaxon.core.targets import extract_target
        target_lock = extract_target(goal)
    if not legacy:
        sys.exit(
            _propose_v2(
                goal,
                target_lock or "",
                data_dir,
                mission_id=mission_id,
                max_steps=max_steps,
            )
        )
    _run_fresh(goal, data_dir, max_steps, target_lock, auto=auto, verbose=verbose)
