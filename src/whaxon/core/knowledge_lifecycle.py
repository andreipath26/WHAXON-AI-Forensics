"""Knowledge lifecycle management (A010): freshness, staleness, and deprecation."""
from __future__ import annotations

import time
from dataclasses import dataclass


@dataclass
class KnowledgeItemState:
    item_id: str
    source: str
    ingested_at: float
    freshness_ttl_days: int = 90
    deprecated: bool = False
    deprecation_reason: str = ""

    def is_stale(self, *, now: float | None = None) -> bool:
        ref = float(now if now is not None else time.time())
        return (ref - self.ingested_at) > (self.freshness_ttl_days * 86400)

    def deprecate(self, reason: str) -> None:
        if not reason.strip():
            raise ValueError("deprecation reason is required")
        self.deprecated = True
        self.deprecation_reason = reason.strip()

    def refresh(self, *, now: float | None = None) -> None:
        self.ingested_at = float(now if now is not None else time.time())
        self.deprecated = False
        self.deprecation_reason = ""
