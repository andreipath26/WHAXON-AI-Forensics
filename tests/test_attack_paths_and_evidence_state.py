from __future__ import annotations

import pytest

from whaxon.core.attack_paths import correlate_attack_paths
from whaxon.core.evidence_state import Evidence, EvidenceState, EvidenceStateRecord, Provenance
from whaxon.core.findings import Finding


def _finding(kind, *, host="app.test", source="scanner", raw_line=""):
    return {"kind": kind, "source": source, "raw_line": raw_line or kind,
            "data": {"host": host}}


def test_correlates_same_target_exposure_and_impact_with_provenance():
    paths = correlate_attack_paths([
        _finding("open_port", raw_line="443/tcp open https"),
        _finding("sqli", source="sqlmap", raw_line="id is injectable"),
        _finding("sqli", host="other.test"),
    ])

    assert len(paths) == 1
    path = paths[0]
    assert path.state.state is EvidenceState.CANDIDATE
    assert path.target == "app.test"
    assert len(path.evidence) == len(path.provenance) == 2
    assert {item.source for item in path.provenance} == {"scanner", "sqlmap"}
    assert path.to_dict()["evidence_state"]["state"] == "candidate"


def test_does_not_make_a_path_from_unrelated_observations():
    assert correlate_attack_paths([
        _finding("open_port"), _finding("registrar"),
    ]) == []


def test_correlator_accepts_adapter_findings():
    paths = correlate_attack_paths([
        Finding("open_port", "info", "nmap", {"host": "app.test", "port": 443}),
        Finding("sqli", "high", "sqlmap", {"host": "app.test", "parameter": "id"}),
    ])
    assert paths[0].status == "candidate"


def test_evidence_state_transition_is_append_only_and_requires_proof():
    evidence = Evidence("ev-1", "http-response", "SQL error response", finding_ref="f-1")
    provenance = Provenance("sqlmap", "job-1", "controlled-verifier", observed_at=1)
    record = EvidenceStateRecord().transition(
        EvidenceState.CONFIRMED, evidence=[evidence], provenance=[provenance],
        reason="validator reproduced the issue",
    )
    assert record.state is EvidenceState.CONFIRMED
    assert record.evidence == (evidence,)
    assert record.provenance == (provenance,)

    with pytest.raises(ValueError, match="requires evidence"):
        EvidenceStateRecord(state=EvidenceState.FIXED)
    with pytest.raises(ValueError, match="blocked state requires"):
        EvidenceStateRecord(state=EvidenceState.BLOCKED)
