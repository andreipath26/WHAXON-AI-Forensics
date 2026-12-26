"""Integrated AI workflow governance facade for roles, context, questions and synthesis."""
from __future__ import annotations

from pathlib import Path
from typing import Any

from .assessment_synthesis import synthesize_assessment_summary
from .conversation_store import ConversationStore
from .objectives import is_terminal, parse_verb, terminal_phase
from .operator_intervention import OperatorInterventionLog
from .planner_context import PlannerContextStore
from .roles import RoleAdvisory, build_retest_advisory, build_triage_advisory
from .workflow_questions import WorkflowQuestion, WorkflowQuestionQueue


class AIWorkflowGovernor:
    """Persists advisory workflow state while keeping AI non-authoritative."""

    def __init__(self, state_dir: str | Path) -> None:
        root = Path(state_dir)
        root.mkdir(parents=True, exist_ok=True)
        self.planner = PlannerContextStore(root / "planner.sqlite")
        self.conversation = ConversationStore(root / "conversation.sqlite")
        self.questions = WorkflowQuestionQueue()
        self.interventions = OperatorInterventionLog()

    def objective(self, goal: str, current_phase: str = "") -> dict[str, Any]:
        return {
            "goal": goal,
            "verb": parse_verb(goal),
            "terminal_phase": terminal_phase(goal),
            "is_terminal": is_terminal(goal, current_phase),
        }

    def triage_advisory(self, **kwargs: Any) -> RoleAdvisory:
        return build_triage_advisory(**kwargs)

    def retest_advisory(self, **kwargs: Any) -> RoleAdvisory:
        return build_retest_advisory(**kwargs)

    def ask(self, **kwargs: Any) -> WorkflowQuestion:
        return self.questions.ask(**kwargs)

    def answer(self, question_id: str, **kwargs: Any) -> WorkflowQuestion:
        return self.questions.answer_and_resume(question_id, **kwargs)

    def synthesize(self, **kwargs: Any) -> dict[str, Any]:
        return synthesize_assessment_summary(**kwargs)
