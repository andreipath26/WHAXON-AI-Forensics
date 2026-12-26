"""Notification delivery history and retry schedule policy (A200, A201)."""
from __future__ import annotations

import time
from dataclasses import dataclass, field


def next_retry_delay_seconds(attempt: int, *, base: float = 5.0, max_delay: float = 300.0) -> float:
    return min(max_delay, base * (2 ** max(0, attempt)))


@dataclass(frozen=True)
class DeliveryAttemptRecord:
    outbox_id: str
    attempt_number: int
    succeeded: bool
    detail: str
    recorded_at: float


@dataclass
class NotificationDeliveryHistory:
    """Tracks per-outbox-item delivery attempt history."""

    _records: list[DeliveryAttemptRecord] = field(default_factory=list)

    def record(self, *, outbox_id: str, attempt_number: int, succeeded: bool, detail: str = "") -> DeliveryAttemptRecord:
        rec = DeliveryAttemptRecord(
            outbox_id=outbox_id,
            attempt_number=attempt_number,
            succeeded=succeeded,
            detail=detail[:300],
            recorded_at=time.time(),
        )
        self._records.append(rec)
        return rec

    def for_item(self, outbox_id: str) -> list[DeliveryAttemptRecord]:
        return [r for r in self._records if r.outbox_id == outbox_id]
