"""WHAXON adapter for already-produced BBOT JSONL output.

This module parses records only. Process creation and network policy remain the
responsibility of the separately qualified tool execution boundary.
"""
from __future__ import annotations

from ..core.bbot_adapter import parse_bbot_jsonl
from .base import Adapter
from .registry import register


class BbotAdapter(Adapter):
    tool_id = "bbot"

    def parse(self, lines: list[tuple[str, str]], ctx: dict | None = None):
        return parse_bbot_jsonl(text for stream, text in lines if stream == "stdout")


register(BbotAdapter())
