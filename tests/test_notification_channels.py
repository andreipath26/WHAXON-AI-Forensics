from __future__ import annotations

from whaxon.core.notification_channels import (
    email_envelope,
    enterprise_webhook_envelope,
    telegram_envelope,
)


def test_notification_channel_adapters_create_bounded_envelopes() -> None:
    assert email_envelope("operator@example.test", subject="Alert", body="Finding") .channel == "email"
    assert telegram_envelope("chat-1", text="Alert").channel == "telegram"
    assert enterprise_webhook_envelope("https://siem.example.test/hook", event_type="finding.created", payload={"id": "f1"}).channel == "enterprise"
