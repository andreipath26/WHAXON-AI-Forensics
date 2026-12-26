"""Tests for Batch 11 items 11-16: interpretation, remediation guidance, webhook, masking, history, lifecycle events."""
from __future__ import annotations

from whaxon.core.evidence_interpretation import interpretation_checklist
from whaxon.core.lifecycle_notifications import (
    notify_assessment_completed,
    notify_pending_approval,
    notify_provider_failure,
)
from whaxon.core.notification_outbox import NotificationOutbox
from whaxon.core.notification_service import CentralNotificationService, NotificationRule
from whaxon.core.notify_history import NotificationDeliveryHistory, next_retry_delay_seconds
from whaxon.core.notify_masking import mask_notification_payload
from whaxon.core.notify_webhook import build_signed_webhook_request
from whaxon.core.remediation_guidance import remediation_validation_steps


def test_guidance_webhook_masking_history_and_lifecycle_events(tmp_path) -> None:
    assert len(interpretation_checklist("sqli")) >= 2
    assert len(remediation_validation_steps("xss")) >= 2

    url, headers, body = build_signed_webhook_request(
        webhook_url="https://hooks.example.com/whaxon",
        event_type="finding.verified",
        payload={"id": "f1"},
        signing_secret=b"sec",
    )
    assert url.startswith("https://")
    assert headers["X-Whaxon-Signature-256"].startswith("sha256=")
    assert b"finding.verified" in body

    masked = mask_notification_payload({"api_key": "123", "msg": "ok"})
    assert masked["api_key"] == "[REDACTED]"

    assert next_retry_delay_seconds(0, base=5.0) == 5.0
    assert next_retry_delay_seconds(2, base=5.0) == 20.0
    dh = NotificationDeliveryHistory()
    dh.record(outbox_id="o1", attempt_number=1, succeeded=True)
    assert len(dh.for_item("o1")) == 1

    outbox = NotificationOutbox(tmp_path / "outbox.db")
    svc = CentralNotificationService(outbox=outbox)
    svc.add_rule(NotificationRule("all", "", "info", "webhook", "https://hooks.example.com/all"))
    assert len(notify_pending_approval(svc, plan_id="p1", action_summary="nmap")) == 1
    assert len(notify_assessment_completed(svc, assessment_id="a1", verified_count=2)) == 1
    assert len(notify_provider_failure(svc, provider="openai", category="overload")) == 1
