import re
from pathlib import Path

WORKFLOW = Path(__file__).parents[1] / ".github" / "workflows" / "current-main-qualification.yml"
ROOT = WORKFLOW.parents[2]


def test_current_main_qualification_covers_required_gates() -> None:
    text = WORKFLOW.read_text(encoding="utf-8")
    for job in ("lab:", "deployment:", "recovery:", "e1:", "browser:", "g08:", "production:", "gate:"):
        assert f"\n  {job}" in text
    assert "branches: [main]" in text
    assert "git merge-base --is-ancestor \"$actual\" origin/main" in text


def test_browser_qualification_exports_the_provisioned_executable() -> None:
    workflow = WORKFLOW.read_text(encoding="utf-8")
    fixture = (Path(__file__).parents[0] / "conftest.py").read_text(encoding="utf-8")
    assert "python -m playwright install --with-deps chromium" in workflow
    assert "scripts/check_chromium.py --github-env \"$GITHUB_ENV\"" in workflow
    assert "WHAXON_TEST_CHROMIUM=$chromium" not in workflow
    assert "executable_path=str(executable)" in fixture
    assert "system_chrome" not in fixture


def test_qualification_workflows_reference_files_in_the_candidate_source() -> None:
    """Catch stale workflow paths before a protected qualification run."""
    workflow_names = (
        "current-main-qualification.yml",
        "e1-adversarial-qualification.yml",
        "g06-ui-qualification.yml",
        "g08-exact-candidate.yml",
        "production-qualification.yml",
    )
    pattern = re.compile(r"(?<![\w/-])(?:tests|scripts)/[\w./-]+\.py")
    references = set()
    for name in workflow_names:
        references.update(pattern.findall((WORKFLOW.parent / name).read_text(encoding="utf-8")))
    missing = sorted(path for path in references if not (ROOT / path).is_file())
    assert not missing, f"qualification workflows reference missing files: {missing}"
