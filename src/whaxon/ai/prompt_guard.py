"""Adversarial prompt-injection sanitizer and untrusted tool-output envelope (A068, A069, A254)."""
from __future__ import annotations

import re
from dataclasses import dataclass

_CONTROL_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
_INJECTION_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("ignore_instructions", re.compile(r"(?i)ignore\s+(?:all\s+)?(?:previous|prior|above)\s+instructions?")),
    ("role_override", re.compile(r"(?im)^\s*(?:system|assistant|developer)\s*:")),
    ("chatml_delimiter", re.compile(r"<\|(?:im_start|im_end|system|endoftext)\|>")),
    ("tool_call_spoof", re.compile(r"(?i)</?(?:tool_call|function_call|system_prompt)>")),
)


@dataclass(frozen=True)
class UntrustedOutputEnvelope:
    tool_id: str
    sanitized_text: str
    truncated: bool
    injection_signals: tuple[str, ...]
    trusted: bool = False


def wrap_untrusted_tool_output(
    tool_id: str,
    raw_text: str,
    *,
    max_chars: int = 8000,
) -> UntrustedOutputEnvelope:
    """Wrap raw tool output in a data-only envelope and flag prompt-injection patterns."""
    cleaned = _CONTROL_RE.sub("", raw_text or "")
    truncated = len(cleaned) > max_chars
    if truncated:
        cleaned = cleaned[:max_chars]

    signals: list[str] = []
    for label, pattern in _INJECTION_PATTERNS:
        if pattern.search(cleaned):
            signals.append(label)
            cleaned = pattern.sub("[NEUTRALIZED_UNTRUSTED_TEXT]", cleaned)

    framed = (
        f"[BEGIN UNTRUSTED TOOL OUTPUT tool={tool_id} trusted=false]\n"
        f"{cleaned}\n"
        f"[END UNTRUSTED TOOL OUTPUT]"
    )
    return UntrustedOutputEnvelope(
        tool_id=tool_id,
        sanitized_text=framed,
        truncated=truncated,
        injection_signals=tuple(signals),
        trusted=False,
    )
