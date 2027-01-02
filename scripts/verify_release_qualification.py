"""Fail closed unless external/manual release acceptance and evidence qualify the tag.

The ordinary "Production qualification evidence" CI job runs in inventory
mode and is green even when its report says HOLD. It is not publication
authorization. This preflight requires both a signed-off active gate manifest
and a retained QUALIFIED report from an exact-main run.
"""
from __future__ import annotations

import hashlib
import io
import json
import os
import re
import tomllib
import zipfile
from pathlib import Path
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

from scripts.validate_production_qualification import load_manifest, required_checks


class _StripAuthRedirect(HTTPRedirectHandler):
    """Do not forward the Actions API bearer token to artifact CDN hosts."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if urlsplit(newurl).scheme != "https":
            raise ValueError("qualification artifact redirects must use HTTPS")
        redirected = super().redirect_request(
            req, fp, code, msg, headers, newurl,
        )
        if redirected is not None and (
            urlsplit(req.full_url).hostname != urlsplit(newurl).hostname
        ):
            redirected.remove_header("Authorization")
        return redirected


_safe_urlopen = build_opener(_StripAuthRedirect()).open


ROOT = Path(__file__).resolve().parents[1]
_HEX_SHA = re.compile(r"^[0-9a-f]{40}$")
_REPORT = "production-qualification-report.json"
_DIGEST = _REPORT + ".sha256"
_ARTIFACT_MANIFEST = "release-artifact-manifest.json"


# Reviewer and operator declarations are committed source metadata. An exact
# self-referential commit SHA cannot be embedded in that same commit; if a row
# supplies one, validate it, but bind the actual release candidate to its SHA
# through the independently retained production qualification report.

def require_manual_acceptance(path: Path, sha: str) -> None:
    data = json.loads(path.read_text(encoding="utf-8"))
    gates = data.get("engine_gates", []) + data.get("ui_gates", [])
    expected = {f"E{i}" for i in range(1, 10)} | {f"D{i}" for i in range(1, 7)}
    actual = {gate.get("id") for gate in gates if isinstance(gate, dict)}
    if actual != expected or len(gates) != len(expected):
        raise ValueError("active release gate inventory is incomplete")
    for gate in gates:
        external = gate.get("external_evidence")
        if (
            gate.get("classification") != "ACCEPTED"
            or not isinstance(external, dict)
            or (external.get("candidate_sha") is not None
                and external.get("candidate_sha") != sha)
            or not isinstance(external.get("reviewed_by"), str)
            or not external["reviewed_by"].strip()
            or not isinstance(external.get("proof"), str)
            or not external["proof"].strip()
        ):
            raise ValueError(f"{gate['id']} lacks exact-candidate external sign-off")
    operator = data.get("release_authorization")
    if (
        not isinstance(operator, dict)
        or (operator.get("candidate_sha") is not None
            and operator.get("candidate_sha") != sha)
        or not isinstance(operator.get("approved_by"), str)
        or not operator["approved_by"].strip()
        or not isinstance(operator.get("approval_reference"), str)
        or not operator["approval_reference"].strip()
    ):
        raise ValueError("explicit exact-candidate operator release authorization is absent")


def _request_json(url: str, token: str, opener) -> dict:
    request = Request(url, headers={
        "Accept": "application/vnd.github+json",
        "Authorization": f"Bearer {token}",
        "X-GitHub-Api-Version": "2022-11-28",
    })
    with opener(request, timeout=30) as response:
        payload = json.load(response)
    if not isinstance(payload, dict):
        raise ValueError("GitHub API response must be an object")
    return payload


def _qualifies_zip(content: bytes, *, sha: str, version: str,
                   expected_ids: set[str]) -> bool:
    if len(content) > 8 * 1024 * 1024:
        return False
    try:
        with zipfile.ZipFile(io.BytesIO(content)) as archive:
            names = archive.namelist()
            if sorted(names) != sorted([_REPORT, _DIGEST, _ARTIFACT_MANIFEST]):
                return False
            if (archive.getinfo(_REPORT).file_size > 2 * 1024 * 1024
                    or archive.getinfo(_DIGEST).file_size > 4096
                    or archive.getinfo(_ARTIFACT_MANIFEST).file_size > 2 * 1024 * 1024):
                return False
            report_bytes = archive.read(_REPORT)
            signature = archive.read(_DIGEST).decode("ascii").strip()
            artifact_manifest = json.loads(archive.read(_ARTIFACT_MANIFEST))
        if not isinstance(artifact_manifest, dict):
            return False
        manifest_candidate = artifact_manifest.get("candidate", {})
        if not isinstance(manifest_candidate, dict):
            return False
        if (
            artifact_manifest.get("schema_version") != "whaxon.release-artifact-manifest.v1"
            or manifest_candidate.get("commit_sha") != sha
            or manifest_candidate.get("version") != version
            or not isinstance(artifact_manifest.get("artifacts"), list)
            or len(artifact_manifest["artifacts"]) < 2
        ):
            return False
        expected_digest = hashlib.sha256(report_bytes).hexdigest()
        if signature != f"{expected_digest}  {_REPORT}":
            return False
        report = json.loads(report_bytes)
        if not isinstance(report, dict):
            return False
        candidate = report.get("candidate", {})
        checks = report.get("checks", [])
        if not isinstance(candidate, dict):
            return False
        if (
            report.get("decision") != "QUALIFIED"
            or candidate.get("commit_sha") != sha
            or candidate.get("version") != version
            or not isinstance(checks, list)
        ):
            return False
        actual = {row.get("id") for row in checks if isinstance(row, dict)}
        if actual != expected_ids or len(checks) != len(expected_ids):
            return False
        if any(not isinstance(row, dict) or row.get("status") != "passed" for row in checks):
            return False
        summary = report.get("summary", {})
        if not isinstance(summary, dict):
            return False
        return (
            summary.get("total") == len(expected_ids)
            and summary.get("passed") == len(expected_ids)
            and summary.get("blocked") == 0
            and summary.get("failed") == 0
        )
    except (OSError, ValueError, UnicodeError, KeyError, TypeError, zipfile.BadZipFile):
        return False


def require_qualified_ci_report(
    repository: str, sha: str, version: str, token: str,
    expected_ids: set[str], *, opener=_safe_urlopen,
) -> None:
    base = f"https://api.github.com/repos/{repository}"
    runs = _request_json(
        f"{base}/actions/runs?head_sha={sha}&per_page=100", token, opener,
    ).get("workflow_runs", [])
    if not isinstance(runs, list):
        raise ValueError("workflow run listing is malformed")
    for run in runs:
        if not isinstance(run, dict) or not (
            run.get("name") == "Production qualification evidence"
            and run.get("event") in {"push", "workflow_dispatch"}
            and run.get("head_branch") == "main"
            and run.get("head_sha") == sha
            and run.get("status") == "completed"
            and run.get("conclusion") == "success"
            and isinstance(run.get("id"), int)
        ):
            continue
        artifacts = _request_json(
            f"{base}/actions/runs/{run['id']}/artifacts?per_page=100",
            token, opener,
        ).get("artifacts", [])
        if not isinstance(artifacts, list):
            continue
        for artifact in artifacts:
            if not isinstance(artifact, dict) or not (
                artifact.get("name") == f"production-qualification-{sha}"
                and artifact.get("expired") is False
                and isinstance(artifact.get("id"), int)
                and isinstance(artifact.get("size_in_bytes"), int)
                and 0 < artifact["size_in_bytes"] <= 8 * 1024 * 1024
            ):
                continue
            url = f"{base}/actions/artifacts/{artifact['id']}/zip"
            request = Request(url, headers={
                "Accept": "application/vnd.github+json",
                "Authorization": f"Bearer {token}",
            })
            with opener(request, timeout=30) as response:
                payload = response.read(8 * 1024 * 1024 + 1)
            if _qualifies_zip(payload, sha=sha, version=version,
                              expected_ids=expected_ids):
                return
    raise ValueError(
        "No exact-main, unexpired, QUALIFIED production evidence artifact "
        "covers every required check. A green inventory-only workflow is insufficient."
    )


def main() -> None:
    sha = os.environ["GITHUB_SHA"]
    repository = os.environ["GITHUB_REPOSITORY"]
    token = os.environ["GH_TOKEN"]
    if not _HEX_SHA.fullmatch(sha):
        raise SystemExit("release candidate must use the exact 40-character commit SHA")
    project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    version = project["project"]["version"]
    require_manual_acceptance(ROOT / "docs/RELEASE_ACCEPTANCE_STATUS.json", sha)
    expected_ids = set(required_checks(load_manifest(
        ROOT / "docs/PRODUCTION_QUALIFICATION_MANIFEST.json",
    )))
    require_qualified_ci_report(repository, sha, version, token, expected_ids)
    print(f"External qualification, manual sign-offs and operator approval bind {sha}")


if __name__ == "__main__":
    main()
