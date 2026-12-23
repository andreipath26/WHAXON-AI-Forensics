"""The Action contract: the only thing the AI layer may emit.

An Action is a *proposal*, not a command. It is validated by the
executor (owned by whaxon.core) before anything runs. This module has
no imports from core or adapters — it is a pure data contract.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal

ActionKind = Literal["run_tool", "ask_human", "stop"]


@dataclass(frozen=True)
class Action:
    """A single step proposed by the planner.

    The planner may only emit one of these three kinds. It cannot emit
    shell strings, raw argv, or tool ids outside the catalog. The
    executor is the sole authority on whether an Action runs.
    """

    kind: ActionKind
    tool_id: str | None = None
    target: str | None = None
    extra_args: str = ""
    rationale: str = ""
    confidence: float = 0.0
    ai_source: str = ""
    proposed_phase: str | None = None
    session_id: str | None = None
    capability_id: str | None = None
    inputs: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "kind": self.kind,
            "tool_id": self.tool_id,
            "target": self.target,
            "extra_args": self.extra_args,
            "rationale": self.rationale,
            "confidence": self.confidence,
            "ai_source": self.ai_source,
            "proposed_phase": self.proposed_phase,
            "session_id": self.session_id,
            "capability_id": self.capability_id,
            "inputs": self.inputs,
        }

    @classmethod
    def run_tool(cls, tool_id: str, target: str, extra_args: str = "",
                 rationale: str = "", confidence: float = 0.0,
                 ai_source: str = "") -> Action:
        return cls(kind="run_tool", tool_id=tool_id, target=target,
                   extra_args=extra_args, rationale=rationale,
                   confidence=confidence, ai_source=ai_source)

    @classmethod
    def propose_tool(cls, tool_id: str, target: str, extra_args: str = "",
                     rationale: str = "", confidence: float = 0.0,
                     ai_source: str = "") -> Action:
        """Create a V2 tool proposal.

        ``run_tool`` remains as a wire-format compatibility constructor for
        older planner payloads. New planners should use this name to make the
        non-executable, approval-boundary semantics explicit.
        """
        return cls.run_tool(
            tool_id, target, extra_args=extra_args, rationale=rationale,
            confidence=confidence, ai_source=ai_source,
        )

    @classmethod
    def propose_capability(cls, capability_id: str, target: str,
                           inputs: dict[str, Any] | None = None,
                           rationale: str = "", confidence: float = 0.0,
                           ai_source: str = "") -> "Action":
        return cls(kind="run_tool", tool_id=None, capability_id=capability_id,
                   target=target, inputs=dict(inputs or {}), rationale=rationale,
                   confidence=confidence, ai_source=ai_source)

    @classmethod
    def run_in_session(cls, tool_id: str, session_id: str,
                       extra_args: str = "", rationale: str = "",
                       confidence: float = 0.0,
                       ai_source: str = "") -> Action:
        """Propose running a session-scoped tool inside a live session.

        target is None: the session implies the target. The executor
        validates that tool_id resolves to a catalog entry with
        transport == "msf_session".
        """
        return cls(kind="run_tool", tool_id=tool_id, target=None,
                   extra_args=extra_args, rationale=rationale,
                   confidence=confidence, ai_source=ai_source,
                   session_id=session_id)

    @classmethod
    def propose_session_tool(cls, tool_id: str, session_id: str,
                             extra_args: str = "", rationale: str = "",
                             confidence: float = 0.0,
                             ai_source: str = "") -> Action:
        """Create a V2 session proposal without implying direct execution."""
        return cls.run_in_session(
            tool_id, session_id, extra_args=extra_args, rationale=rationale,
            confidence=confidence, ai_source=ai_source,
        )

    @classmethod
    def propose_session_capability(cls, capability_id: str, session_id: str,
                                   inputs: dict[str, Any] | None = None,
                                   rationale: str = "", confidence: float = 0.0,
                                   ai_source: str = "") -> "Action":
        return cls(kind="run_tool", capability_id=capability_id,
                   session_id=session_id, inputs=dict(inputs or {}),
                   rationale=rationale, confidence=confidence, ai_source=ai_source)

    @classmethod
    def ask_human(cls, rationale: str, confidence: float = 1.0,
                  ai_source: str = "",
                  proposed_phase: str | None = None) -> Action:
        return cls(kind="ask_human", rationale=rationale,
                   confidence=confidence, ai_source=ai_source,
                   proposed_phase=proposed_phase)

    @classmethod
    def stop(cls, rationale: str, confidence: float = 1.0,
             ai_source: str = "") -> Action:
        return cls(kind="stop", rationale=rationale,
                   confidence=confidence, ai_source=ai_source)


@dataclass(frozen=True)
class ActionResult:
    """The outcome of an executed Action, fed back to the planner.

    Kept small and structured. The planner never sees raw tool output
    here — findings and a short summary only. Raw output lives in the
    job store, retrievable by job_id if the planner needs it.
    """

    action: Action
    ok: bool
    job_id: str | None = None
    summary: str = ""
    findings: list[dict[str, Any]] = field(default_factory=list)
    error: str = ""
    pending_approval: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "action": self.action.to_dict(),
            "ok": self.ok,
            "job_id": self.job_id,
            "summary": self.summary,
            "findings": self.findings,
            "error": self.error,
            "pending_approval": self.pending_approval,
        }
