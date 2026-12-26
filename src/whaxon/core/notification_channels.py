"""Safe notification channel payload adapters (email, Telegram and enterprise hooks)."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class NotificationEnvelope:
    channel: str
    destination: str
    payload: dict[str, Any]


def email_envelope(destination: str, *, subject: str, body: str) -> NotificationEnvelope:
    if "@" not in destination or not subject.strip() or not body.strip():
        raise ValueError("email notification requires destination, subject and body")
    return NotificationEnvelope("email", destination.strip(), {"subject": subject.strip(), "body": body})


def telegram_envelope(chat_id: str, *, text: str) -> NotificationEnvelope:
    if not chat_id.strip() or not text.strip():
        raise ValueError("Telegram notification requires chat_id and text")
    return NotificationEnvelope("telegram", chat_id.strip(), {"text": text})


def enterprise_webhook_envelope(destination: str, *, event_type: str, payload: dict[str, Any]) -> NotificationEnvelope:
    if not destination.startswith("https://") or not event_type.strip():
        raise ValueError("enterprise webhook requires HTTPS destination and event type")
    return NotificationEnvelope(
        "enterprise",
        destination.rstrip("/"),
        {"event_type": event_type.strip(), "payload": dict(payload)},
    )
