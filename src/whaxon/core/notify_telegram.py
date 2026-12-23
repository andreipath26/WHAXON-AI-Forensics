"""Telegram notification adapter (A194) with MarkdownV2 escaping and chat-ID validation."""
from __future__ import annotations

import re

_CHAT_ID_RE = re.compile(r"^-?\d{5,20}$")
_MD_V2_ESCAPE_RE = re.compile(r"([_*\[\]()~`>#+\-=|{}.!\\])")


def escape_markdown_v2(text: str) -> str:
    return _MD_V2_ESCAPE_RE.sub(r"\\\1", text)


def build_telegram_payload(
    *,
    chat_id: str,
    title: str,
    body: str,
    disable_notification: bool = False,
) -> dict[str, object]:
    """Build a bounded Telegram sendMessage payload."""
    clean_chat = chat_id.strip()
    if not _CHAT_ID_RE.fullmatch(clean_chat):
        raise ValueError(f"invalid Telegram chat_id: {chat_id!r}")
    text = f"*{escape_markdown_v2(title[:120])}*\n{escape_markdown_v2(body[:3000])}"
    return {
        "chat_id": clean_chat,
        "text": text,
        "parse_mode": "MarkdownV2",
        "disable_notification": bool(disable_notification),
    }
