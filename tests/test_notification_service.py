"""Tests for central notification service rules, filtering, templates, and dedup."""
from __future__ import annotations

from whaxon.core.notification_outbox import NotificationOutbox
from whaxon.core.notification_service import (
    CentralNotificationService,
    NotificationRule,
)


def test_notification_service_filters_renders_and_deduplicates(tmp_path) -> None:
    outbox = NotificationOutbox(tmp_path / "outbox.db")
    svc = CentralNotificationService(outbox=outbox, dedup_window_seconds=60.0)
    svc.add_rule(
        NotificationRule(
            rule_id="high-findings",
            event_prefix="finding.",
            min_severity="high",
            channel="webhook",
            destination="https://hooks.example.com/sec",
        )
    )

    # Below min_severity -> ignored
    assert svc.emit(event_type="finding.new", severity="low", summary="Info banner") == []

    # Matching -> enqueued
    ids1 = svc.emit(event_type="finding.verified", severity="high", summary="SQLi on /login")
    assert len(ids1) == 1

    # Duplicate within dedup window -> suppressed
    ids2 = svc.emit(event_type="finding.verified", severity="high", summary="SQLi on /login")
    assert ids2 == []

    items = outbox.list_items()
    assert len(items) == 1
    assert items[0].payload["message"] == "[HIGH] finding.verified: SQLi on /login"
