"""Explicit fail-closed gates for retired direct-execution interfaces."""
from __future__ import annotations


class LegacyExecutionRetired(RuntimeError):
    """Raised when a removed direct-execution compatibility seam is invoked."""


def legacy_gui_execution_enabled() -> bool:
    """Legacy Qt direct dispatch is retired; environment flags cannot enable it."""
    return False


__all__ = ["LegacyExecutionRetired", "legacy_gui_execution_enabled"]
