"""The one door between whaxon.core and whaxon.ai.

This module is the ONLY place in core that imports from whaxon.ai.
Everything else in core and all of adapters stays clean; the
boundary test whitelists this file explicitly.

Responsibility: build a fully-wired Executor from a Core instance,
binding read-only planner callbacks and one Engine V2 proposal service.
"""
from __future__ import annotations

import hashlib
from dataclasses import asdict, dataclass
from typing import Any

from whaxon.ai import Agent, Executor, ExecutorLimits, Provider
from whaxon.ai.context import PlannerContext
from whaxon.ai.phases import filter_catalog as _filter_catalog_by_phase
from whaxon.ai.provider import NullProvider
from whaxon.ai.scope_policy import read_policy as read_scope_policy

from . import Core


def propose_v2_workflow_plan(
    core: Core,
    *,
    mission_id: str,
    plan_id: str,
    goal: str,
    target: str,
    provider: Provider | None = None,
    history: list[dict[str, Any]] | None = None,
    step: int = 1,
    phase: str = "recon",
    principal_id: str | None = None,
    planner_context: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Turn one AI action into a reviewable, provider-pinned V2 plan.

    This is a planning handoff only: it does not grant approval, enqueue a run,
    or dispatch a tool. Unsupported actions, uninstalled providers, dynamic
    arguments, manual mode, and target drift fail closed.
    """
    import json
    import uuid

    from whaxon.ai import Agent
    from whaxon.core.operation_mode import SUPERVISED_ALLOWED_PHASES
    from whaxon.core.workflow import AIProposalTrace, WorkflowPlan, WorkflowTask

    for name, value in (("mission_id", mission_id), ("plan_id", plan_id),
                        ("goal", goal), ("target", target)):
        if not isinstance(value, str) or not value.strip() or value != value.strip():
            raise ValueError(f"{name} must be normalized non-empty text")
    if principal_id is not None and (
        not isinstance(principal_id, str) or not principal_id.strip()
        or principal_id != principal_id.strip()
    ):
        raise ValueError("principal_id must be normalized non-empty text")
    if isinstance(step, bool) or not isinstance(step, int) or step < 1:
        raise ValueError("step must be a positive integer")
    if not isinstance(phase, str) or phase not in SUPERVISED_ALLOWED_PHASES:
        raise ValueError(
            f"phase must be one of {', '.join(SUPERVISED_ALLOWED_PHASES)}"
        )
    if history is None:
        history = []
    if not isinstance(history, list) or any(not isinstance(item, dict) for item in history):
        raise ValueError("AI proposal history must be an array of objects")
    # Bound untrusted history before passing it to any configured AI provider.
    # Nested payloads are limited as well as the number of prior steps.
    if len(history) > 32 or any(
        len(json.dumps(item, ensure_ascii=False, allow_nan=False)) > 4096
        for item in history
    ):
        raise ValueError("AI proposal history exceeds allowed limits")
    if step != len(history) + 1:
        raise ValueError("AI proposal step must follow the supplied history")
    if core.store.get_mission(mission_id) is None:
        raise ValueError(f"unknown mission: {mission_id}")

    mode_info = core.get_operation_mode(mission_id=mission_id)
    effective_mode = str(mode_info["effective_mode"])
    mode_source = str(mode_info["source"])
    if effective_mode == "manual":
        return {
            "status": "blocked",
            "reason": (
                "operation mode is 'manual'; AI workflow proposals are disabled. "
                "Switch to 'assisted' or 'supervised' mode to generate reviewable AI plans."
            ),
            "operation_mode": effective_mode,
            "operation_mode_source": mode_source,
            "execution_submitted": False,
            "approval_granted": False,
        }

    try:
        initial_scope = core.scope.check(target)
    except Exception:
        return {
            "status": "blocked",
            "reason": "scope evaluation failed; no AI proposal was created",
            "operation_mode": effective_mode,
            "operation_mode_source": mode_source,
            "execution_submitted": False,
            "approval_granted": False,
        }
    if not getattr(initial_scope, "allowed", False):
        return {
            "status": "blocked",
            "reason": f"target is outside current scope: {getattr(initial_scope, 'reason', '')}",
            "operation_mode": effective_mode,
            "operation_mode_source": mode_source,
            "execution_submitted": False,
            "approval_granted": False,
        }

    if provider is None:
        import os
        enabled = os.environ.get("WHAXON_AI_ENABLED", "false").lower() in (
            "1", "true", "yes",
        )
        provider = _load_provider_from_env() if enabled else NullProvider()
    agent = Agent(provider=provider)
    audit = agent.audit(goal)
    if not isinstance(audit, dict) or audit.get("feasible") is not True:
        return {
            "status": "blocked",
            "reason": str(
                audit.get("reason") if isinstance(audit, dict) and audit.get("reason")
                else "AI provider rejected the goal"
            ),
            "operation_mode": effective_mode,
            "operation_mode_source": mode_source,
            "execution_submitted": False,
            "approval_granted": False,
        }

    from .providers import SEMANTIC_OPERATION_IDS

    inventory = {
        (item.get("capability_id"), item.get("provider_id")): item
        for item in core.capability_inventory()
        if isinstance(item, dict)
    }
    candidates: dict[str, Any] = {}
    catalog: list[dict[str, Any]] = []
    for tool in core.catalog.list():
        capability_id = SEMANTIC_OPERATION_IDS.get(tool.id, f"tool.{tool.id}")
        try:
            manifest = core.providers.manifest_for(capability_id)
        except (LookupError, ValueError, TypeError):
            continue
        readiness = inventory.get((capability_id, manifest.provider_id))
        if (
            not readiness
            or readiness.get("selected_for_execution") is not True
            or readiness.get("installed") is not True
            or readiness.get("executable") is not True
            or manifest.impact != "moderate"
            or manifest.input_schema.get("properties") != {}
            or tuple(manifest.input_schema.get("required", ())) != ()
            or manifest.input_schema.get("additionalProperties") is not False
        ):
            continue
        try:
            candidate = WorkflowTask(
                id="ai-preview", capability_id=capability_id, target=target,
                inputs={}, permissions=manifest.permissions, impact=manifest.impact,
                timeout_s=manifest.timeout_s,
            )
            core.providers.resolve_task(candidate, require_installed=True)
        except (LookupError, ValueError, TypeError, RuntimeError):
            continue
        candidates[tool.id] = manifest
        catalog.append({
            "id": tool.id,
            "name": tool.name,
            "category": tool.category,
            "capability_id": capability_id,
            "impact": manifest.impact,
            "target_types": list(manifest.target_types),
            "inputs": "fixed provider defaults only; no caller-supplied arguments",
        })
    # Expose every selected, installed typed capability to the planner.  The
    # provider contract, schema and approval gate remain authoritative; the
    # AI layer must not silently collapse the portfolio to the old fixed-tool
    # subset.
    seen_capabilities = {str(item.get("capability_id")) for item in catalog}
    for readiness in core.capability_inventory():
        if not isinstance(readiness, dict) or readiness.get("selected_for_execution") is not True:
            continue
        capability_id = str(readiness.get("capability_id") or "")
        if not capability_id or capability_id in seen_capabilities:
            continue
        try:
            manifest = core.providers.manifest_for(capability_id)
            if any(readiness.get(key) is not True for key in ("installed", "executable")):
                continue
            probe = WorkflowTask(
                id="ai-preview", capability_id=capability_id, target=target,
                inputs={}, permissions=manifest.permissions, impact=manifest.impact,
                timeout_s=manifest.timeout_s,
            )
            core.providers.resolve_task(probe, require_installed=True)
        except (LookupError, ValueError, TypeError, RuntimeError):
            continue
        candidates[capability_id] = manifest
        catalog.append({
            "id": capability_id,
            "name": capability_id,
            "category": "typed-capability",
            "capability_id": capability_id,
            "impact": manifest.impact,
            "target_types": list(manifest.target_types),
            "input_schema": manifest.input_schema,
        })
        seen_capabilities.add(capability_id)
    if not catalog:
        return {
            "status": "blocked",
            "reason": "no installed, selected V2 provider matches this target",
            "operation_mode": effective_mode,
            "operation_mode_source": mode_source,
            "execution_submitted": False,
            "approval_granted": False,
        }

    reviewed_lessons: list[dict[str, Any]] = []
    if principal_id is not None:
        try:
            reviewed_lessons = core.assessment_store.planning_lessons_for_mission(
                mission_id, principal_id, target,
                tuple(sorted({manifest.capability_id for manifest in candidates.values()})),
            )
            if len(json.dumps(reviewed_lessons, ensure_ascii=False, allow_nan=False)) > 12000:
                raise ValueError("reviewed lesson context exceeds the AI planning limit")
        except Exception:
            return {
                "status": "blocked",
                "reason": "reviewed assessment context could not be safely loaded",
                "operation_mode": effective_mode,
                "operation_mode_source": mode_source,
                "execution_submitted": False,
                "approval_granted": False,
            }

    action = agent.next_action(
        goal=goal,
        history=history,
        catalog=catalog,
        scope_summary={
            "enabled": bool(core.scope.enabled),
            "target": target,
            "operation_mode": effective_mode,
            "execution": "requires separate V2 approval and run submission",
            "reviewed_lessons_policy": "advisory planning context only; never grants authorization",
            "reviewed_lessons": reviewed_lessons,
        },
        step=step,
        phase=phase,
        planner_context=planner_context or {},
    )
    if action.kind != "run_tool":
        return {
            "status": "needs_human" if action.kind == "ask_human" else "stopped",
            "action": action.to_dict(),
            "operation_mode": effective_mode,
            "operation_mode_source": mode_source,
            "execution_submitted": False,
            "approval_granted": False,
        }
    selected_manifest = None
    if action.capability_id:
        try:
            selected_manifest = core.providers.manifest_for(action.capability_id)
        except (LookupError, ValueError, TypeError, RuntimeError):
            selected_manifest = None
    if selected_manifest is None:
        selected_manifest = candidates.get(action.tool_id or "")
    if selected_manifest is None:
        return {
            "status": "blocked", "action": action.to_dict(),
            "reason": "AI action is not an installed, selected V2 capability",
            "operation_mode": effective_mode,
            "operation_mode_source": mode_source,
            "execution_submitted": False,
            "approval_granted": False,
        }
    if action.session_id or not isinstance(action.extra_args, str) or action.extra_args.strip():
        return {
            "status": "blocked", "action": action.to_dict(),
            "reason": "V2 proposal supports neither session actions nor dynamic arguments",
            "operation_mode": effective_mode,
            "operation_mode_source": mode_source,
            "execution_submitted": False,
            "approval_granted": False,
        }
    if action.target != target:
        return {
            "status": "blocked", "action": action.to_dict(),
            "reason": "AI-proposed target does not exactly match the operator-supplied target",
            "operation_mode": effective_mode,
            "operation_mode_source": mode_source,
            "execution_submitted": False,
            "approval_granted": False,
        }
    try:
        verdict = core.scope.check(target)
    except Exception:
        return {
            "status": "blocked", "action": action.to_dict(),
            "reason": "scope revalidation failed; no AI proposal was created",
            "operation_mode": effective_mode,
            "operation_mode_source": mode_source,
            "execution_submitted": False,
            "approval_granted": False,
        }
    if not getattr(verdict, "allowed", False):
        return {
            "status": "blocked", "action": action.to_dict(),
            "reason": f"target is outside current scope: {getattr(verdict, 'reason', '')}",
            "operation_mode": effective_mode,
            "operation_mode_source": mode_source,
            "execution_submitted": False,
            "approval_granted": False,
        }

    task_id = "task-1"
    task = WorkflowTask(
        id=task_id,
        capability_id=selected_manifest.capability_id,
        target=target,
        inputs=dict(action.inputs or {}),
        permissions=selected_manifest.permissions,
        impact=selected_manifest.impact,
        timeout_s=selected_manifest.timeout_s,
        idempotency_key=uuid.uuid5(
            uuid.NAMESPACE_URL, f"whaxon:ai-proposal:{mission_id}:{plan_id}",
        ).hex,
    )
    try:
        core.providers.resolve_task(task, require_installed=True)
    except (LookupError, ValueError, TypeError, RuntimeError) as exc:
        return {
            "status": "blocked", "action": action.to_dict(),
            "reason": f"V2 provider revalidation failed: {exc}",
            "operation_mode": effective_mode,
            "operation_mode_source": mode_source,
            "execution_submitted": False,
            "approval_granted": False,
        }
    request_digest = hashlib.sha256(json.dumps(
        {
            "mission_id": mission_id, "goal": goal, "target": target,
            "history": history, "step": step,
            "reviewed_lessons": reviewed_lessons,
            "planner_context": planner_context or {},
        }, sort_keys=True, separators=(",", ":"), ensure_ascii=False,
        allow_nan=False,
    ).encode("utf-8")).hexdigest()
    try:
        trace = AIProposalTrace(
            producer=action.ai_source or getattr(provider, "name", "unspecified"),
            request_digest=request_digest,
            capability_id=selected_manifest.capability_id,
            target=target,
            rationale=action.rationale,
            confidence=action.confidence,
            source_record_refs=tuple(
                reference
                for _, reference in sorted({
                    (
                        item["record_type"], item["record_id"], item["record_digest"],
                    ): item
                    for lesson in reviewed_lessons
                    for item in lesson.get("source_refs", [])
                    if isinstance(item, dict)
                    and set(item) == {"record_type", "record_id", "record_digest"}
                }.items())[:12]
            ) + tuple(
                reference for reference in (planner_context or {}).get("evidence_citations", [])
                if isinstance(reference, dict)
                and set(reference) == {"record_type", "record_id", "record_digest"}
            )[:12],
        )
    except (TypeError, ValueError) as exc:
        return {
            "status": "blocked", "action": action.to_dict(),
            "reason": f"AI proposal provenance is invalid: {exc}",
            "operation_mode": effective_mode,
            "operation_mode_source": mode_source,
            "execution_submitted": False, "approval_granted": False,
        }
    plan = WorkflowPlan(
        mission_id=mission_id,
        metadata={"provider_bindings": {task_id: {
            "provider_id": selected_manifest.provider_id,
            "provider_version": selected_manifest.provider_version,
            "manifest_fingerprint": selected_manifest.fingerprint,
        }}, "ai_proposal": trace.to_dict(), "operation_mode": effective_mode},
        tasks=(task,),
    )
    return {
        "status": "proposed",
        "action": action.to_dict(),
        "plan_id": plan_id,
        "plan": plan.to_dict(),
        "digest": plan.digest,
        "provider_id": selected_manifest.provider_id,
        "provider_version": selected_manifest.provider_version,
        "manifest_fingerprint": selected_manifest.fingerprint,
        "proposal_trace": trace.to_dict(),
        "operation_mode": effective_mode,
        "operation_mode_source": mode_source,
        "execution_submitted": False,
        "approval_granted": False,
    }


def _compact_sealed_findings(
    core: Core, evidence: dict[str, Any],
) -> list[dict[str, Any]]:
    """Extract a bounded, JSON-safe summary of integrity-verified findings."""
    import json

    summary: list[dict[str, Any]] = []
    for attempt in evidence.get("attempts") or []:
        if (
            not isinstance(attempt, dict)
            or attempt.get("evidence_status") != "recorded"
            or attempt.get("integrity_status") != "verified"
        ):
            continue
        stored_by_seq: dict[int, dict[str, Any]] = {}
        job_id = attempt.get("job_id")
        if isinstance(job_id, str) and job_id:
            try:
                for row in core.store.get_findings(job_id) or []:
                    if isinstance(row, dict) and isinstance(row.get("seq"), int):
                        stored_by_seq[row["seq"]] = row
            except Exception:
                stored_by_seq = {}
        for item in attempt.get("findings") or []:
            if not isinstance(item, dict):
                continue
            compact_data: dict[str, Any] = {}
            raw_data = item.get("data")
            if not isinstance(raw_data, dict):
                seq = item.get("seq")
                stored = stored_by_seq.get(seq) if isinstance(seq, int) else None
                raw_data = stored.get("data") if isinstance(stored, dict) else None
            if isinstance(raw_data, dict):
                for key in (
                    "port", "protocol", "service", "product", "version",
                    "url", "path", "host", "title", "template", "cve",
                    "status", "parameter", "verdict",
                ):
                    val = raw_data.get(key)
                    if isinstance(val, (str, int, float, bool)):
                        compact_data[key] = (
                            val[:120] if isinstance(val, str) else val
                        )
            entry: dict[str, Any] = {
                "kind": str(item.get("kind") or "observation")[:64],
                "severity": str(item.get("severity") or "info")[:32],
                "source": str(item.get("source") or "")[:64],
                "data": compact_data,
            }
            finding_job = str(item.get("job_id") or attempt.get("job_id") or "")
            finding_seq = item.get("seq")
            if finding_job and isinstance(finding_seq, int):
                record = {
                    "job_id": finding_job, "seq": finding_seq,
                    "kind": entry["kind"], "data": compact_data,
                }
                entry["citations"] = [{
                    "record_type": "finding",
                    "record_id": f"{finding_job}:{finding_seq}",
                    "record_digest": hashlib.sha256(json.dumps(
                        record, sort_keys=True, separators=(",", ":"),
                        ensure_ascii=False, allow_nan=False,
                    ).encode("utf-8")).hexdigest(),
                }]
            raw_line = item.get("raw_line")
            if isinstance(raw_line, str) and raw_line.strip():
                entry["raw_line"] = raw_line.strip()[:160]
            candidate = [*summary, entry]
            if len(candidate) > 12:
                break
            if len(json.dumps(candidate, ensure_ascii=False, allow_nan=False)) > 2400:
                break
            summary.append(entry)
    return summary


def _evaluate_awaiting_plan(core: Core, plan_id: str) -> dict[str, Any]:
    """Read-only inspection of whether a supervised step plan finished cleanly."""
    try:
        progress = core.workflow_progress(plan_id)
        evidence = core.workflow_evidence(plan_id)
    except Exception as exc:
        return {
            "plan_id": plan_id,
            "complete": False,
            "cancelled": False,
            "all_succeeded": False,
            "all_evidence_recorded": False,
            "all_evidence_integrity_verified": False,
            "ready_to_advance": False,
            "error": str(exc),
            "findings_summary": [],
            "finding_count": 0,
            "next_action_hint": f"Unable to inspect plan {plan_id}: {exc}",
        }
    counts = progress.get("counts") or {}
    total_tasks = progress.get("total_tasks", 0)
    cancelled = bool(progress.get("cancellation_requested") is True)
    complete = bool(progress.get("complete") is True)
    all_succeeded = bool(
        isinstance(counts, dict)
        and isinstance(total_tasks, int)
        and total_tasks > 0
        and counts.get("succeeded") == total_tasks
    )
    all_recorded = bool(evidence.get("all_evidence_recorded") is True)
    all_verified = bool(evidence.get("all_evidence_integrity_verified") is True)
    ready = bool(
        complete and not cancelled and all_succeeded and all_recorded and all_verified
    )
    findings_summary = _compact_sealed_findings(core, evidence) if ready else []
    total_findings = sum(
        int(a.get("finding_count") or 0)
        for a in (evidence.get("attempts") or [])
        if isinstance(a, dict)
        and a.get("evidence_status") == "recorded"
        and a.get("integrity_status") == "verified"
    )
    if cancelled:
        hint = f"Plan {plan_id} was cancelled; stop or review the supervised session."
    elif not complete:
        hint = (
            f"Plan {plan_id} is waiting for human review, approval, and execution "
            "before the next supervised step can be drafted."
        )
    elif ready:
        hint = (
            f"Plan {plan_id} completed with integrity-verified sealed evidence "
            f"({total_findings} finding(s)); ready to draft the next supervised step."
        )
    else:
        hint = (
            f"Plan {plan_id} ended without verified sealed evidence for all tasks; "
            "review evidence before continuing or stop the session."
        )
    return {
        "plan_id": plan_id,
        "complete": complete,
        "cancelled": cancelled,
        "all_succeeded": all_succeeded,
        "all_evidence_recorded": all_recorded,
        "all_evidence_integrity_verified": all_verified,
        "ready_to_advance": ready,
        "counts": counts,
        "total_tasks": total_tasks,
        "findings_summary": findings_summary,
        "finding_count": total_findings,
        "next_action_hint": hint,
    }


def _supervised_history_from_steps(
    steps: list[dict[str, Any]], target: str,
) -> list[dict[str, Any]]:
    """Construct bounded AI proposal history solely from verified completed steps."""
    import json

    history: list[dict[str, Any]] = []
    for item in steps:
        if not isinstance(item, dict) or item.get("status") != "completed":
            continue
        entry: dict[str, Any] = {
            "step": int(item.get("step") or (len(history) + 1)),
            "ok": True,
            "action": {
                "kind": "run_tool",
                "tool_id": str(item.get("tool_id") or ""),
                "capability_id": str(item.get("capability_id") or ""),
                "target": target,
            },
            "findings": list(item.get("findings_summary") or []),
            "evidence_citations": list(item.get("evidence_citations") or []),
        }
        # Guarantee each history entry stays well within the 4096-byte guard.
        while len(json.dumps(entry, ensure_ascii=False, allow_nan=False)) > 3600:
            findings_list = entry["findings"]
            if not findings_list:
                break
            findings_list.pop()
        history.append(entry)
        if len(history) >= 32:
            break
    return history


def get_supervised_ai_session(core: Core, mission_id: str) -> dict[str, Any]:
    """Read the durable supervised AI session and live awaiting-plan status."""
    if not isinstance(mission_id, str) or not mission_id.strip():
        raise ValueError("mission_id must be normalized non-empty text")
    mission = core.store.get_mission(mission_id)
    if mission is None:
        raise ValueError(f"unknown mission: {mission_id}")
    mode_info = core.get_operation_mode(mission_id=mission_id)
    metadata = mission.get("metadata") or {}
    session = (
        metadata.get("supervised_ai_session")
        if isinstance(metadata, dict)
        else None
    )
    awaiting_plan_state = None
    if isinstance(session, dict) and session.get("awaiting_plan_id"):
        awaiting_plan_state = _evaluate_awaiting_plan(
            core, str(session["awaiting_plan_id"]),
        )
    return {
        "mission_id": mission_id,
        "operation_mode": mode_info,
        "session": session if isinstance(session, dict) else None,
        "awaiting_plan_state": awaiting_plan_state,
        "approval_granted": False,
        "execution_submitted": False,
    }


def start_supervised_ai_session(
    core: Core,
    *,
    mission_id: str,
    goal: str,
    target: str,
    max_steps: int = 6,
    plan_id: str | None = None,
    provider: Provider | None = None,
    principal_id: str | None = None,
) -> dict[str, Any]:
    """Start an iterative human-in-the-loop supervised AI session for a mission.

    Drafts only Step 1 as an immutable unapproved Engine V2 plan and pauses in
    ``awaiting_approval``. Never grants approval or submits execution.
    """
    import time
    import uuid

    from whaxon.core.operation_mode import SUPERVISED_ALLOWED_PHASES
    from whaxon.core.workflow import WorkflowPlan

    for name, value in (("mission_id", mission_id), ("goal", goal), ("target", target)):
        if not isinstance(value, str) or not value.strip() or value != value.strip():
            raise ValueError(f"{name} must be normalized non-empty text")
    if len(goal) > 10_000 or len(target) > 2_048:
        raise ValueError("goal or target exceeds allowed limits")
    if isinstance(max_steps, bool) or not isinstance(max_steps, int) or not (1 <= max_steps <= 12):
        raise ValueError("max_steps must be an integer between 1 and 12")
    if plan_id is not None and (
        not isinstance(plan_id, str) or not plan_id.strip() or plan_id != plan_id.strip()
    ):
        raise ValueError("plan_id must be normalized non-empty text")

    mission = core.store.get_mission(mission_id)
    if mission is None:
        raise ValueError(f"unknown mission: {mission_id}")

    mode_info = core.get_operation_mode(mission_id=mission_id)
    if mode_info["effective_mode"] != "supervised":
        return {
            "status": "blocked",
            "reason": (
                f"operation mode is '{mode_info['effective_mode']}'; supervised iterative "
                "AI sessions require 'supervised' mode (global setting or per-mission override)."
            ),
            "mission_id": mission_id,
            "operation_mode": mode_info["effective_mode"],
            "operation_mode_source": mode_info["source"],
            "approval_granted": False,
            "execution_submitted": False,
        }

    metadata = mission.get("metadata") or {}
    existing = metadata.get("supervised_ai_session") if isinstance(metadata, dict) else None
    if isinstance(existing, dict) and existing.get("status") in {
        "awaiting_approval",
        "awaiting_phase_approval",
    }:
        raise ValueError(
            "mission already has an active supervised AI session; advance or stop it first"
        )

    suffix = uuid.uuid4().hex[:10]
    session_id = f"sup-{suffix}"
    step_plan_id = plan_id or f"sup-plan-{suffix}-s1"
    planner = PlannerContext(
        mission_id=mission_id, goal=goal, target=target, phase="recon",
    )
    proposal = propose_v2_workflow_plan(
        core,
        mission_id=mission_id,
        plan_id=step_plan_id,
        goal=goal,
        target=target,
        provider=provider,
        history=[],
        step=1,
        phase="recon",
        principal_id=principal_id,
        planner_context=planner.planner_payload(),
    )

    now = time.time()
    p_status = proposal.get("status")
    if p_status == "proposed" and isinstance(proposal.get("plan"), dict):
        plan = WorkflowPlan.from_dict(proposal["plan"])
        created = core.save_workflow_plan(step_plan_id, plan)
        action = proposal.get("action") or {}
        step_record: dict[str, Any] = {
            "step": 1,
            "plan_id": step_plan_id,
            "plan_digest": plan.digest,
            "capability_id": plan.tasks[0].capability_id,
            "tool_id": str(action.get("tool_id") or ""),
            "provider_id": str(proposal.get("provider_id") or ""),
            "phase": "recon",
            "rationale": str(action.get("rationale") or ""),
            "confidence": action.get("confidence"),
            "status": "awaiting_approval",
            "recorded_at": now,
            "sealed_evidence_verified": False,
            "finding_count": 0,
            "findings_summary": [],
            "evidence_citations": [],
        }
        session_state: dict[str, Any] = {
            "session_id": session_id,
            "mission_id": mission_id,
            "goal": goal,
            "target": target,
            "status": "awaiting_approval",
            "phase": "recon",
            "pending_phase": None,
            "max_steps": max_steps,
            "current_step": 1,
            "awaiting_plan_id": step_plan_id,
            "plan_ids": [step_plan_id],
            "steps": [step_record],
            "stop_reason": None,
            "created_at": now,
            "updated_at": now,
            "planner_context": planner.to_dict(),
        }
        core.store.update_mission_metadata(
            mission_id, {"supervised_ai_session": session_state},
        )
        return {
            "status": "awaiting_approval",
            "session_id": session_id,
            "mission_id": mission_id,
            "step": 1,
            "plan_id": step_plan_id,
            "digest": plan.digest,
            "created": bool(created),
            "proposal": proposal,
            "session": session_state,
            "operation_mode": "supervised",
            "operation_mode_source": mode_info["source"],
            "approval_granted": False,
            "execution_submitted": False,
        }

    if p_status == "needs_human":
        action = proposal.get("action") or {}
        proposed_phase = action.get("proposed_phase")
        safe_phase = (
            proposed_phase
            if isinstance(proposed_phase, str) and proposed_phase in SUPERVISED_ALLOWED_PHASES
            else None
        )
        session_state = {
            "session_id": session_id,
            "mission_id": mission_id,
            "goal": goal,
            "target": target,
            "status": "awaiting_phase_approval" if safe_phase else "stopped",
            "phase": "recon",
            "pending_phase": safe_phase,
            "max_steps": max_steps,
            "current_step": 0,
            "awaiting_plan_id": None,
            "plan_ids": [],
            "steps": [],
            "stop_reason": (
                None if safe_phase
                else str(action.get("rationale") or "AI requested human intervention")
            ),
            "created_at": now,
            "updated_at": now,
        }
        core.store.update_mission_metadata(
            mission_id, {"supervised_ai_session": session_state},
        )
        return {
            "status": session_state["status"],
            "session_id": session_id,
            "mission_id": mission_id,
            "pending_phase": safe_phase,
            "reason": str(action.get("rationale") or "AI requested human input"),
            "proposal": proposal,
            "session": session_state,
            "operation_mode": "supervised",
            "operation_mode_source": mode_info["source"],
            "approval_granted": False,
            "execution_submitted": False,
        }

    if p_status == "stopped":
        action = proposal.get("action") or {}
        stop_reason = str(action.get("rationale") or "AI planner stopped without proposing a task")
        session_state = {
            "session_id": session_id,
            "mission_id": mission_id,
            "goal": goal,
            "target": target,
            "status": "completed",
            "phase": "recon",
            "pending_phase": None,
            "max_steps": max_steps,
            "current_step": 0,
            "awaiting_plan_id": None,
            "plan_ids": [],
            "steps": [],
            "stop_reason": stop_reason,
            "created_at": now,
            "updated_at": now,
        }
        core.store.update_mission_metadata(
            mission_id, {"supervised_ai_session": session_state},
        )
        return {
            "status": "completed",
            "session_id": session_id,
            "mission_id": mission_id,
            "reason": stop_reason,
            "proposal": proposal,
            "session": session_state,
            "operation_mode": "supervised",
            "operation_mode_source": mode_info["source"],
            "approval_granted": False,
            "execution_submitted": False,
        }

    return {
        "status": "blocked",
        "mission_id": mission_id,
        "reason": str(proposal.get("reason") or "supervised AI proposal was blocked"),
        "proposal": proposal,
        "operation_mode": "supervised",
        "operation_mode_source": mode_info["source"],
        "approval_granted": False,
        "execution_submitted": False,
    }


def advance_supervised_ai_session(
    core: Core,
    *,
    mission_id: str,
    plan_id: str | None = None,
    approve_phase: str | None = None,
    provider: Provider | None = None,
    principal_id: str | None = None,
) -> dict[str, Any]:
    """Draft the next bounded Engine V2 step for a supervised AI session.

    Requires effective mode ``supervised``, verified sealed evidence for the
    preceding plan (or explicit human phase approval when paused at a phase
    gate), in-scope target revalidation, and remaining step budget. Never
    grants approval or submits execution.
    """
    import time
    import uuid

    from whaxon.core.operation_mode import SUPERVISED_ALLOWED_PHASES
    from whaxon.core.workflow import WorkflowPlan

    if not isinstance(mission_id, str) or not mission_id.strip():
        raise ValueError("mission_id must be normalized non-empty text")
    if plan_id is not None and (
        not isinstance(plan_id, str) or not plan_id.strip() or plan_id != plan_id.strip()
    ):
        raise ValueError("plan_id must be normalized non-empty text")
    if approve_phase is not None and (
        not isinstance(approve_phase, str) or approve_phase not in SUPERVISED_ALLOWED_PHASES
    ):
        raise ValueError(
            f"approve_phase must be one of {', '.join(SUPERVISED_ALLOWED_PHASES)}"
        )

    mission = core.store.get_mission(mission_id)
    if mission is None:
        raise ValueError(f"unknown mission: {mission_id}")

    mode_info = core.get_operation_mode(mission_id=mission_id)
    if mode_info["effective_mode"] != "supervised":
        return {
            "status": "blocked",
            "reason": (
                f"operation mode is '{mode_info['effective_mode']}'; supervised AI "
                "session cannot advance outside 'supervised' mode."
            ),
            "mission_id": mission_id,
            "operation_mode": mode_info["effective_mode"],
            "operation_mode_source": mode_info["source"],
            "approval_granted": False,
            "execution_submitted": False,
        }

    metadata = mission.get("metadata") or {}
    raw_session = metadata.get("supervised_ai_session") if isinstance(metadata, dict) else None
    if not isinstance(raw_session, dict):
        raise ValueError(f"no supervised AI session for mission: {mission_id}")

    session = dict(raw_session)
    planner = PlannerContext.from_dict(
        session.get("planner_context") or {}, mission_id=mission_id,
        goal=str(session.get("goal") or ""), target=str(session.get("target") or ""),
        phase=str(session.get("phase") or "recon"),
    )
    steps: list[dict[str, Any]] = [
        dict(s) for s in (session.get("steps") or []) if isinstance(s, dict)
    ]
    plan_ids: list[str] = list(session.get("plan_ids") or [])
    session["steps"] = steps
    session["plan_ids"] = plan_ids

    if session.get("status") in {"completed", "stopped"}:
        return {
            "status": str(session["status"]),
            "mission_id": mission_id,
            "reason": str(session.get("stop_reason") or "supervised AI session has already ended"),
            "session": session,
            "operation_mode": "supervised",
            "operation_mode_source": mode_info["source"],
            "approval_granted": False,
            "execution_submitted": False,
        }

    now = time.time()
    if session.get("status") == "awaiting_phase_approval":
        pending_phase = session.get("pending_phase")
        if (
            not isinstance(pending_phase, str)
            or pending_phase not in SUPERVISED_ALLOWED_PHASES
            or approve_phase != pending_phase
        ):
            return {
                "status": "awaiting_phase_approval",
                "mission_id": mission_id,
                "pending_phase": pending_phase,
                "reason": (
                    f"explicit human approval for phase '{pending_phase}' is required "
                    "before drafting the next supervised step."
                ),
                "session": session,
                "operation_mode": "supervised",
                "operation_mode_source": mode_info["source"],
                "approval_granted": False,
                "execution_submitted": False,
            }
        session["phase"] = pending_phase
        session["pending_phase"] = None

    awaiting_plan_id = session.get("awaiting_plan_id")
    if isinstance(awaiting_plan_id, str) and awaiting_plan_id:
        plan_state = _evaluate_awaiting_plan(core, awaiting_plan_id)
        if plan_state["cancelled"]:
            session["status"] = "stopped"
            session["awaiting_plan_id"] = None
            session["stop_reason"] = f"prior plan {awaiting_plan_id} was cancelled"
            session["updated_at"] = now
            core.store.update_mission_metadata(
                mission_id, {"supervised_ai_session": session},
            )
            return {
                "status": "stopped",
                "mission_id": mission_id,
                "reason": session["stop_reason"],
                "awaiting_plan_state": plan_state,
                "session": session,
                "operation_mode": "supervised",
                "operation_mode_source": mode_info["source"],
                "approval_granted": False,
                "execution_submitted": False,
            }
        if not plan_state["complete"]:
            return {
                "status": "awaiting_approval",
                "mission_id": mission_id,
                "awaiting_plan_id": awaiting_plan_id,
                "reason": (
                    f"prior plan {awaiting_plan_id} has not completed execution; "
                    "review, approve, and run it before drafting the next step."
                ),
                "awaiting_plan_state": plan_state,
                "session": session,
                "operation_mode": "supervised",
                "operation_mode_source": mode_info["source"],
                "approval_granted": False,
                "execution_submitted": False,
            }
        if not plan_state["ready_to_advance"]:
            return {
                "status": "blocked",
                "mission_id": mission_id,
                "awaiting_plan_id": awaiting_plan_id,
                "reason": (
                    f"prior plan {awaiting_plan_id} did not complete with verified "
                    "sealed Engine V2 evidence; cannot advance."
                ),
                "awaiting_plan_state": plan_state,
                "session": session,
                "operation_mode": "supervised",
                "operation_mode_source": mode_info["source"],
                "approval_granted": False,
                "execution_submitted": False,
            }
        for step_rec in steps:
            if step_rec.get("plan_id") == awaiting_plan_id:
                step_rec["status"] = "completed"
                step_rec["sealed_evidence_verified"] = True
                step_rec["finding_count"] = plan_state["finding_count"]
                step_rec["findings_summary"] = plan_state["findings_summary"]
                citations = [
                    ref for finding in plan_state["findings_summary"]
                    for ref in (finding.get("citations") or [])
                    if isinstance(ref, dict)
                ]
                step_rec["evidence_citations"] = citations[:24]
                planner.add_observation({
                    "step": step_rec.get("step"),
                    "plan_id": awaiting_plan_id,
                    "capability_id": step_rec.get("capability_id"),
                    "findings": plan_state["findings_summary"],
                    "citations": citations[:24],
                })
                break
        session["awaiting_plan_id"] = None

    target = str(session["target"])
    goal = str(session["goal"])
    max_steps = int(session.get("max_steps") or 6)
    history = _supervised_history_from_steps(steps, target)
    next_step = len(history) + 1
    planner.next_step = next_step
    planner.phase = str(session.get("phase") or "recon")
    planner.replans += 1

    if next_step > max_steps:
        session["status"] = "completed"
        session["stop_reason"] = f"step budget exhausted ({max_steps})"
        session["updated_at"] = now
        core.store.update_mission_metadata(
            mission_id, {"supervised_ai_session": session},
        )
        return {
            "status": "completed",
            "mission_id": mission_id,
            "reason": session["stop_reason"],
            "session": session,
            "operation_mode": "supervised",
            "operation_mode_source": mode_info["source"],
            "approval_granted": False,
            "execution_submitted": False,
        }

    suffix = uuid.uuid4().hex[:8]
    next_plan_id = plan_id or f"sup-plan-{str(session['session_id']).replace('sup-', '')}-s{next_step}-{suffix}"
    proposal = propose_v2_workflow_plan(
        core,
        mission_id=mission_id,
        plan_id=next_plan_id,
        goal=goal,
        target=target,
        provider=provider,
        history=history,
        step=next_step,
        phase=str(session.get("phase") or "recon"),
        principal_id=principal_id,
        planner_context=planner.planner_payload(),
    )

    p_status = proposal.get("status")
    if p_status == "proposed" and isinstance(proposal.get("plan"), dict):
        plan = WorkflowPlan.from_dict(proposal["plan"])
        proposed_cap = plan.tasks[0].capability_id
        completed_caps = {
            (str(s.get("capability_id") or ""), target)
            for s in steps
            if s.get("status") == "completed"
        }
        if (proposed_cap, target) in completed_caps:
            session["status"] = "stopped"
            session["stop_reason"] = (
                f"AI repeated already-completed capability '{proposed_cap}' on target; "
                "stopped to prevent loops."
            )
            session["updated_at"] = now
            core.store.update_mission_metadata(
                mission_id, {"supervised_ai_session": session},
            )
            return {
                "status": "stopped",
                "mission_id": mission_id,
                "reason": session["stop_reason"],
                "proposal": proposal,
                "session": session,
                "operation_mode": "supervised",
                "operation_mode_source": mode_info["source"],
                "approval_granted": False,
                "execution_submitted": False,
            }

        created = core.save_workflow_plan(next_plan_id, plan)
        action = proposal.get("action") or {}
        step_record: dict[str, Any] = {
            "step": next_step,
            "plan_id": next_plan_id,
            "plan_digest": plan.digest,
            "capability_id": proposed_cap,
            "tool_id": str(action.get("tool_id") or ""),
            "provider_id": str(proposal.get("provider_id") or ""),
            "phase": str(session.get("phase") or "recon"),
            "rationale": str(action.get("rationale") or ""),
            "confidence": action.get("confidence"),
            "status": "awaiting_approval",
            "recorded_at": now,
            "sealed_evidence_verified": False,
            "finding_count": 0,
            "findings_summary": [],
            "evidence_citations": [],
        }
        planner.proposed_capabilities.append(proposed_cap)
        planner.proposed_capabilities = planner.proposed_capabilities[-32:]
        steps.append(step_record)
        plan_ids.append(next_plan_id)
        session["status"] = "awaiting_approval"
        session["current_step"] = next_step
        session["awaiting_plan_id"] = next_plan_id
        session["updated_at"] = now
        session["planner_context"] = planner.to_dict()
        core.store.update_mission_metadata(
            mission_id, {"supervised_ai_session": session},
        )
        return {
            "status": "awaiting_approval",
            "session_id": session["session_id"],
            "mission_id": mission_id,
            "step": next_step,
            "plan_id": next_plan_id,
            "digest": plan.digest,
            "created": bool(created),
            "proposal": proposal,
            "session": session,
            "operation_mode": "supervised",
            "operation_mode_source": mode_info["source"],
            "approval_granted": False,
            "execution_submitted": False,
        }

    if p_status == "needs_human":
        action = proposal.get("action") or {}
        proposed_phase = action.get("proposed_phase")
        safe_phase = (
            proposed_phase
            if isinstance(proposed_phase, str)
            and proposed_phase in SUPERVISED_ALLOWED_PHASES
            and proposed_phase != session.get("phase")
            else None
        )
        session["status"] = "awaiting_phase_approval" if safe_phase else "stopped"
        session["pending_phase"] = safe_phase
        session["stop_reason"] = (
            None if safe_phase
            else str(action.get("rationale") or "AI requested human intervention")
        )
        session["updated_at"] = now
        core.store.update_mission_metadata(
            mission_id, {"supervised_ai_session": session},
        )
        return {
            "status": session["status"],
            "mission_id": mission_id,
            "pending_phase": safe_phase,
            "reason": str(action.get("rationale") or "AI requested human decision"),
            "proposal": proposal,
            "session": session,
            "operation_mode": "supervised",
            "operation_mode_source": mode_info["source"],
            "approval_granted": False,
            "execution_submitted": False,
        }

    if p_status == "stopped":
        action = proposal.get("action") or {}
        session["status"] = "completed"
        session["stop_reason"] = str(
            action.get("rationale") or "AI planner completed objective"
        )
        session["updated_at"] = now
        core.store.update_mission_metadata(
            mission_id, {"supervised_ai_session": session},
        )
        return {
            "status": "completed",
            "mission_id": mission_id,
            "reason": session["stop_reason"],
            "proposal": proposal,
            "session": session,
            "operation_mode": "supervised",
            "operation_mode_source": mode_info["source"],
            "approval_granted": False,
            "execution_submitted": False,
        }

    session["status"] = "blocked"
    session["stop_reason"] = str(
        proposal.get("reason") or "supervised AI proposal was blocked"
    )
    session["updated_at"] = now
    core.store.update_mission_metadata(
        mission_id, {"supervised_ai_session": session},
    )
    return {
        "status": "blocked",
        "mission_id": mission_id,
        "reason": session["stop_reason"],
        "proposal": proposal,
        "session": session,
        "operation_mode": "supervised",
        "operation_mode_source": mode_info["source"],
        "approval_granted": False,
        "execution_submitted": False,
    }


def stop_supervised_ai_session(
    core: Core, mission_id: str, *, reason: str = "stopped by operator",
) -> dict[str, Any]:
    """Stop an active supervised AI session so no further steps can be drafted."""
    import time

    if not isinstance(mission_id, str) or not mission_id.strip():
        raise ValueError("mission_id must be normalized non-empty text")
    mission = core.store.get_mission(mission_id)
    if mission is None:
        raise ValueError(f"unknown mission: {mission_id}")
    metadata = mission.get("metadata") or {}
    raw_session = metadata.get("supervised_ai_session") if isinstance(metadata, dict) else None
    if not isinstance(raw_session, dict):
        raise ValueError(f"no supervised AI session for mission: {mission_id}")

    session = dict(raw_session)
    session["status"] = "stopped"
    session["awaiting_plan_id"] = None
    session["pending_phase"] = None
    session["stop_reason"] = str(reason or "stopped by operator").strip() or "stopped by operator"
    session["updated_at"] = time.time()
    core.store.update_mission_metadata(
        mission_id, {"supervised_ai_session": session},
    )
    return {
        "status": "stopped",
        "mission_id": mission_id,
        "session": session,
        "approval_granted": False,
        "execution_submitted": False,
    }


def _catalog_all(core: Core, phase_get=None, gating: bool = False) -> list[dict[str, Any]]:
    tools = [asdict(t) for t in core.catalog.list()]
    if gating and phase_get is not None:
        try:
            phase = phase_get() or "recon"
        except Exception:
            phase = "recon"
        tools = _filter_catalog_by_phase(tools, phase)
    return tools


def _catalog_lookup(core: Core, tool_id: str) -> dict[str, Any] | None:
    tool = core.catalog.get(tool_id)
    return asdict(tool) if tool is not None else None


def _scope_check(core: Core, target: str) -> tuple[bool, str]:
    m = core.scope.check(target)
    return bool(m.allowed), str(m.reason or "")


def _scope_summary(core: Core) -> dict[str, Any]:
    try:
        enabled = bool(core.scope.enabled)
    except Exception:
        enabled = True
    return {"enabled": enabled}


def _verified_ai_session(core: Core, session_id: str) -> dict[str, str] | None:
    """Resolve a live, authoritative session peer; never trust a wire ID as a host."""
    if not isinstance(session_id, str) or not session_id:
        return None
    if session_id.isascii() and session_id.isdigit() or session_id.startswith("msf:"):
        key = session_id.removeprefix("msf:")
        if not (key.isascii() and key.isdigit() and 1 <= len(key) <= 10):
            return None
        try:
            sessions = core.msf.sessions()
            record = sessions.get(key) if isinstance(sessions, dict) else None
            if not isinstance(record, dict):
                return None
            for field in ("target_host", "session_host", "tunnel_peer", "peer_host"):
                host = record.get(field)
                if isinstance(host, str) and host.strip():
                    return {"host": host.strip(), "transport": "msf", "session_id": key}
        except Exception:
            return None
        return None

    transport, sep, _ = session_id.partition(":")
    if not sep or transport not in {"ssh", "smb", "wmi"}:
        return None
    try:
        record = core.store.get_session(session_id)
    except Exception:
        return None
    if not isinstance(record, dict):
        return None
    if (record.get("status") != "open"
            or record.get("transport") != transport
            or record.get("identity_confidence") != "strong"
            or not isinstance(record.get("durable_identity"), str)
            or not record["durable_identity"]):
        return None
    host = record.get("host")
    if not isinstance(host, str) or not host.strip():
        return None
    return {"host": host.strip(), "transport": transport, "session_id": session_id}


@dataclass
class _V2AIExecutionService:
    """Translate AI actions into unapproved Engine V2 workflow plans.

    This is deliberately a proposal service, not a runner adapter. It never
    calls ToolRunner, grants approval, or starts a workflow. The normal V2
    approval and durable-run-request lifecycle remains the only execution path.
    """

    core: Core
    mission_id: str

    async def submit_action(self, action, *, goal: str, job_id_prefix: str,
                            step: int, phase: str):
        import uuid

        from whaxon.ai.actions import ActionResult

        from .workflow import WorkflowPlan
        from .workflow_proposals import propose_tool_workflow_plan

        # This service is an independent security boundary. Do not rely on
        # the caller's executor for structural or identity validation.
        if action.kind != "run_tool" or not isinstance(action.inputs, dict):
            return ActionResult(
                action=action, ok=False,
                summary="Engine V2 rejected malformed AI proposal",
                error="V2 AI proposal must be a typed action with JSON-object inputs",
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
                error="V2 AI proposal inputs must be finite JSON data",
            )
        if len(encoded_inputs.encode("utf-8")) > 65536:
            return ActionResult(
                action=action, ok=False,
                error="V2 AI proposal inputs exceed the 64 KiB limit",
            )
        if any(
            value is not None and (
                not isinstance(value, str) or not value.strip()
                or value != value.strip()
            )
            for value in (action.tool_id, action.capability_id, action.session_id)
        ):
            return ActionResult(
                action=action, ok=False,
                error="V2 AI proposal identifiers must be normalized strings",
            )
        if action.target is not None and (
            not isinstance(action.target, str)
            or not action.target.strip()
            or action.target != action.target.strip()
        ):
            return ActionResult(
                action=action, ok=False,
                error="V2 AI proposal target must be normalized text",
            )
        if any(
            isinstance(value, str) and ("\x00" in value or len(value) > 2048)
            for value in (action.tool_id, action.capability_id, action.session_id, action.target)
        ):
            return ActionResult(
                action=action, ok=False,
                error="V2 AI proposal identifier or target exceeds allowed limits",
            )
        if action.session_id and action.target is not None:
            return ActionResult(
                action=action, ok=False,
                summary="Engine V2 rejected conflicting AI target identities",
                error="session proposals cannot also supply a target",
            )
        # This service is an independent security boundary. Do not rely on
        # the caller's executor for free-form argument filtering.
        if not isinstance(action.extra_args, str) or action.extra_args.strip():
            return ActionResult(
                action=action, ok=False,
                summary="dynamic AI arguments are not accepted by Engine V2",
                error="V2 AI proposals use provider-bound typed inputs only",
            )

        if action.session_id:
            session_capabilities = {
                "msf_sysinfo": ("session.msf.sysinfo",),
                "msf_getuid": ("session.msf.getuid",),
                "msf_hashdump": ("session.msf.hashdump",),
                "ssh_cmd": (
                    "session.ssh.command", "session.ssh.identity",
                    "session.ssh.system_info", "session.ssh.hostname",
                ),
                "wmi_exec": (
                    "session.wmi.command", "session.wmi.identity",
                    "session.wmi.system_info", "session.wmi.hostname",
                ),
                "smb_shares": ("session.smb.shares",),
                "smb_ls": ("session.smb.list",),
            }
            permitted = session_capabilities.get(action.tool_id or "", ())
            capability_id = action.capability_id or (permitted[0] if permitted else None)
            if capability_id is None or (
                action.tool_id is not None and capability_id not in permitted
            ):
                return ActionResult(
                    action=action, ok=False,
                    summary="Engine V2 rejected the session proposal",
                    error="session tool and typed capability identities do not match",
                )
            try:
                verified = _verified_ai_session(self.core, str(action.session_id))
                if verified is None:
                    raise ValueError("session is unavailable or has no verified live peer")
                transport = verified["transport"]
                required_prefix = {
                    "msf": "session.msf.",
                    "ssh": "session.ssh.",
                    "smb": "session.smb.",
                    "wmi": "session.wmi.",
                }[transport]
                if not capability_id.startswith(required_prefix):
                    raise ValueError("session transport conflicts with typed capability")
                target = verified["host"]
                session_identity = verified["session_id"]
                if not isinstance(action.inputs, dict):
                    raise ValueError("session proposal inputs must be a JSON object")
                if "session_id" in action.inputs and action.inputs["session_id"] != session_identity:
                    raise ValueError("session proposal input identity conflicts with session binding")
                typed_inputs = dict(action.inputs)
                if transport == "msf":
                    typed_inputs["session_id"] = session_identity
                elif "session_id" in typed_inputs:
                    raise ValueError("session_id is not an allowed input for this transport")
                from .workflow_proposals import propose_capability_workflow_plan
                plan_id = f"{job_id_prefix}-v2-{step}-{uuid.uuid4().hex[:12]}"
                proposal = propose_capability_workflow_plan(
                    self.core, mission_id=self.mission_id,
                    plan_id=plan_id,
                    capability_id=capability_id, target=target,
                    inputs=typed_inputs,
                )
                if proposal.get("status") != "proposed":
                    raise ValueError(str(proposal.get("reason") or "session capability rejected"))
                plan = WorkflowPlan.from_dict(proposal["plan"])
            except (LookupError, TypeError, ValueError, RuntimeError) as exc:
                return ActionResult(
                    action=action, ok=False,
                    summary="Engine V2 rejected the session proposal",
                    error=f"typed session provider preflight failed: {exc}",
                )
            self.core.save_workflow_plan(plan_id, plan)
            return ActionResult(
                action=action, ok=True, job_id=plan_id,
                summary=f"Engine V2 session plan {plan_id} created; awaiting explicit human approval",
                pending_approval=True,
            )
        if action.tool_id is not None and action.capability_id is not None:
            return ActionResult(
                action=action, ok=False,
                error="V2 non-session proposals cannot combine tool and capability identities",
            )
        plan_id = f"{job_id_prefix}-v2-{step}-{uuid.uuid4().hex[:12]}"
        if action.capability_id:
            from .workflow_proposals import propose_capability_workflow_plan
            proposal = propose_capability_workflow_plan(
                self.core, mission_id=self.mission_id, plan_id=plan_id,
                capability_id=action.capability_id, target=str(action.target or ""),
                inputs=dict(action.inputs or {}),
            )
        else:
            proposal = propose_tool_workflow_plan(
                self.core, mission_id=self.mission_id, plan_id=plan_id,
                tool_id=str(action.tool_id or ""), target=str(action.target or ""),
            )
        if proposal.get("status") != "proposed":
            return ActionResult(
                action=action, ok=False,
                summary="Engine V2 rejected the AI proposal",
                error=str(proposal.get("reason") or "V2 proposal rejected"),
            )
        plan = WorkflowPlan.from_dict(proposal["plan"])
        self.core.save_workflow_plan(plan_id, plan)
        return ActionResult(
            action=action, ok=True, job_id=plan_id,
            summary=f"Engine V2 plan {plan_id} created; awaiting explicit human approval",
            pending_approval=True,
        )


def build_executor(
    core: Core,
    provider: Provider | None = None,
    limits: ExecutorLimits | None = None,
    on_action=None,
    on_result=None,
    target_lock: str | None = None,
    ask_human=None,
    ask_human_source: str = "human",
    ai_run_id: str | None = None,
) -> Executor:
    """Wire an Executor to a Core. Returns a ready-to-run object.

    Default provider is NullProvider: the loop audits the prompt and
    stops immediately, running nothing. Wire a real provider and flip
    WHAXON_AI_ENABLED=true to enable autonomy.
    """
    import os
    enabled = os.environ.get("WHAXON_AI_ENABLED", "false").lower() in ("1", "true", "yes")
    if provider is None:
        provider = NullProvider() if not enabled else _load_provider_from_env()
    agent = Agent(provider=provider)

    def _phase_get() -> str:
        if ai_run_id is None:
            return "recon"
        run = core.store.get_ai_run(ai_run_id)
        return (run or {}).get("phase") or "recon"

    def _phase_set(new_phase: str) -> None:
        if ai_run_id is None:
            return
        core.store.set_ai_run_phase(ai_run_id, new_phase)

    scope_policy = read_scope_policy()
    import os as _os
    phase_gating = (_os.environ.get("WHAXON_AI_PHASE_GATING", "false")
                    .strip().lower() in ("1", "true", "yes"))

    def _session_check(session_id: str) -> bool:
        return _verified_ai_session(core, session_id) is not None

    def _session_target_lookup(session_id: str) -> str | None:
        verified = _verified_ai_session(core, session_id)
        return verified["host"] if verified is not None else None

    def _prior_runs_get(goal: str) -> dict:
        try:
            from whaxon.core.targets import extract_target
            target = extract_target(goal) or ""
            if not target:
                return {}
            from whaxon.ai.prior_runs import summarize
            return summarize(core.store, target)
        except Exception:
            return {}

    mission_id = f"ai-mission-{ai_run_id or 'interactive'}"
    if core.store.get_mission(mission_id) is None:
        core.create_mission(mission_id, "AI-planned Engine V2 assessment")
    return Executor(
        agent=agent,
        catalog_lookup=lambda tid: _catalog_lookup(core, tid),
        scope_check=lambda t: _scope_check(core, t),
        execution_service=_V2AIExecutionService(core, mission_id),
        get_findings=lambda jid: core.store.get_findings(jid) or [],
        get_job=lambda jid: core.store.get(jid),
        catalog_all=lambda: _catalog_all(core, phase_get=_phase_get, gating=phase_gating),
        scope_summary=lambda: _scope_summary(core),
        limits=limits,
        on_action=on_action,
        on_result=on_result,
        target_lock=target_lock,
        ask_human=ask_human,
        ask_human_source=ask_human_source,
        phase_get=_phase_get,
        phase_set=_phase_set,
        scope_policy=scope_policy,
        session_check=_session_check,
        session_target_lookup=_session_target_lookup,
        prior_runs_get=_prior_runs_get,
    )


def _load_provider_from_env() -> Provider:
    """Load a provider based on environment configuration.

    WHAXON_AI_PROVIDER:
        null       (default) NullProvider, plans nothing
        rules                RulesProvider, deterministic ladder
        ollama               LLMProvider + OllamaBackend
        openai               LLMProvider + OpenAIBackend
        anthropic            LLMProvider + AnthropicBackend
        google               LLMProvider + GoogleBackend

    WHAXON_AI_MODEL:
        model name for the selected backend. A sensible default per
        backend is used if unset.

    Unknown providers fall back to NullProvider with a warning.
    """
    import os
    import sys
    name = (os.environ.get("WHAXON_AI_PROVIDER") or "null").strip().lower()
    if name in ("", "null"):
        return NullProvider()
    if name == "rules":
        from whaxon.ai.providers.rules import RulesProvider
        return RulesProvider()
    if name in ("ollama", "openai", "anthropic", "google"):
        from whaxon.ai.providers.backends import BACKENDS
        from whaxon.ai.providers.llm import LLMProvider
        model = os.environ.get("WHAXON_AI_MODEL") or _default_model_for(name)
        backend_cls = BACKENDS[name]
        backend = backend_cls(model=model)
        ok, reason = backend.available()
        if not ok:
            print(f"[ai] backend {name!r} unavailable: {reason}; "
                  "falling back to NullProvider.", file=sys.stderr)
            return NullProvider()
        return LLMProvider(backend=backend)
    print(f"[ai] unknown WHAXON_AI_PROVIDER={name!r}; "
          "falling back to NullProvider.", file=sys.stderr)
    return NullProvider()


def _default_model_for(name: str) -> str:
    return {
        "ollama": "qwen2.5:1.5b",
        "openai": "gpt-4o-mini",
        "anthropic": "claude-3-5-sonnet-20241022",
        "google": "gemini-1.5-flash",
    }.get(name, "")


def propose_bounty_invariants(
    policy: Any,
    entries: list[dict[str, Any]],
) -> dict[str, Any]:
    """Propose (never execute) business-logic invariant specs from observed HAR entries."""
    from urllib.parse import urlsplit

    from whaxon.core.bounty.diff import _logical_key

    proposals: list[dict[str, Any]] = []
    seen: set[str] = set()
    for entry in entries:
        raw_url = str(entry.get("url") or "")
        host = (urlsplit(raw_url).hostname or str(entry.get("host") or "")).lower()
        if not host or not policy.matches(host):
            continue
        key = _logical_key(entry)
        if key in seen:
            continue
        seen.add(key)
        method = str(entry.get("method") or "GET").upper()
        path = str(entry.get("path") or urlsplit(raw_url).path or "/")
        if method in {"POST", "PUT", "PATCH", "DELETE"}:
            proposals.append({
                "id": f"inv-{len(proposals) + 1}",
                "target": f"{urlsplit(raw_url).scheme or 'https'}://{host}",
                "logical_key": key,
                "sequence": [{"id": "s1", "request": {"method": method, "path": path}}],
                "invariants": [{
                    "id": f"check-{len(proposals) + 1}",
                    "check_after": "s1",
                    "assertion": "response.status in [200, 201, 204] or response.status in [401, 403]",
                    "violation_severity": "medium",
                }],
            })
    return {
        "program_slug": policy.slug,
        "mode": "propose_only",
        "hitl_required": True,
        "execution_enabled": False,
        "proposals": proposals,
    }


def propose_bounty_diff_targets(
    policy: Any,
    entries: list[dict[str, Any]],
) -> dict[str, Any]:
    """Prioritize in-scope endpoints for human-confirmed cross-principal diffing."""
    from urllib.parse import urlsplit

    from whaxon.core.bounty.diff import _logical_key

    candidates: list[dict[str, Any]] = []
    seen: set[str] = set()
    for entry in entries:
        raw_url = str(entry.get("url") or "")
        host = (urlsplit(raw_url).hostname or str(entry.get("host") or "")).lower()
        if not host or not policy.matches(host):
            continue
        key = _logical_key(entry)
        if key in seen:
            continue
        seen.add(key)
        score = 1
        reasons: list[str] = []
        if "{id}" in key:
            score += 3
            reasons.append("object_id_in_path")
        if "#" in key:
            score += 2
            reasons.append("graphql_operation")
        if any(key.startswith(m) for m in ("POST ", "PUT ", "PATCH ", "DELETE ")):
            score += 2
            reasons.append("state_changing")
        if score > 1:
            candidates.append({
                "logical_key": key,
                "url": raw_url,
                "priority_score": score,
                "reasons": reasons,
            })
    candidates.sort(key=lambda item: (-int(item["priority_score"]), str(item["logical_key"])))
    return {
        "program_slug": policy.slug,
        "mode": "propose_only",
        "hitl_required": True,
        "execution_enabled": False,
        "targets": candidates,
    }


def draft_bounty_report_prose(
    policy: Any,
    finding: dict[str, Any],
) -> dict[str, Any]:
    """Draft human-reviewable impact and remediation prose strictly from redacted evidence."""
    from whaxon.core.bounty.report import redact_data, redact_text

    oos = [str(x) for x in ((policy.data.get("scope") or {}).get("out_of_scope") or []) if isinstance(x, str)]
    kind = str(finding.get("kind") or "finding")
    raw_line = redact_text(str(finding.get("raw_line") or ""), out_of_scope_hosts=oos)
    safe_data = redact_data(finding.get("data") or {}, out_of_scope_hosts=oos)
    endpoint = safe_data.get("logical_key") or safe_data.get("target") or "in-scope endpoint"
    return {
        "program_slug": policy.slug,
        "mode": "propose_only",
        "hitl_required": True,
        "redacted": True,
        "impact_draft": (
            f"An authorization or business-logic anomaly ({kind}) was observed on {endpoint} "
            f"within program '{policy.slug}'. {raw_line}".strip()
        ),
        "remediation_draft": (
            "Enforce server-side object-level ownership checks, explicit state-machine preconditions, "
            "and fail-closed authorization before returning or mutating resource state."
        ),
    }
