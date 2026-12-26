"""Tests for compound-command policy enforcement (A071)."""
from __future__ import annotations

import pytest

from whaxon.core.command_policy import (
    CommandPolicyError,
    validate_argv_command,
    validate_session_command,
)


def test_argv_rejects_shell_separators_and_control_chars() -> None:
    ok = validate_argv_command(["nmap", "-sV", "10.0.0.5"])
    assert ok.allowed is True
    with pytest.raises(CommandPolicyError, match="shell separator"):
        validate_argv_command(["nmap", "10.0.0.5;id"])
    with pytest.raises(CommandPolicyError, match="control characters"):
        validate_argv_command(["nmap", "10.0.0.5\n"])


def test_session_command_policy_across_transports() -> None:
    with pytest.raises(CommandPolicyError, match="compound separator"):
        validate_session_command(
            "whoami && id", transport="ssh", allowed_prefixes=("whoami", "id"), allow_compound=False
        )

    allowed = validate_session_command(
        "whoami && id", transport="ssh", allowed_prefixes=("whoami", "id"), allow_compound=True
    )
    assert allowed.tokens == ("whoami", "id")

    with pytest.raises(CommandPolicyError, match="not in allowlist"):
        validate_session_command(
            "whoami && rm", transport="ssh", allowed_prefixes=("whoami", "id"), allow_compound=True
        )
