"""Unified safety admission facade for untrusted input, commands, uploads and sandboxes."""
from __future__ import annotations

from pathlib import Path
from typing import Any

from whaxon.ai.prompt_guard import UntrustedOutputEnvelope, wrap_untrusted_tool_output
from whaxon.ai.scope_policy import read_policy
from whaxon.core.command_policy import CommandPolicyDecision, validate_argv_command, validate_session_command
from whaxon.core.fs_confinement import TaskFilesystemSandbox
from whaxon.core.upload_validator import ValidatedUpload, validate_upload


class SecurityGovernor:
    """Composes fail-closed safety primitives without dispatch authority."""

    def __init__(self, workspace_dir: str | Path, *, read_only_dirs: tuple[Path, ...] = ()) -> None:
        self.filesystem = TaskFilesystemSandbox(
            workspace_dir=Path(workspace_dir),
            read_only_dirs=read_only_dirs,
        )

    def sanitize_tool_output(self, tool_id: str, raw_text: str, *, max_chars: int = 8000) -> UntrustedOutputEnvelope:
        return wrap_untrusted_tool_output(tool_id, raw_text, max_chars=max_chars)

    def validate_argv(self, argv: list[str] | tuple[str, ...]) -> CommandPolicyDecision:
        return validate_argv_command(argv)

    def validate_session(
        self,
        command: str,
        *,
        transport: str,
        allowed_prefixes: tuple[str, ...],
        allow_compound: bool = False,
    ) -> CommandPolicyDecision:
        return validate_session_command(
            command,
            transport=transport,
            allowed_prefixes=allowed_prefixes,
            allow_compound=allow_compound,
        )

    def validate_upload(self, filename: str, payload: bytes, *, max_bytes: int = 25 * 1024 * 1024) -> ValidatedUpload:
        return validate_upload(filename, payload, max_bytes=max_bytes)

    def resolve_write_path(self, relative_path: str) -> Path:
        return self.filesystem.resolve_write_path(relative_path)

    def scope_policy(self, env: dict[str, str] | None = None) -> str:
        return read_policy(env)
