"""Tests for specialized AI role contracts (A013, A014, A017, A018)."""
from __future__ import annotations

import pytest

from whaxon.ai.roles import (
    AIRoleError,
    build_retest_advisory,
    build_triage_advisory,
)


def test_role_advisories_require_evidence_and_never_grant_authority() -> None:
    triage = build_triage_advisory(
        finding_id="f-1",
        evidence_refs=("ev-1",),
        rationale="SQL error marker observed",
        confidence=0.8,
    )
    assert triage.grants_authority is False
    assert triage.sets_verification_status is False

    retest = build_retest_advisory(
        finding_id="f-1",
        evidence_refs=("ev-1",),
        rationale="Verify fix",
        confidence=0.7,
    )
    assert retest.recommended_action == "propose_eligible_retest"

    with pytest.raises(AIRoleError, match="evidence_ref"):
        build_triage_advisory(
            finding_id="f-2",
            evidence_refs=(),
            rationale="Guess",
            confidence=0.5,
        )
