"""Typed contracts for the legacy job-evidence HTTP responses."""

import pytest
from pydantic import ValidationError

from whaxon.interfaces.web.api_contracts import (
    EvidenceDeleteResponse,
    EvidenceRecord,
    EvidenceUploadResponse,
    validate_evidence_records,
)


def _record(**overrides):
    value = {
        "seq": 0,
        "kind": "file",
        "name": "capture.txt",
        "path": "data/evidence/job/capture.txt",
        "note": "captured during the run",
        "added_at": 1_700_000_000.0,
    }
    value.update(overrides)
    return value


def test_evidence_record_accepts_persisted_file_and_note_shapes():
    file_record = EvidenceRecord.model_validate(_record())
    note_record = EvidenceRecord.model_validate(
        _record(kind="note", name="operator note", path=None, note="reviewed")
    )

    assert file_record.path == "data/evidence/job/capture.txt"
    assert note_record.path is None
    assert note_record.kind == "note"


@pytest.mark.parametrize(
    "field,value",
    [
        ("seq", True),
        ("seq", -1),
        ("name", ""),
        ("name", "x" * 201),
        ("note", "x" * 10_001),
        ("path", "/tmp/outside.txt"),
        ("path", "data/evidence/../outside.txt"),
        ("path", "data\\evidence\\outside.txt"),
        ("path", "data/evidence/\x00outside.txt"),
    ],
)
def test_evidence_record_rejects_malformed_or_unsafe_values(field, value):
    with pytest.raises(ValidationError):
        EvidenceRecord.model_validate(_record(**{field: value}))


def test_validate_evidence_records_rejects_non_array_and_duplicate_sequences():
    with pytest.raises(ValueError, match="JSON array"):
        validate_evidence_records({"records": []})

    with pytest.raises(ValueError, match="duplicate evidence sequence"):
        validate_evidence_records([_record(), _record(name="second")])


def test_validate_evidence_records_reports_the_bad_index():
    with pytest.raises(ValueError, match="index 1"):
        validate_evidence_records([_record(), _record(path="../../escape")])


def test_upload_and_delete_responses_are_strict_and_typed():
    assert EvidenceUploadResponse.model_validate({"seq": 4}).name is None
    assert EvidenceUploadResponse.model_validate({"seq": 4, "name": "a.txt"}).seq == 4
    assert EvidenceDeleteResponse.model_validate({"ok": True}).ok is True

    with pytest.raises(ValidationError):
        EvidenceUploadResponse.model_validate({"seq": 4, "unexpected": "field"})
    with pytest.raises(ValidationError):
        EvidenceDeleteResponse.model_validate({"ok": 1})
