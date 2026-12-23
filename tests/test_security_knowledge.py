"""Tests for security knowledge base and skill registry (A144-A151)."""
from __future__ import annotations

from whaxon.core.security_knowledge import (
    SecurityKnowledgeBase,
    SkillDefinition,
    SkillRegistry,
)


def test_knowledge_base_lookup_search_and_crosswalk() -> None:
    kb = SecurityKnowledgeBase()
    cwe89 = kb.get("cwe-89")
    assert cwe89 is not None
    assert cwe89.framework == "CWE"
    assert "WSTG-INPV-05" in cwe89.related_ids

    attack = kb.by_framework("MITRE_ATTACK")
    assert any(e.entry_id == "T1190" for e in attack)

    hits = kb.search("traversal")
    assert any(e.entry_id == "CWE-22" for e in hits)

    crosswalk = kb.crosswalk_for_kind("sqli")
    assert [e.entry_id for e in crosswalk] == ["CWE-89", "WSTG-INPV-05", "T1190"]


def test_skill_registry_and_usage_analytics() -> None:
    reg = SkillRegistry()
    reg.register(
        SkillDefinition(
            skill_id="sqli-retest-validation",
            name="SQLi Retest Validation",
            category="remediation_validation",
            description="Verify parameterized query fix against original request context.",
            guidance_steps=("Replay original baseline", "Verify conservative outcome"),
            knowledge_refs=("CWE-89", "WSTG-INPV-05"),
        )
    )
    assert reg.get("SQLI-RETEST-VALIDATION") is not None
    assert len(reg.by_category("remediation_validation")) == 1
    assert reg.record_usage("sqli-retest-validation") == 1
    assert reg.record_usage("sqli-retest-validation") == 2
    assert reg.usage_stats() == {"sqli-retest-validation": 2}
