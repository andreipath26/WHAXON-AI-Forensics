from __future__ import annotations

import hashlib
import json

from whaxon.interfaces.cli import sarif_cmd


class FakeStore:
    def __init__(self):
        self.started = None
        self.findings = []
        self.lines = []
        self.finished = None

    def create(self, job_id):
        self.job_id = job_id

    def set_started(self, job_id, tool_id, target):
        self.started = (job_id, tool_id, target)

    def append_line(self, job_id, stream, line):
        self.lines.append((stream, line))

    def append_finding(self, job_id, finding, sequence):
        self.findings.append((finding, sequence))

    def set_finished(self, job_id, exit_code, duration_s):
        self.finished = (job_id, exit_code, duration_s)


class FakeCore:
    instance = None

    def __init__(self, *, data_dir):
        self.data_dir = data_dir
        self.store = FakeStore()
        type(self).instance = self


def _sarif() -> bytes:
    return json.dumps({
        "version": "2.1.0",
        "runs": [{
            "tool": {"driver": {"name": "Fixture", "rules": [{"id": "RULE-1"}]}},
            "results": [{
                "ruleId": "RULE-1",
                "level": "error",
                "message": {"text": "token=do-not-print"},
                "locations": [{"physicalLocation": {
                    "artifactLocation": {"uri": "src/app.py"},
                    "region": {"startLine": 7},
                }}],
            }],
        }],
    }).encode()


def test_import_persists_unverified_result_and_artifact_digest(tmp_path, monkeypatch, capsys):
    FakeCore.instance = None
    source = tmp_path / "input.sarif"
    source.write_bytes(_sarif())
    monkeypatch.setattr(sarif_cmd, "Core", FakeCore)

    assert sarif_cmd.main([str(source), "--data", str(tmp_path / "data")]) == 0

    core = FakeCore.instance
    assert core.store.started[1] == "sarif"
    assert core.store.started[2].startswith("imported:sarif:sha256:")
    finding, sequence = core.store.findings[0]
    assert sequence == 0
    assert finding["data"]["imported_artifact_sha256"] == hashlib.sha256(_sarif()).hexdigest()
    assert finding["data"]["imported_unverified"] is True
    assert "do-not-print" not in capsys.readouterr().out


def test_import_accepts_explicit_asset_label_but_records_no_authorization(tmp_path, monkeypatch):
    FakeCore.instance = None
    source = tmp_path / "input.sarif"
    source.write_bytes(_sarif())
    monkeypatch.setattr(sarif_cmd, "Core", FakeCore)

    assert sarif_cmd.main([str(source), "--target", "checkout-service"]) == 0
    assert FakeCore.instance.store.started[2] == "checkout-service"
    finding, _sequence = FakeCore.instance.store.findings[0]
    assert finding["data"]["imported_unverified"] is True


def test_import_rejects_bad_target_label_before_core_initialization(tmp_path, monkeypatch):
    FakeCore.instance = None
    source = tmp_path / "input.sarif"
    source.write_bytes(_sarif())
    monkeypatch.setattr(sarif_cmd, "Core", FakeCore)

    assert sarif_cmd.main([str(source), "--target", "bad\nlabel"]) == 2
    assert FakeCore.instance is None


def test_import_rejects_oversized_input(tmp_path, monkeypatch):
    FakeCore.instance = None
    source = tmp_path / "oversized.sarif"
    source.write_bytes(b" " * (sarif_cmd.MAX_SARIF_BYTES + 1))
    monkeypatch.setattr(sarif_cmd, "Core", FakeCore)

    assert sarif_cmd.main([str(source)]) == 1
    assert FakeCore.instance is None
