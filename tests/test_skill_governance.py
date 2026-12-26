"""Tests for skill governance, gap identification, and secure knowledge import."""
from __future__ import annotations

import json

import pytest

from whaxon.core.security_knowledge import SkillDefinition
from whaxon.core.skill_governance import (
    SkillGovernanceError,
    SkillGovernanceManager,
    import_knowledge_package,
)


def test_skill_governance_approval_and_gap_detection() -> None:
    mgr = SkillGovernanceManager()
    skill = SkillDefinition(
        skill_id="xss-triage",
        name="XSS Triage",
        category="evidence_interpretation",
        description="Inspect reflected XSS context",
        guidance_steps=("Check encoding",),
    )
    rec = mgr.submit_skill(skill, version="1.0.0", sha256="a" * 64)
    assert rec.status == "proposed"
    assert mgr.identify_gaps(("evidence_interpretation", "remediation_validation")) == [
        "evidence_interpretation",
        "remediation_validation",
    ]

    approved = mgr.approve_skill("xss-triage", reviewer="sec-lead")
    assert approved.status == "approved"
    assert mgr.identify_gaps(("evidence_interpretation", "remediation_validation")) == [
        "remediation_validation"
    ]


def test_import_knowledge_package_validates_schema() -> None:
    raw = json.dumps({
        "entries": [
            {
                "framework": "CWE",
                "entry_id": "CWE-94",
                "title": "Code Injection",
                "summary": "Improper control of generation of code",
            }
        ]
    })
    entries = import_knowledge_package(raw)
    assert len(entries) == 1
    assert entries[0].entry_id == "CWE-94"

    with pytest.raises(SkillGovernanceError, match="invalid knowledge entry"):
        import_knowledge_package(json.dumps({"entries": [{"framework": "BAD"}]}))
