"""Integrated notification governance for rules, filtering, masking, deduplication and delivery."""
from __future__ import annotations

from collections.abc import Callable
from typing import Any

from .notification_outbox import NotificationOutbox
from .notification_service import CentralNotificationService, NotificationRule


class NotificationGovernor:
    """Deterministic notification facade over the central service and durable outbox."""

    def __init__(self, outbox: NotificationOutbox, *, dedup_window_seconds: float = 300.0) -> None:
        self.outbox = outbox
        self.service = CentralNotificationService(
            outbox=outbox,
            dedup_window_seconds=dedup_window_seconds,
        )

    def add_rule(self, rule: NotificationRule) -> None:
        self.service.add_rule(rule)

    def emit(
        self,
        *,
        event_type: str,
        severity: str,
        summary: str,
        metadata: dict[str, Any] | None = None,
        allow_loopback_http: bool = False,
    ) -> list[str]:
        return self.service.emit(
            event_type=event_type,
            severity=severity,
            summary=summary,
            metadata=metadata,
            allow_loopback_http=allow_loopback_http,
        )

    def pending(self) -> list[Any]:
        return self.outbox.list_items(status="pending")

    def dispatch(
        self,
        senders: dict[str, Callable[[str, dict[str, Any]], Any]],
        *,
        limit: int = 100,
    ) -> dict[str, int]:
        def send(item: Any) -> None:
            sender = senders.get(item.channel)
            if sender is None:
                raise ValueError(f"no sender registered for channel {item.channel!r}")
            sender(item)

        return self.outbox.dispatch_pending(send, limit=limit)
