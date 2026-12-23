"""Typed lifecycle notifications: pending approval, completion, provider failure (A204-A206)."""
from __future__ import annotations

from .notification_service import CentralNotificationService


def notify_pending_approval(
    svc: CentralNotificationService,
    *,
    plan_id: str,
    action_summary: str,
    allow_loopback_http: bool = False,
) -> list[str]:
    return svc.emit(
        event_type="approval.pending",
        severity="medium",
        summary=f"Plan {plan_id} awaiting approval: {action_summary}",
        metadata={"plan_id": plan_id},
        allow_loopback_http=allow_loopback_http,
    )


def notify_assessment_completed(
    svc: CentralNotificationService,
    *,
    assessment_id: str,
    verified_count: int,
    allow_loopback_http: bool = False,
) -> list[str]:
    return svc.emit(
        event_type="assessment.completed",
        severity="info",
        summary=f"Assessment {assessment_id} completed ({verified_count} verified finding(s))",
        metadata={"assessment_id": assessment_id, "verified_count": verified_count},
        allow_loopback_http=allow_loopback_http,
    )


def notify_provider_failure(
    svc: CentralNotificationService,
    *,
    provider: str,
    category: str,
    allow_loopback_http: bool = False,
) -> list[str]:
    return svc.emit(
        event_type="provider.failure",
        severity="high",
        summary=f"Provider {provider} failed ({category})",
        metadata={"provider": provider, "category": category},
        allow_loopback_http=allow_loopback_http,
    )
