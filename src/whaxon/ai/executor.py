"""Executor: the deterministic half of the planner/executor split.

This module is the ONLY place where an AI-proposed Action can become
a real tool invocation. It validates every Action against the
catalog and scope, and refuses anything that does not comply.

Design rules:
  1. The executor imports from whaxon.core — the reverse is forbidden.
  2. Validation happens *before* the runner is called.
  3. Every executed Action is persisted with actor=ai and the prompt.
  4. ask_human and stop produce no side effects.
"""
from __future__ import annotations

from collections.abc import Awaitable, Callable, Iterable
from dataclasses import dataclass
from typing import Protocol

from .actions import Action, ActionResult
from .agent import DEFAULT_MAX_STEPS, DEFAULT_MIN_CONFIDENCE, Agent


@dataclass
class ExecutorLimits:
    max_steps: int = DEFAULT_MAX_STEPS
    max_wall_seconds: float = 900.0
    min_confidence: float = DEFAULT_MIN_CONFIDENCE


class ExecutorError(RuntimeError):
    pass


class EngineV2ExecutionService(Protocol):
    """The only execution boundary available to the AI executor.

    Implementations live at the Core boundary and must create an immutable
    WorkflowPlan. They must not execute a provider, grant approval, or enqueue
    a run. The durable workflow scheduler owns those operations.
    """

    async def submit_action(
        self, action: Action, *, goal: str, job_id_prefix: str, step: int,
        phase: str,
    ) -> ActionResult: ...


