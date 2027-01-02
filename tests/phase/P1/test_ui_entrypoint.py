"""P1 regression for the installed launcher selecting the canonical V2 UI."""
from __future__ import annotations

from pathlib import Path


ROOT = Path(__file__).resolve().parents[3]


def test_up_command_advertises_canonical_v2_ui() -> None:
    source = (ROOT / "src/whaxon/interfaces/cli/up_cmd.py").read_text(encoding="utf-8")
    assert 'http://127.0.0.1:{port}/ui-v2' in source
    assert 'http://127.0.0.1:{port}/ui")' not in source
