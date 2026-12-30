"""Keep current-main qualification runners provisioned for their test imports."""

from __future__ import annotations

import re
from pathlib import Path


WORKFLOW = (
    Path(__file__).resolve().parents[1]
    / ".github"
    / "workflows"
    / "current-main-qualification.yml"
)


def _job(name: str) -> str:
    text = WORKFLOW.read_text(encoding="utf-8")
    match = re.search(
        rf"(?ms)^  {re.escape(name)}:\n(.*?)(?=^  [a-z][a-z0-9_-]*:\n|\Z)",
        text,
    )
    assert match is not None, f"missing current-main qualification job: {name}"
    return match.group(1)


def test_controlled_lab_generates_ephemeral_required_msf_password():
    lab = _job("lab")
    assert "docker compose -f docker-compose.g01-lab.yml config --quiet" in lab
    assert 'G01_MSF_PASS="$(openssl rand -hex 24)"' in lab
    assert 'echo "::add-mask::$G01_MSF_PASS"' in lab
    assert 'echo "G01_MSF_PASS=$G01_MSF_PASS" >> "$GITHUB_ENV"' in lab
    assert 'G01_SENSITIVE_KEY_FILE=$RUNNER_TEMP/whaxon-lab-vault.key' in lab
    assert '>> "$GITHUB_ENV"' in lab


def test_recovery_and_e1_install_web_extra_for_flask_imports():
    for job in ("recovery", "e1"):
        source = _job(job)
        assert '".[dev,web]"' in source, (
            f"{job} imports Flask web API code and must provision the web extra"
        )