class Executor:
    """Drives the plan/validate/run loop.

    The Executor never receives a runner callable. It receives one typed V2
    submission service. The service creates an unapproved WorkflowPlan and
    returns a pending result; only the durable workflow scheduler can execute.

    Read-only planner callbacks remain injectable:
        catalog_lookup(tool_id) -> dict | None
        scope_check(target) -> tuple[bool, str]
        get_findings(job_id) -> list[dict]
    """

    def __init__(
        self,
        agent: Agent,
        catalog_lookup: Callable[[str], dict | None],
        scope_check: Callable[[str], tuple[bool, str]],
        execution_service: EngineV2ExecutionService | None = None,
        get_findings: Callable[[str], list[dict]] | None = None,
        catalog_all: Callable[[], Iterable[dict]] | None = None,
        scope_summary: Callable[[], dict] | None = None,
        get_job: Callable[[str], dict | None] | None = None,
        limits: ExecutorLimits | None = None,
        on_action: Callable[[Action], None] | None = None,
        on_result: Callable[[ActionResult], None] | None = None,
        target_lock: str | None = None,
        ask_human: Callable[[Action], Awaitable[str]] | None = None,
        ask_human_source: str = "human",
        phase_get: Callable[[], str] | None = None,
        phase_set: Callable[[str], None] | None = None,
        scope_policy: str = "strict",
        session_check: Callable[[str], bool] | None = None,
        session_target_lookup: Callable[[str], str | None] | None = None,
        prior_runs_get: Callable[[str], dict] | None = None,
        on_consecutive_failures: Callable[[int], None] | None = None,
        run_tool: Callable[..., object] | None = None,
    ) -> None:
        self.agent = agent
        self.catalog_lookup = catalog_lookup
        self.scope_check = scope_check
        # ``run_tool`` is retained as a constructor-only compatibility shim for
        # older integrations.  It is deliberately never invoked: all execution
        # must cross the Engine V2 submission boundary.  This lets stale clients
        # fail at execution time with a safe result while they migrate, rather
        # than silently reintroducing direct provider dispatch.
        del run_tool
        if execution_service is not None and not hasattr(execution_service, "submit_action"):
            raise TypeError("execution_service must expose submit_action")
        self.execution_service = execution_service
        self.get_findings = get_findings or (lambda _job_id: [])
        self.get_job = get_job or (lambda jid: None)
        self.catalog_all = catalog_all or (lambda: ())
        self.scope_summary = scope_summary or (lambda: {})
        self.limits = limits or ExecutorLimits()
        self.target_lock = target_lock or None
        self.ask_human = ask_human
        self.ask_human_source = ask_human_source
        self.phase_get = phase_get or (lambda: "recon")
        self.phase_set = phase_set or (lambda p: None)
        self.scope_policy = scope_policy
        # A caller that omits an authoritative session validator has no
        # evidence that a session is admitted. Never treat missing validation
        # as authorization; production bridges supply an explicit checker.
        self.session_check = session_check if session_check is not None else (lambda _sid: False)
        self.session_target_lookup = session_target_lookup
        self.prior_runs_get = prior_runs_get or (lambda g: {})
        self.on_consecutive_failures = on_consecutive_failures or (lambda n: None)
        self.max_consecutive_failures = 2
        self.on_action = on_action or (lambda a: None)
        self.on_result = on_result or (lambda r: None)

    async def run(self, goal: str, job_id_prefix: str = "ai",
                  target_lock: str | None = None,
                  initial_history: list[ActionResult] | None = None,
                  resume_state: dict | None = None,
                  planner_context: dict | None = None,
                  ) -> list[ActionResult]:
        """Execute the loop until stop, ask_human, budget, or error."""
        self._current_goal = goal
        audit = self.agent.audit(goal)
        if not audit.get("feasible", False):
            return [ActionResult(
                action=Action.stop(rationale=f"prompt not feasible: {audit.get(chr(39)+chr(39))}"),
                ok=False,
                error=audit.get("reason", "rejected by provider audit"),
            )]

        if target_lock is not None:
            self.target_lock = target_lock
        history: list[ActionResult] = list(initial_history or [])
        consecutive_failures = 0
        if resume_state:
            consecutive_failures = int(resume_state.get("consecutive_failures", 0) or 0)
        start_step = len(history) + 1
        for step in range(start_step, self.limits.max_steps + 1):
            action = self.agent.next_action(
                goal=goal,
                history=[r.to_dict() for r in history],
                catalog=[dict(t) for t in self.catalog_all()],
                scope_summary=self.scope_summary(),
                step=step,
                phase=self.phase_get(),
                prior_runs=self._prior_runs_for(goal),
                planner_context=planner_context,
            )
            self.on_action(action)

            if action.kind == "stop":
                result = ActionResult(action=action, ok=True,
                                      summary=action.rationale)
                history.append(result)
                self.on_result(result)
                return history

            if action.kind == "ask_human":
                result = ActionResult(action=action, ok=True,
                                      summary=action.rationale)
                history.append(result)
                self.on_result(result)
                if self.ask_human is None:
                    return history
                answer = await self.ask_human(action)
                ack = ActionResult(
                    action=Action.stop(
                        rationale=f"human answered: {answer!r}",
                        ai_source=self.ask_human_source),
                    ok=True,
                    summary=answer,
                )
                history.append(ack)
                self.on_result(ack)
                if (action.proposed_phase
                        and answer.strip().lower() not in ("y", "yes")):
                    stop = ActionResult(
                        action=Action.stop(
                            rationale=f"phase transition denied by user; stopping ({answer!r})",
                            ai_source=self.ask_human_source),
                        ok=True,
                        summary="stopped by user at phase transition",
                    )
                    history.append(stop)
                    self.on_result(stop)
                    break
                if action.proposed_phase and answer.strip().lower() in ("y", "yes"):
                    from .phases import PHASES, is_valid
                    if not is_valid(action.proposed_phase):
                        nack = ActionResult(
                            action=Action.stop(
                                rationale=f"rejected invalid phase: {action.proposed_phase!r}",
                                ai_source=self.ask_human_source),
                            ok=False,
                            error=f"invalid phase {action.proposed_phase!r}; valid: {list(PHASES)}",
                        )
                        history.append(nack)
                        self.on_result(nack)
                    else:
                        self.phase_set(action.proposed_phase)
                        tx = ActionResult(
                            action=Action.stop(
                                rationale=f"phase transitioned to {action.proposed_phase}",
                                ai_source=self.ask_human_source),
                            ok=True,
                            summary=action.proposed_phase,
                        )
                        history.append(tx)
                        self.on_result(tx)
                continue

            if action.kind != "run_tool":
                result = ActionResult(action=action, ok=False,
                                      error=f"unknown action kind: {action.kind}")
                history.append(result)
                self.on_result(result)
                continue

            result = await self._validate_and_run(action, job_id_prefix, step, history)
            history.append(result)
            self.on_result(result)
            if result.pending_approval:
                return history
            if result.ok:
                consecutive_failures = 0
                self._persist_failures(consecutive_failures)
            else:
                consecutive_failures += 1
                self._persist_failures(consecutive_failures)
                if consecutive_failures >= self.max_consecutive_failures:
                    halt = ActionResult(
                        action=Action.stop(
                            rationale=f"halting: {consecutive_failures} consecutive failed steps",
                            ai_source=self.agent.provider.name),
                        ok=True,
                        summary="halting on stagnation",
                    )
                    history.append(halt)
                    self.on_result(halt)
                    return history

        return history

    def _persist_failures(self, n: int) -> None:
        try:
            self.on_consecutive_failures(n)
        except Exception:
            pass

    async def _submit_action(self, action: Action, job_id_prefix: str,
                             step: int) -> ActionResult:
        if self.execution_service is None:
            return ActionResult(
                action=action,
                ok=False,
                error="Engine V2 execution service is required; proposal not submitted",
            )
        return await self.execution_service.submit_action(
            action,
            goal=self._current_goal,
            job_id_prefix=job_id_prefix,
            step=step,
            phase=self.phase_get() or "",
        )


    def _prior_runs_for(self, goal: str) -> dict:
        """Pass the goal to the injected callable; the bridge extracts the target."""
        try:
            return self.prior_runs_get(goal) or {}
        except Exception:
            return {}


    def _already_ran(self, action, history):
        """Block both successful and failed repeats of the same action."""
        for r in history:
            a = r.action
            if (a.kind == 'run_tool'
                    and a.tool_id == action.tool_id
                    and a.capability_id == action.capability_id
                    and a.target == action.target
                    and a.session_id == action.session_id):
                return True
        return False

    async def _validate_and_run(self, action: Action, job_id_prefix: str,
                                step: int, history) -> ActionResult:
        # A planner is an untrusted source even if it constructs Action
        # instances directly. Reject malformed typed fields before invoking
        # catalog, authorization, scope or proposal callbacks.
        if not isinstance(action.inputs, dict):
            return ActionResult(
                action=action, ok=False,
                error="AI proposal inputs must be a JSON object",
            )
        import json
        try:
            encoded_inputs = json.dumps(
                action.inputs, ensure_ascii=False, allow_nan=False,
                separators=(",", ":"),
            )
        except (ValueError, TypeError, OverflowError, RecursionError):
            return ActionResult(
                action=action, ok=False,
                error="AI proposal inputs must be finite JSON data",
            )
        if len(encoded_inputs.encode("utf-8")) > 65536:
            return ActionResult(
                action=action, ok=False,
                error="AI proposal inputs exceed the 64 KiB limit",
            )
        if any(
            value is not None and (not isinstance(value, str) or not value.strip() or value != value.strip())
            for value in (action.tool_id, action.capability_id, action.session_id)
        ):
            return ActionResult(
                action=action, ok=False,
                error="AI proposal identifiers must be non-empty strings",
            )
        if action.target is not None and (
            not isinstance(action.target, str) or not action.target.strip() or action.target != action.target.strip()
        ):
            return ActionResult(
                action=action, ok=False,
                error="AI proposal target must be normalized non-empty text",
            )
        if any(
            isinstance(value, str) and ("\x00" in value or len(value) > 2048)
            for value in (action.tool_id, action.capability_id, action.session_id, action.target)
        ):
            return ActionResult(
                action=action, ok=False,
                error="AI proposal identifier or target exceeds allowed limits",
            )
        if not action.tool_id and not action.capability_id:
            return ActionResult(action=action, ok=False,
                                error="typed proposal without tool_id or capability_id")
        tool = self.catalog_lookup(action.tool_id) if action.tool_id else None
        if action.tool_id and tool is None:
            return ActionResult(action=action, ok=False,
                                error=f"tool not in catalog: {action.tool_id}")
        # Apply the same untrusted-argument boundary to both target and
        # session-scoped proposals before any V2 submission.
        if not isinstance(action.extra_args, str) or action.extra_args.strip():
            return ActionResult(
                action=action,
                ok=False,
                error=(
                    "AI-supplied extra_args are disabled: free-form tool arguments can "
                    "introduce secondary targets or bypass scope enforcement. Use the "
                    "catalog's predefined typed inputs."
                ),
            )
        def _host_only(t: str) -> str:
            from ipaddress import ip_address

            if not t:
                return t
            # Session URIs are identities, not hostnames. Never strip or
            # reinterpret their adapter-qualified payloads.
            if t.startswith(("session:", "ssh:", "smb:", "wmi:")):
                return t
            if t.startswith("["):
                end = t.find("]")
                if end > 0 and (
                    end == len(t) - 1
                    or (t[end + 1:].startswith(":") and t[end + 2:].isdigit())
                ):
                    t = t[1:end]
            elif t.count(":") == 1:
                head, tail = t.rsplit(":", 1)
                if tail.isdigit():
                    t = head
            try:
                return ip_address(t).compressed
            except ValueError:
                return t.lower().rstrip(".")
        # Session path: target is None, session_id is set.
        if action.session_id:
            if action.target:
                return ActionResult(
                    action=action, ok=False,
                    error="session action must not also set target",
                )
            if tool is not None and (tool.get("transport") or "cli") not in {
                "msf_session", "ssh", "smb", "wmi", "msf_rpc_loopback",
            }:
                return ActionResult(
                    action=action, ok=False,
                    error=f"tool {action.tool_id} is not session-scoped",
                )
            if not self.session_check(action.session_id):
                return ActionResult(
                    action=action, ok=False,
                    error=f"session {action.session_id} not found",
                )
            if self.target_lock is not None:
                # Session IDs are not targets. Resolve the authenticated
                # session's peer before comparing it with the operator lock.
                try:
                    peer = (
                        self.session_target_lookup(action.session_id)
                        if self.session_target_lookup is not None else None
                    )
                except Exception:
                    peer = None
                if not isinstance(peer, str) or not peer or (
                    _host_only(peer) != _host_only(self.target_lock)
                ):
                    return ActionResult(
                        action=action, ok=False,
                        error="session target mismatch or unverifiable session peer",
                    )
            if self._already_ran(action, history):
                return ActionResult(
                    action=action, ok=False,
                    error="repeated session action; already run successfully",
                )
            # Session actions are submitted as typed V2 proposals. The
            # scheduler, not this planner loop, owns session authorization and
            # transport execution.
            return await self._submit_action(action, job_id_prefix, step)
        if not action.target:
            return ActionResult(action=action, ok=False,
                                error="run_tool without target")
        if (self.target_lock is not None
                and _host_only(action.target) != _host_only(self.target_lock)):
            return ActionResult(
                action=action, ok=False,
                error=("target mismatch: goal locks target to "
                       + repr(self.target_lock) + " but action proposed "
                       + repr(action.target)),
            )
        allowed, reason = self.scope_check(action.target)
        if not allowed:
            return ActionResult(action=action, ok=False,
                                error=f"out of scope: {reason}")
        if self._already_ran(action, history):
            return ActionResult(
                action=action, ok=False,
                error='repeated action; already run successfully',
            )
        return await self._submit_action(action, job_id_prefix, step)
