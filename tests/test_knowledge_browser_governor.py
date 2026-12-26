from __future__ import annotations

from whaxon.core.knowledge_browser_governor import KnowledgeBrowserGovernor
from whaxon.core.security_knowledge import SkillDefinition


def test_knowledge_browser_governor_searches_and_tracks_skills(tmp_path) -> None:
    gov = KnowledgeBrowserGovernor(tmp_path)
    assert gov.search_knowledge("cross site scripting")
    gov.register_skill(SkillDefinition(
        skill_id="triage",
        name="Triage",
        category="findings",
        version="1",
        description="Finding triage",
        guidance_steps=("review evidence",),
    ))
    assert gov.use_skill("triage") == 1
