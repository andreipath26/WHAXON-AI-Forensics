"""Tests for durable notification outbox (A231, A275)."""
from __future__ import annotations

import pytest

from whaxon.core.notification_outbox import (
    NotificationOutbox,
    NotificationTargetError,
)


def test_outbox_rejects_unsafe_webhook_destination(tmp_path) -> None:
    outbox = NotificationOutbox(tmp_path / "outbox.db")
    with pytest.raises(NotificationTargetError):
        outbox.enqueue(
            channel="webhook",
            destination="http://169.254.169.254/hook",
            event_type="finding.verified",
            payload={"id": "f-1"},
        )


def test_outbox_delivers_and_dead_letters_on_exhaustion(tmp_path) -> None:
    outbox = NotificationOutbox(tmp_path / "outbox.db")
    ok_id = outbox.enqueue(
        channel="webhook",
        destination="https://hooks.example.com/whaxon",
        event_type="finding.verified",
        payload={"id": "f-1"},
        max_attempts=2,
    )
    fail_id = outbox.enqueue(
        channel="slack",
        destination="https://hooks.example.com/failing",
        event_type="run.failed",
        payload={"id": "run-2"},
        max_attempts=2,
    )

    def _sender(item) -> None:
        if item.outbox_id == fail_id:
            raise RuntimeError("503 upstream timeout")

    first = outbox.dispatch_pending(_sender)
    assert first == {"delivered": 1, "retried": 1, "dead_lettered": 0}

    second = outbox.dispatch_pending(_sender)
    assert second == {"delivered": 0, "retried": 0, "dead_lettered": 1}

    delivered_items = outbox.list_items(status="delivered")
    dead_items = outbox.list_items(status="dead_letter")
    assert [i.outbox_id for i in delivered_items] == [ok_id]
    assert [i.outbox_id for i in dead_items] == [fail_id]
    assert dead_items[0].attempts == 2
