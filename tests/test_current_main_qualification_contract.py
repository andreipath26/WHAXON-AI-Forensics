from pathlib import Path

WORKFLOW = Path(__file__).parents[1] / ".github" / "workflows" / "current-main-qualification.yml"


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
    assert "WHAXON_TEST_CHROMIUM=$chromium" in workflow
    assert "executable_path=str(executable)" in fixture
    assert "system_chrome" not in fixture
