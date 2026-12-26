"""Patch comparison assistance (A157): unified diff analysis for remediation review."""
from __future__ import annotations

import difflib
from dataclasses import dataclass


@dataclass(frozen=True)
class PatchComparisonSummary:
    added_lines: int
    removed_lines: int
    hunks: int
    unified_diff: str
    requires_retest: bool = True


def compare_patch_versions(
    before_text: str,
    after_text: str,
    *,
    file_label: str = "target.py",
) -> PatchComparisonSummary:
    """Compute a deterministic unified diff summary; never marks a finding fixed."""
    before_lines = before_text.splitlines(keepends=True)
    after_lines = after_text.splitlines(keepends=True)
    diff_lines = list(
        difflib.unified_diff(
            before_lines,
            after_lines,
            fromfile=f"a/{file_label}",
            tofile=f"b/{file_label}",
        )
    )
    added = sum(1 for ln in diff_lines if ln.startswith("+") and not ln.startswith("+++"))
    removed = sum(1 for ln in diff_lines if ln.startswith("-") and not ln.startswith("---"))
    hunks = sum(1 for ln in diff_lines if ln.startswith("@@"))
    return PatchComparisonSummary(
        added_lines=added,
        removed_lines=removed,
        hunks=hunks,
        unified_diff="".join(diff_lines),
        requires_retest=True,
    )
