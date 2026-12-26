"""Integrated knowledge, skill-governance and browser-evidence facade."""
from __future__ import annotations

from pathlib import Path
from typing import Any

from .browser_evidence import package_browser_evidence
from .browser_workspace import BrowserWorkspaceManager
from .security_knowledge import SecurityKnowledgeBase, SkillDefinition, SkillRegistry
from .skill_governance import SkillGovernanceManager, import_knowledge_package


class KnowledgeBrowserGovernor:
    """Composes governed knowledge lookup, skills, browser sessions and evidence."""

    def __init__(self, browser_root: str | Path) -> None:
        self.knowledge = SecurityKnowledgeBase()
        self.skills = SkillRegistry()
        self.skill_governance = SkillGovernanceManager()
        self.browser = BrowserWorkspaceManager(browser_root)

    def search_knowledge(self, query: str, *, framework: str | None = None):
        return self.knowledge.search(query, framework=framework)

    def register_skill(self, skill: SkillDefinition) -> None:
        self.skills.register(skill)

    def use_skill(self, skill_id: str) -> int:
        if self.skills.get(skill_id) is None:
            raise KeyError(f"unknown skill: {skill_id}")
        return self.skills.record_usage(skill_id)

    def import_package(self, raw_json: str) -> int:
        entries = import_knowledge_package(raw_json)
        for entry in entries:
            # Package import is explicit and bounded; duplicate identifiers replace
            # only within this in-memory governed instance.
            self.knowledge = SecurityKnowledgeBase(
                entries=tuple([*self.knowledge.search(""), entry])
            )
        return len(entries)

    def package_browser_evidence(
        self,
        *,
        session_id: str,
        url: str,
        dom_html: str,
        console_errors: tuple[str, ...] = (),
        screenshot_bytes: bytes = b"",
    ) -> Any:
        return package_browser_evidence(
            session_id=session_id,
            url=url,
            dom_html=dom_html,
            console_errors=console_errors,
            screenshot_bytes=screenshot_bytes,
        )
