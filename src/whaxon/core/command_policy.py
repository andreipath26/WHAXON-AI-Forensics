"""Compound-command policy enforcement across execution transports (A071)."""
from __future__ import annotations

import re
from dataclasses import dataclass

_CONTROL_CHAR_RE = re.compile(r"[\x00-\x1f\x7f]")
_SHELL_SEPARATOR_TOKENS = ("&&", "||", ";", "|", "`", "$(", "${", "\n", "\r", ">", "<")
_SUPPORTED_TRANSPORTS = frozenset({"argv", "ssh", "smb", "wmi", "msf"})


class CommandPolicyError(ValueError):
    """Raised when a command violates transport or compound-command policy."""


@dataclass(frozen=True)
class CommandPolicyDecision:
    allowed: bool
    transport: str
    reason: str
    tokens: tuple[str, ...]


def validate_argv_command(argv: list[str] | tuple[str, ...]) -> CommandPolicyDecision:
    """Validate an argv-based tool invocation (no shell separators or control chars)."""
    if not argv:
        raise CommandPolicyError("command argv must not be empty")
    cleaned: list[str] = []
    for arg in argv:
        if not isinstance(arg, str) or not arg:
            raise CommandPolicyError("command arguments must be non-empty strings")
        if _CONTROL_CHAR_RE.search(arg):
            raise CommandPolicyError("control characters are forbidden in argv")
        for sep in _SHELL_SEPARATOR_TOKENS:
            if sep in arg:
                raise CommandPolicyError(f"shell separator {sep!r} forbidden in argv")
        cleaned.append(arg)
    return CommandPolicyDecision(
        allowed=True,
        transport="argv",
        reason="validated argv invocation",
        tokens=tuple(cleaned),
    )


def validate_session_command(
    command: str,
    *,
    transport: str,
    allowed_prefixes: tuple[str, ...],
    allow_compound: bool = False,
) -> CommandPolicyDecision:
    """Validate a session command (ssh/smb/wmi/msf) against separator and prefix policy."""
    t = transport.strip().lower()
    if t not in _SUPPORTED_TRANSPORTS or t == "argv":
        raise CommandPolicyError(f"unsupported session transport: {transport!r}")
    if not isinstance(command, str) or not command.strip():
        raise CommandPolicyError("session command must be non-empty")
    if _CONTROL_CHAR_RE.search(command):
        raise CommandPolicyError("control characters are forbidden in session command")

    if not allow_compound:
        for sep in _SHELL_SEPARATOR_TOKENS:
            if sep in command:
                raise CommandPolicyError(
                    f"compound separator {sep!r} rejected for {t} transport"
                )
        segments = [command.strip()]
    else:
        segments = [seg.strip() for seg in re.split(r"\s*(?:&&|;)\s*", command) if seg.strip()]
        if not segments:
            raise CommandPolicyError("empty compound command")
        for sep in ("||", "|", "`", "$(", "${", ">", "<"):
            if sep in command:
                raise CommandPolicyError(
                    f"disallowed shell operator {sep!r} in compound {t} command"
                )

    for seg in segments:
        head = seg.split()[0]
        if head not in allowed_prefixes:
            raise CommandPolicyError(
                f"command {head!r} not in allowlist for {t} transport"
            )

    return CommandPolicyDecision(
        allowed=True,
        transport=t,
        reason="validated session command",
        tokens=tuple(segments),
    )
