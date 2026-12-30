"""Release publication cannot rely on inventory-only green CI."""
from __future__ import annotations

import hashlib
import io
import json
import zipfile
from pathlib import Path

import pytest

from scripts import verify_release_qualification as qualification


SHA = "a" * 40
VERSION = "1.0.0"
REQUIRED = {"coverage_matrix", "install_wheel"}


def _gate_manifest(*, accepted=True, authorized=True):
    gates = [
        {
            "id": gate_id,
            "classification": "ACCEPTED" if accepted else "OPEN",
            "external_evidence": {
                "candidate_sha": SHA,
                "reviewed_by": "independent-reviewer",
                "proof": "retained/external-evidence.json",
            },
        }
        for gate_id in [*(f"E{i}" for i in range(1, 10)),
                        *(f"D{i}" for i in range(1, 7))]
    ]
    return {
        "engine_gates": gates[:9],
        "ui_gates": gates[9:],
        "release_authorization": {
            "candidate_sha": SHA,
            "approved_by": "release-owner",
            "approval_reference": "release-approval-record",
        } if authorized else None,
    }


def _bundle(*, decision="QUALIFIED", statuses=None, candidate=SHA):
    checks = [
        {"id": check_id, "status": (statuses or {}).get(check_id, "passed")}
        for check_id in sorted(REQUIRED)
    ]
    passed = sum(row["status"] == "passed" for row in checks)
    blocked = sum(row["status"] == "blocked" for row in checks)
    failed = sum(row["status"] == "failed" for row in checks)
    report = {
        "decision": decision,
        "candidate": {"commit_sha": candidate, "version": VERSION},
        "checks": checks,
        "summary": {
            "total": len(checks), "passed": passed,
            "blocked": blocked, "failed": failed,
        },
    }
    raw = json.dumps(report).encode()
    digest = hashlib.sha256(raw).hexdigest()
    memory = io.BytesIO()
    with zipfile.ZipFile(memory, "w") as archive:
        archive.writestr(
            "production-qualification-report.json", raw,
        )
        archive.writestr(
            "production-qualification-report.json.sha256",
            f"{digest}  production-qualification-report.json",
        )
        archive.writestr("release-artifact-manifest.json", json.dumps({
            "schema_version": "whaxon.release-artifact-manifest.v1",
            "candidate": {
                "commit_sha": candidate, "package": "whaxon",
                "version": VERSION,
            },
            "artifacts": [
                {"filename": "whaxon-1.0.0-py3-none-any.whl"},
                {"filename": "whaxon-1.0.0.tar.gz"},
            ],
        }))
    return memory.getvalue()


class _Response:
    def __init__(self, value):
        self.payload = io.BytesIO(
            json.dumps(value).encode() if isinstance(value, dict) else value
        )

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        self.payload.close()

    def read(self, *args):
        return self.payload.read(*args)


def _opener_for(archive, *, main_event="push", conclusion="success", branch="main"):
    def opener(request, timeout=30):
        assert timeout == 30
        url = request.full_url
        if "/actions/runs?head_sha=" in url:
            return _Response({"workflow_runs": [{
                "id": 42, "name": "Production qualification evidence",
                "event": main_event, "head_branch": branch,
                "head_sha": SHA, "status": "completed",
                "conclusion": conclusion,
            }]})
        if "/actions/runs/42/artifacts" in url:
            return _Response({"artifacts": [{
                "id": 99, "name": f"production-qualification-{SHA}",
                "expired": False, "size_in_bytes": len(archive),
            }]})
        if "/actions/artifacts/99/zip" in url:
            return _Response(archive)
        raise AssertionError(f"unexpected request: {url}")
    return opener


def test_release_acceptance_requires_all_gates_and_exact_owner_signoff(tmp_path):
    path = tmp_path / "status.json"
    path.write_text(json.dumps(_gate_manifest()))
    qualification.require_manual_acceptance(path, SHA)
    for payload in [
        _gate_manifest(accepted=False),
        _gate_manifest(authorized=False),
    ]:
        path.write_text(json.dumps(payload))
        with pytest.raises(ValueError):
            qualification.require_manual_acceptance(path, SHA)


