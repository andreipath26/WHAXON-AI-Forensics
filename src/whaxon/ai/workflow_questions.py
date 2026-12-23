"""Operator workflow questions (A019) and suspended task resumption (A020)."""
from __future__ import annotations

import time
from dataclasses import dataclass, field


class WorkflowQuestionError(ValueError):
    """Raised when a workflow question or answer violates binding or expiry rules."""


@dataclass
class WorkflowQuestion:
    question_id: str
    mission_id: str
    task_id: str
    prompt: str
    expires_at: float
    status: str = "pending"  # "pending" | "answered" | "resumed" | "expired"
    answer: str = ""
    answered_by: str = ""


@dataclass
class WorkflowQuestionQueue:
    """Manages operator questions and suspended task resumption."""

    _questions: dict[str, WorkflowQuestion] = field(default_factory=dict)

    def ask(
        self,
        *,
        question_id: str,
        mission_id: str,
        task_id: str,
        prompt: str,
        ttl_seconds: float = 3600.0,
    ) -> WorkflowQuestion:
        q = WorkflowQuestion(
            question_id=question_id,
            mission_id=mission_id,
            task_id=task_id,
            prompt=prompt.strip(),
            expires_at=time.time() + ttl_seconds,
        )
        self._questions[question_id] = q
        return q

    def answer_and_resume(
        self,
        question_id: str,
        *,
        mission_id: str,
        operator_id: str,
        answer: str,
        now: float | None = None,
    ) -> WorkflowQuestion:
        q = self._questions.get(question_id)
        if q is None:
            raise WorkflowQuestionError(f"unknown question_id: {question_id}")
        if q.mission_id != mission_id:
            raise WorkflowQuestionError("cross-mission answer rejected")
        if q.status != "pending":
            raise WorkflowQuestionError(f"question is not pending: {q.status}")
        ref_now = float(now if now is not None else time.time())
        if ref_now >= q.expires_at:
            q.status = "expired"
            raise WorkflowQuestionError("question has expired")
        if not operator_id.strip() or not answer.strip():
            raise WorkflowQuestionError("operator_id and answer are required")
        q.answer = answer.strip()
        q.answered_by = operator_id.strip()
        q.status = "resumed"
        return q
