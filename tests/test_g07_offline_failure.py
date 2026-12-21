"""G07 offline and partial-install failure qualification."""
from __future__ import annotations

import json
import sys


def test_python_package_network_failure_is_fail_closed_and_audited(monkeypatch, tmp_path):
    import whaxon.core.installer as installer

    monkeypatch.setattr(sys, "prefix", "/tmp/whaxon-g07-venv")
    monkeypatch.setattr(sys, "base_prefix", "/usr")
    monkeypatch.setattr(installer, "_audit_path", lambda: tmp_path / "dependency-install.jsonl")
    monkeypatch.setattr(
        installer,
        "build_remediation_plan",
        lambda **_kwargs: {
            "plan_id": "g07-network-plan",
            "unknown_dependency_ids": [],
            "actions": [{
                "dependency_id": "textual",
                "options": [{"kind": "python-package", "automated_execution_supported": True}],
            }],
        },
    )
    monkeypatch.setattr(
        installer,
        "load_dependency_manifest",
        lambda: {
            "schema_version": 1,
            "policy": {"automatic_installation_enabled": True, "automatic_installation_kinds": ["python-package"]},
            "dependencies": [{"id": "textual", "kind": "python-package", "minimum_version": "0.80", "import_name": "textual"}],
        },
    )
    monkeypatch.setattr(installer, "build_python_package_argv", lambda _entry: ["python", "-m", "pip", "install", "textual"])
    monkeypatch.setattr(installer.subprocess, "Popen", lambda *_args, **_kwargs: (_ for _ in ()).throw(OSError("Temporary failure in name resolution")))

    result = installer.apply_approved_dependency_plan("textual", "g07-network-plan")

    assert result["status"] == "INSTALL_FAILED"
    assert result["exit_code"] is None
    assert "Temporary failure" in result["output"]
    assert "No successful installation is confirmed" in result["recovery"]
    records = [json.loads(line) for line in (tmp_path / "dependency-install.jsonl").read_text().splitlines()]
    assert records[-1]["event_type"] == "ACTION_FINISHED"
    assert records[-1]["status"] == "INSTALL_FAILED"


def test_batch_stops_after_first_failed_package_and_preserves_remaining(monkeypatch, tmp_path):
    import whaxon.core.installer as installer
    import whaxon.core.remediation as remediation

    monkeypatch.setattr(installer, "_audit_path", lambda: tmp_path / "dependency-install.jsonl")
    actions = [
        {"dependency_id": "alpha", "options": [{"kind": "python-package", "automated_execution_supported": True}]},
        {"dependency_id": "beta", "options": [{"kind": "python-package", "automated_execution_supported": True}]},
    ]
    monkeypatch.setattr(remediation, "build_remediation_plan", lambda **kwargs: {
        "plan_id": "g07-batch-plan" if len(kwargs.get("dependency_ids", [])) == 2 else f"child-{kwargs['dependency_ids'][0]}",
        "unknown_dependency_ids": [],
        "actions": actions if len(kwargs.get("dependency_ids", [])) == 2 else [next(a for a in actions if a["dependency_id"] == kwargs["dependency_ids"][0])],
    })

    def apply_one(dependency_id, _plan_id, **_kwargs):
        return {"dependency_id": dependency_id, "status": "VERIFIED" if dependency_id == "alpha" else "INSTALL_FAILED"}

    monkeypatch.setattr(installer, "apply_approved_dependency_plan", apply_one)
    result = installer.apply_approved_dependency_batch(["alpha", "beta"], "g07-batch-plan")

    assert result["status"] == "PARTIAL_FAILURE"
    assert [item["dependency_id"] for item in result["completed"]] == ["alpha", "beta"]
    assert result["remaining"] == []
    assert "first failed" in result["message"]
    records = [json.loads(line) for line in (tmp_path / "dependency-install.jsonl").read_text().splitlines()]
    assert records[0]["event_type"] == "PROFILE_BATCH_APPROVAL_ACCEPTED"
    assert records[-1]["event_type"] == "PROFILE_BATCH_FINISHED"
    assert records[-1]["status"] == "PARTIAL_FAILURE"
