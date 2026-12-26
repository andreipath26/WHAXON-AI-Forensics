"""Operator chat bridge (A203): authenticated operator command parsing without implicit approval."""
from __future__ import annotations

import hashlib
import hmac
from dataclasses import dataclass

_ALLOWED_VERBS = frozenset({"status", "pause", "cancel", "approve_plan", "reject_plan"})


class ChatBridgeError(ValueError):
    """Raised when an operator chat bridge message fails auth or command policy."""


@dataclass(frozen=True)
class OperatorBridgeCommand:
    operator_id: str
    channel: str
    verb: str
    target_id: str
    explicit_approval: bool


def parse_operator_bridge_command(
    *,
    operator_id: str,
    channel: str,
    raw_text: str,
    signature_hex: str,
    shared_secret: bytes,
) -> OperatorBridgeCommand:
    """Verify HMAC signature and parse a bounded operator command."""
    if not operator_id.strip() or not channel.strip():
        raise ChatBridgeError("operator_id and channel are required")
    expected = hmac.new(shared_secret, f"{operator_id}:{channel}:{raw_text}".encode(), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expected, signature_hex.strip().lower()):
        raise ChatBridgeError("invalid operator bridge signature")

    parts = raw_text.strip().split()
    if not parts or parts[0].lstrip("/") not in _ALLOWED_VERBS:
        raise ChatBridgeError("unsupported bridge command verb")
    verb = parts[0].lstrip("/")
    target_id = parts[1] if len(parts) > 1 else ""
    if verb in {"cancel", "approve_plan", "reject_plan"} and not target_id:
        raise ChatBridgeError(f"command {verb!r} requires a target_id")
    return OperatorBridgeCommand(
        operator_id=operator_id.strip(),
        channel=channel.strip(),
        verb=verb,
        target_id=target_id,
        explicit_approval=(verb == "approve_plan"),
    )
