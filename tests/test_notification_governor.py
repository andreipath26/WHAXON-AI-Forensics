from __future__ import annotations

from pathlib import Path

from whaxon.core.notification_governor import NotificationGovernor
from whaxon.core.notification_outbox import NotificationOutbox
from whaxon.core.notification_service import NotificationRule


def test_notification_governor_routes_deduplicates_and_dispatches(tmp_path: Path) -> None:
    outbox = NotificationOutbox(tmp_path / "notifications.db")
    gov = NotificationGovernor(outbox)
    gov.add_rule(NotificationRule(
        rule_id="critical-webhook",
        event_prefix="finding.",
        min_severity="high",
        channel="webhook",
        destination="https://notify.example.test/hook",
    ))
    first = gov.emit(event_type="finding.created", severity="critical", summary="SQLi")
    second = gov.emit(event_type="finding.created", severity="critical", summary="SQLi")
    assert len(first) == 1
    assert second == []
    sent = []
    result = gov.dispatch({"webhook": lambda destination, payload: sent.append((destination, payload))})
    assert result["delivered"] == 1
    assert len(sent) == 1
    assert not gov.pending()
