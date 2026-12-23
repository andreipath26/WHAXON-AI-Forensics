"""Notification sensitive-information masking (A198)."""
from __future__ import annotations

from typing import Any

from .redactor import redact_mapping


def mask_notification_payload(payload: dict[str, Any]) -> dict[str, Any]:
    """Redact credentials, tokens, and secrets before outbound notification delivery."""
    return dict(redact_mapping(payload))
