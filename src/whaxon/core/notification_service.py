"""Central notification service with rules, filtering, templates, and deduplication (A191, A192, A197, A199, A202)."""
from __future__ import annotations

import hashlib
import time
from dataclasses import dataclass, field
from typing import Any

from .notification_outbox import NotificationOutbox

_SEVERITY_ORDER = {"info": 0, "low": 1, "medium": 2, "high": 3, "critical": 4}


@dataclass(frozen=True)
class NotificationRule:
    rule_id: str
    event_prefix: str
    min_severity: str
    channel: str
    destination: str
    template: str = "[{severity}] {event_type}: {summary}"


@dataclass
class CentralNotificationService:
    """Routes events through rules, severity filters, templates, and dedup windows."""

    outbox: NotificationOutbox
    dedup_window_seconds: float = 300.0
    _rules: list[NotificationRule] = field(default_factory=list)
    _recent_hashes: dict[str, float] = field(default_factory=dict)

    def add_rule(self, rule: NotificationRule) -> None:
        if rule.min_severity.lower() not in _SEVERITY_ORDER:
            raise ValueError(f"invalid min_severity: {rule.min_severity!r}")
        self._rules.append(rule)

    def _is_duplicate(self, key_material: str, now: float) -> bool:
        digest = hashlib.sha256(key_material.encode("utf-8")).hexdigest()
        last = self._recent_hashes.get(digest)
        if last is not None and (now - last) < self.dedup_window_seconds:
            return True
        self._recent_hashes[digest] = now
        return False

    def emit(
        self,
        *,
        event_type: str,
        severity: str,
        summary: str,
        metadata: dict[str, Any] | None = None,
        allow_loopback_http: bool = False,
    ) -> list[str]:
        sev = severity.strip().lower()
        if sev not in _SEVERITY_ORDER:
            raise ValueError(f"invalid severity: {severity!r}")

        now = time.time()
        enqueued_ids: list[str] = []
        for rule in self._rules:
            if not event_type.startswith(rule.event_prefix):
                continue
            if _SEVERITY_ORDER[sev] < _SEVERITY_ORDER[rule.min_severity.lower()]:
                continue
            dedup_key = f"{rule.rule_id}|{event_type}|{sev}|{summary}"
            if self._is_duplicate(dedup_key, now):
                continue
            rendered = rule.template.format(
                severity=sev.upper(),
                event_type=event_type,
                summary=summary,
            )
            oid = self.outbox.enqueue(
                channel=rule.channel,
                destination=rule.destination,
                event_type=event_type,
                payload={"message": rendered, "severity": sev, "metadata": dict(metadata or {})},
                allow_loopback_http=allow_loopback_http,
            )
            enqueued_ids.append(oid)
        return enqueued_ids
