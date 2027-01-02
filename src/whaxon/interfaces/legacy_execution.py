"""Fail-closed exception for retired direct-execution interfaces."""
from __future__ import annotations


class LegacyExecutionRetired(RuntimeError):
    """Raised when a removed direct-execution compatibility seam is invoked."""


__all__ = ["LegacyExecutionRetired"]
