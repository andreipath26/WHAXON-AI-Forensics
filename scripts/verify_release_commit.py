"""Fail closed before publishing a tagged release."""
from __future__ import annotations

import json
import os
import subprocess
from urllib.request import Request, urlopen


def verify_main_ancestry(commit_sha: str) -> None:
    """Require the tagged commit to be reachable from the fetched main branch."""
    subprocess.run(
        ["git", "merge-base", "--is-ancestor", commit_sha, "FETCH_HEAD"],
        check=True,
    )


def has_green_ci_for_exact_commit(
    repository: str,
    commit_sha: str,
    token: str,
    *,
    opener=urlopen,
) -> bool:
    """Return whether the generic CI workflow passed for this exact SHA."""
    return has_green_workflows_for_exact_commit(
        repository, commit_sha, token, ("CI",), opener=opener
    )["CI"]


def has_green_workflows_for_exact_commit(
    repository: str,
    commit_sha: str,
    token: str,
    workflow_names: tuple[str, ...],
    *,
    opener=urlopen,
) -> dict[str, bool]:
    """Return pass/fail for every required workflow on the exact main SHA."""
    request = Request(
        f"https://api.github.com/repos/{repository}/actions/runs"
        f"?head_sha={commit_sha}&per_page=100",
        headers={
            "Accept": "application/vnd.github+json",
            "Authorization": f"Bearer {token}",
            "X-GitHub-Api-Version": "2022-11-28",
        },
    )
    with opener(request, timeout=20) as response:
        runs = json.load(response)["workflow_runs"]
    return {
        name: any(
            run.get("name") == name
            and run.get("event") == "push"
            and run.get("head_branch") == "main"
            and run.get("head_sha") == commit_sha
            and run.get("status") == "completed"
            and run.get("conclusion") == "success"
            for run in runs
        )
        for name in workflow_names
    }


def has_green_g08_for_exact_commit(
    repository: str,
    commit_sha: str,
    token: str,
    *,
    opener=urlopen,
) -> bool:
    """Require the dedicated exact-candidate G08 workflow for this SHA."""
    return has_green_workflows_for_exact_commit(
        repository,
        commit_sha,
        token,
        ("G08 exact-candidate qualification",),
        opener=opener,
    )["G08 exact-candidate qualification"]


def main() -> None:
    repository = os.environ["GITHUB_REPOSITORY"]
    commit_sha = os.environ["GITHUB_SHA"]
    token = os.environ["GH_TOKEN"]

    subprocess.run(["git", "fetch", "--no-tags", "origin", "main"], check=True)
    verify_main_ancestry(commit_sha)
    required = (
        "CI",
        "Production qualification evidence",
        "Offline installation qualification",
        "Upgrade and rollback qualification",
        "G08 exact-candidate qualification",
    )
    results = has_green_workflows_for_exact_commit(repository, commit_sha, token, required)
    missing = [name for name, passed in results.items() if not passed]
    if missing:
        raise SystemExit(
            "Refusing release: required exact-candidate workflows are not green for "
            f"{commit_sha}: {', '.join(missing)}"
        )
    print(f"Exact release commit {commit_sha} is on main and passed: {', '.join(required)}")


if __name__ == "__main__":
    main()
