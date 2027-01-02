"""Guard the intentionally minimal CI topology.

Adding a workflow or a CI job is a release-process change, not an incidental
code change. This test makes that decision explicit and reviewable.
"""
from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WORKFLOWS = ROOT / ".github" / "workflows"
ALLOWED_WORKFLOWS = {
    "ci.yml",
    "current-main-qualification.yml",
    "e1-adversarial-qualification.yml",
    "g06-ui-qualification.yml",
    "g08-exact-candidate.yml",
    "production-qualification.yml",
    "phase-guard.yml",
    "release.yml",
}
ALLOWED_CI_JOBS = {
    "plan",
    "engine-v2-e5-systemd-deployment",
    "test",
    "engine-v2-g01-controlled-lab",
    "engine-v2-worker-egress-service-context",
    "full-merge-gate",
}


def _top_level_job_names(text: str) -> set[str]:
    jobs = text.split("\njobs:\n", 1)[1]
    return set(re.findall(r"^  ([a-z][a-z0-9_-]*):\n", jobs, re.MULTILINE))


def test_workflow_set_is_explicit() -> None:
    assert {p.name for p in WORKFLOWS.glob("*.yml")} == ALLOWED_WORKFLOWS


def test_ci_job_set_is_explicit() -> None:
    ci = (WORKFLOWS / "ci.yml").read_text(encoding="utf-8")
    assert _top_level_job_names(ci) == ALLOWED_CI_JOBS


def test_all_workflows_use_the_resolvable_checkout_pin() -> None:
    expected = "actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1"
    for workflow in WORKFLOWS.glob("*.yml"):
        text = workflow.read_text(encoding="utf-8")
        for line in text.splitlines():
            if "actions/checkout@" in line:
                assert expected in line, f"stale checkout pin in {workflow.name}: {line}"