def test_current_active_release_status_is_not_authorized():
    with pytest.raises(ValueError, match="external sign-off"):
        qualification.require_manual_acceptance(
            Path(__file__).resolve().parents[1]
            / "docs" / "RELEASE_ACCEPTANCE_STATUS.json",
            SHA,
        )


@pytest.mark.parametrize(("decision", "statuses", "candidate"), [
    ("HOLD", None, SHA),
    ("QUALIFIED", {"coverage_matrix": "blocked"}, SHA),
    ("QUALIFIED", None, "b" * 40),
])
def test_report_rejects_inventory_hold_missing_checks_or_wrong_candidate(
    decision, statuses, candidate,
):
    archive = _bundle(decision=decision, statuses=statuses, candidate=candidate)
    assert not qualification._qualifies_zip(
        archive, sha=SHA, version=VERSION, expected_ids=REQUIRED,
    )


def test_qualification_requires_green_exact_main_push_and_report():
    archive = _bundle()
    qualification.require_qualified_ci_report(
        "owner/repo", SHA, VERSION, "token", REQUIRED,
        opener=_opener_for(archive),
    )
    qualification.require_qualified_ci_report(
        "owner/repo", SHA, VERSION, "token", REQUIRED,
        opener=_opener_for(archive, main_event="workflow_dispatch"),
    )
    for kwargs in (
        {"main_event": "pull_request"},
        {"conclusion": "failure"},
        {"branch": "feature"},
    ):
        with pytest.raises(ValueError, match="No exact-main"):
            qualification.require_qualified_ci_report(
                "owner/repo", SHA, VERSION, "token", REQUIRED,
                opener=_opener_for(archive, **kwargs),
            )


def test_green_inventory_only_workflow_does_not_authorize_publication():
    archive = _bundle(decision="HOLD", statuses={"install_wheel": "blocked"})
    with pytest.raises(ValueError, match="QUALIFIED"):
        qualification.require_qualified_ci_report(
            "owner/repo", SHA, VERSION, "token", REQUIRED,
            opener=_opener_for(archive),
        )


def test_tampered_qualification_digest_fails_closed():
    archive = _bundle()
    with zipfile.ZipFile(io.BytesIO(archive)) as source:
        report = source.read("production-qualification-report.json")
        manifest = source.read("release-artifact-manifest.json")
    replacement = io.BytesIO()
    with zipfile.ZipFile(replacement, "w") as target:
        target.writestr("production-qualification-report.json", report)
        target.writestr(
            "production-qualification-report.json.sha256",
            "0" * 64 + "  production-qualification-report.json",
        )
        target.writestr("release-artifact-manifest.json", manifest)
    assert not qualification._qualifies_zip(
        replacement.getvalue(), sha=SHA,
        version=VERSION, expected_ids=REQUIRED,
    )


def test_release_workflow_gates_publication_in_front_of_pypi():
    workflow = (
        Path(__file__).resolve().parents[1]
        / ".github" / "workflows" / "release.yml"
    ).read_text(encoding="utf-8")
    gate = "python -m scripts.verify_release_qualification"
    assert workflow.index(gate) < workflow.index("name: Publish to PyPI")
    assert workflow.index(gate) < workflow.index(
        "name: Publish GitHub release with exact artifacts"
    )


def test_committed_manual_approval_metadata_does_not_require_its_own_sha(tmp_path):
    payload = _gate_manifest()
    for gate in payload["engine_gates"] + payload["ui_gates"]:
        gate["external_evidence"].pop("candidate_sha")
    payload["release_authorization"].pop("candidate_sha")
    path = tmp_path / "source-status.json"
    path.write_text(json.dumps(payload), encoding="utf-8")
    # The retained qualification artifact, not a self-referential tracked
    # manifest, binds release approval to its exact candidate commit.
    qualification.require_manual_acceptance(path, SHA)


