"""Adapter facade for explicitly supplied SARIF scanner output."""
from __future__ import annotations

import json

from ..core.sarif import parse_sarif_document
from .base import Adapter
from .registry import register


class SarifAdapter(Adapter):
    """Normalize SARIF JSON passed as stdout lines; does not execute scanners."""

    tool_id = "sarif"

    def parse(self, lines, ctx=None):
        payload = "\n".join(text for stream, text in lines if stream == "stdout")
        if not payload:
            return []
        try:
            return parse_sarif_document(payload, source=(ctx or {}).get("source", "sarif"))
        except (ValueError, TypeError, json.JSONDecodeError):
            return []


register(SarifAdapter())
