"""Source-code review assistance (A156): bounded snippet loading and sink extraction."""
from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

_SINK_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("sql_string_format", re.compile(r"(?i)\bexecute\s*\(\s*f?['\"].*(?:\{|\+|%s)")),
    ("shell_exec", re.compile(r"\b(?:subprocess\.(?:run|Popen|call)|os\.system)\s*\(")),
    ("unsafe_deserialization", re.compile(r"\b(?:pickle\.loads|yaml\.load)\s*\(")),
    ("eval_exec", re.compile(r"\b(?:eval|exec)\s*\(")),
)


@dataclass(frozen=True)
class CodeReviewHit:
    file_path: str
    line_number: int
    pattern_id: str
    line_text: str


def scan_source_for_review_hits(
    root_dir: str | Path,
    rel_path: str,
    *,
    max_bytes: int = 512 * 1024,
) -> list[CodeReviewHit]:
    """Scan a bounded repo-relative source file for review-worthy sink patterns."""
    root = Path(root_dir).resolve()
    target = (root / rel_path).resolve()
    if not target.is_relative_to(root) or not target.is_file():
        raise ValueError(f"invalid source path: {rel_path!r}")
    raw = target.read_bytes()
    if len(raw) > max_bytes:
        raise ValueError("source file exceeds review size limit")
    text = raw.decode("utf-8", errors="replace")
    hits: list[CodeReviewHit] = []
    for idx, line in enumerate(text.splitlines(), start=1):
        for pid, pat in _SINK_PATTERNS:
            if pat.search(line):
                hits.append(CodeReviewHit(rel_path, idx, pid, line.strip()[:200]))
    return hits