def test_production_qualification_workflow_has_strict_manual_evidence_lane():
    workflow = (
        Path(__file__).resolve().parents[1]
        / ".github" / "workflows" / "production-qualification.yml"
    ).read_text(encoding="utf-8")
    assert "evidence_run_id:" in workflow
    assert "gh run download" in workflow
    assert "whaxon-external-evidence-" in workflow
    assert 'args+=(--allow-missing)' in workflow
    assert '"${args[@]}"' in workflow


def test_production_manifest_requires_all_manual_engine_ui_and_operator_proofs():
    from scripts.validate_production_qualification import load_manifest, required_checks

    manifest = load_manifest(
        Path(__file__).resolve().parents[1]
        / "docs" / "PRODUCTION_QUALIFICATION_MANIFEST.json"
    )
    required = set(required_checks(manifest))
    manual = {
        *(f"engine_E{i}" for i in range(1, 10)),
        *(f"ui_D{i}" for i in range(1, 7)),
        "operator_release_authorization",
    }
    assert manual <= required
    assert len(manual) == 16


def test_manual_evidence_cannot_be_passed_without_reviewer_and_proof():
    from scripts.validate_production_qualification import evidence_rows

    records = [{
        "_source": "external-evidence.json",
        "checks": [
            {"id": "engine_E1", "status": "passed"},
            {"id": "ui_D5", "status": "passed"},
            {"id": "operator_release_authorization", "status": "passed"},
        ],
    }]
    rows, errors = evidence_rows(records)
    assert rows == {}
    assert len(errors) == 3

    records[0]["checks"] = [
        {"id": "engine_E1", "status": "passed",
         "reviewed_by": "independent-reviewer", "proof": "proof/e1.json",
         "reviewed_at": "2026-12-30T12:00:00Z"},
        {"id": "ui_D5", "status": "passed",
         "reviewed_by": "accessibility-reviewer", "proof": "proof/d5.json",
         "reviewed_at": "2026-12-30T12:00:00Z"},
        {"id": "operator_release_authorization", "status": "passed",
         "approved_by": "repository-owner",
         "approval_reference": "release-approval-123",
         "approved_at": "2026-12-30T12:00:00Z"},
    ]
    rows, errors = evidence_rows(records)
    assert not errors
    assert set(rows) == {
        "engine_E1", "ui_D5", "operator_release_authorization",
    }


def test_evidence_identity_rejects_non_string_candidate_sha():
    from scripts.validate_production_qualification import identity_errors

    records = [{
        "_source": "malformed.json",
        "candidate": {"commit_sha": 42, "version": VERSION},
    }]
    errors = identity_errors(records, SHA, VERSION)
    assert len(errors) == 1
    assert "candidate commit does not match" in errors[0]


def test_artifact_redirect_does_not_leak_github_bearer_token():
    from urllib.request import Request

    original = Request(
        "https://api.github.com/repos/owner/repo/actions/artifacts/99/zip",
        headers={"Authorization": "Bearer private-token"},
    )
    handler = qualification._StripAuthRedirect()
    redirected = handler.redirect_request(
        original, None, 302, "Found", {},
        "https://pipelines.actions.githubusercontent.com/download/artifact",
    )
    assert redirected is not None
    assert redirected.full_url.startswith("https://pipelines.actions.")
    assert redirected.get_header("Authorization") is None


def test_artifact_redirect_rejects_plaintext_http():
    from urllib.request import Request

    original = Request(
        "https://api.github.com/repos/owner/repo/actions/artifacts/99/zip",
        headers={"Authorization": "Bearer private-token"},
    )
    with pytest.raises(ValueError, match="HTTPS"):
        qualification._StripAuthRedirect().redirect_request(
            original, None, 302, "Found", {},
            "http://example.test/untrusted",
        )
