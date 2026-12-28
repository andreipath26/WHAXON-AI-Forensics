"""Passive recon checks. Emit findings through the standard event pipeline.

Recon is not a tool: no subprocess, no catalog entry, no argv. Each check
speaks a protocol (DNS, TLS, HTTP) directly and returns Finding objects.
A single ReconRunner:

  1. Gates the target through ScopeManager. Out-of-scope targets are never
     touched — a single informational finding is emitted instead, surfacing
     the discovery for human authorization via the override log.
  2. Runs each registered check in isolation; a failing check produces a
     recon_error finding without aborting the run.
  3. Resolves findings through the same severity/vulndb path the tool runner
     uses (injected as `resolver`).
  4. Publishes JobStarted then JobFindings. The existing subscribers — store
     persister, correlator, suggester, automator — fire exactly as they do
     for tool runs. No parallel machinery.

Legacy checks are not registered with this facade. New passive capabilities
must be typed V2 providers and enter through the durable workflow lifecycle.
"""
from __future__ import annotations

import uuid
from collections.abc import Callable

from whaxon.interfaces.legacy_execution import LegacyExecutionRetired

from .events import EventBus
from .scope import ScopeManager


class ReconRunner:
    """Proposal/queue facade for passive recon; never a direct dispatcher."""

    def __init__(self, scope: ScopeManager, bus: EventBus, resolver: Callable) -> None:
        self._scope = scope
        self._bus = bus
        self._resolve = resolver
    def propose_v2(
        self,
        core,
        target: str,
        *,
        checks: list[str] | None = None,
        mission_id: str | None = None,
        plan_id: str | None = None,
    ) -> dict:
        """Persist a reviewable passive-recon V2 plan without dispatching it.

        This is deliberately a thin bridge to the existing workflow proposal
        service. It does not execute a registered legacy check, publish job
        events, grant approval, or enqueue work. The returned plan remains
        subject to the normal shared approval and worker lifecycle.
        """
        if not isinstance(target, str) or not target.strip() or target != target.strip():
            return {"status": "blocked", "reason": "target must be normalized non-empty text"}

        mission_id = mission_id or f"recon-mission-{uuid.uuid4().hex[:12]}"
        plan_id = plan_id or f"recon-plan-{uuid.uuid4().hex[:12]}"
        scope = core.scope.check(target)
        if not getattr(scope, "allowed", False):
            return {
                "status": "blocked",
                "reason": f"target is outside current scope: {getattr(scope, 'reason', '')}",
                "execution_submitted": False,
                "approval_granted": False,
            }

        if core.store.get_mission(mission_id) is None:
            core.create_mission(mission_id, f"Passive reconnaissance of {target}")

        from .workflow import WorkflowPlan
        from .workflow_proposals import propose_passive_recon_plan

        proposal = propose_passive_recon_plan(
            core, mission_id=mission_id, plan_id=plan_id,
            target=target, checks=checks,
        )
        if not isinstance(proposal, dict) or proposal.get("status") != "proposed":
            return proposal if isinstance(proposal, dict) else {
                "status": "blocked", "reason": "passive recon proposal was malformed",
            }

        saved = core.save_workflow_plan(
            plan_id, WorkflowPlan.from_dict(proposal["plan"]),
        )
        if saved is False:
            # An immutable identical plan may already have been persisted; a
            # conflicting plan_id raises from the shared store and fails closed.
            persisted = core.workflow_plan_details(plan_id)
            if persisted.get("plan") != proposal["plan"]:
                return {
                    "status": "blocked",
                    "reason": "workflow plan id already exists with different content",
                    "execution_submitted": False,
                    "approval_granted": False,
                }

        result = dict(proposal)
        result.update({
            "mission_id": mission_id,
            "plan_id": plan_id,
            "execution_submitted": False,
            "approval_granted": False,
            "review_url": f"/ui-v2/run?plan_id={plan_id}",
            "approval_url": f"/api/v2/workflows/{plan_id}/approvals",
            "run_url": f"/api/v2/workflows/{plan_id}/run",
        })
        return result

    def queue_v2(self, core, plan_id: str, *, principal_id: str | None = None) -> dict:
        """Create the shared durable request for a persisted recon V2 plan.

        Approval and provider authorization remain owned by the existing
        workflow worker/policy services. This method only accepts persisted
        passive-recon plans and delegates request creation to Core; it never
        calls a check, ``ToolRunner``, or the legacy event pipeline.
        """
        if not isinstance(plan_id, str) or not plan_id.strip() or plan_id != plan_id.strip():
            raise ValueError("plan_id must be normalized non-empty text")
        details = core.workflow_plan_details(plan_id)
        plan = details.get("plan") if isinstance(details, dict) else None
        metadata = plan.get("metadata") if isinstance(plan, dict) else None
        if not isinstance(metadata, dict) or metadata.get("proposal_type") != "passive_recon":
            raise ValueError("plan is not a passive recon V2 plan")
        request = core.enqueue_workflow_run(plan_id, principal_id=principal_id)
        return {
            "status": "queued",
            "execution_submitted": True,
            "approval_granted": False,
            "plan_id": plan_id,
            "run_request": request,
            "request_id": request.get("id") if isinstance(request, dict) else None,
        }

    def run(self, target: str, checks: list[str] | None = None) -> str | None:
        """Reject the removed direct-dispatch compatibility path."""
        del target, checks
        raise LegacyExecutionRetired(
            "legacy passive recon dispatch is retired; use propose_v2()/queue_v2() "
            "and the durable Engine V2 worker"
        )
