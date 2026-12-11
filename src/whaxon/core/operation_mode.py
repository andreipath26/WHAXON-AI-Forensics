"""Deterministic operation-mode policy for Engine V2 and AI advisory boundaries.

WHAXON supports three explicit human-in-the-loop modes of operation:

1. ``manual`` — Human-operated. The operator drives all reconnaissance,
   verification, and workflow plans directly. AI workflow proposals and
   supervised AI sessions fail closed.
2. ``assisted`` — AI-assisted copilot (default). The operator drives the
   workflow and may request bounded single-step Engine V2 AI proposals on
   demand. Every proposed plan requires explicit human review, approval,
   and run submission before execution.
3. ``supervised`` — Iterative supervised AI (human-in-the-loop). The operator
   supplies an objective, authorized target, and mission; AI iteratively drafts
   bounded Engine V2 workflow plans from the objective and prior sealed
   Engine V2 evidence, pausing for explicit human review, approval, and
   execution before every phase/step.

Invariant across all three modes: AI never grants approvals, never submits or
dispatches tool execution, never modifies scope or mission budgets, and never
bypasses Engine V2 provider or capability boundaries.
"""
from __future__ import annotations

from typing import Any

OPERATION_MODES: tuple[str, str, str] = ("manual", "assisted", "supervised")
DEFAULT_OPERATION_MODE: str = "assisted"

SUPERVISED_ALLOWED_PHASES: tuple[str, str, str] = (
    "recon",
    "enumeration",
    "vulnerability",
)

OPERATION_MODE_DESCRIPTIONS: dict[str, dict[str, Any]] = {
    "manual": {
        "mode": "manual",
        "label": "Manual (Human-Operated)",
        "summary": (
            "Human operator drives all workflows directly. AI workflow "
            "proposals and supervised AI sessions are disabled (fail-closed)."
        ),
        "ai_proposals_allowed": False,
        "supervised_loop_allowed": False,
        "human_approval_required": True,
        "ai_can_approve_or_execute": False,
    },
    "assisted": {
        "mode": "assisted",
        "label": "AI-Assisted (Human-in-the-Loop Copilot)",
        "summary": (
            "Human operator drives the assessment and may request bounded "
            "single-step Engine V2 AI plan proposals on demand. Every plan "
            "requires explicit human review, approval, and submission."
        ),
        "ai_proposals_allowed": True,
        "supervised_loop_allowed": False,
        "human_approval_required": True,
        "ai_can_approve_or_execute": False,
    },
    "supervised": {
        "mode": "supervised",
        "label": "Supervised AI (Iterative Human-in-the-Loop)",
        "summary": (
            "Operator supplies an objective and authorized target; AI "
            "iteratively drafts bounded Engine V2 workflow steps from prior "
            "sealed evidence, pausing for explicit human review, approval, "
            "and execution before every phase or task."
        ),
        "ai_proposals_allowed": True,
        "supervised_loop_allowed": True,
        "human_approval_required": True,
        "ai_can_approve_or_execute": False,
    },
}


def normalize_operation_mode(
    value: Any, *, allow_none: bool = False, allow_inherit: bool = False,
) -> str | None:
    """Validate and normalize an operation mode value strictly."""
    if value is None:
        if allow_none:
            return None
        raise ValueError(
            f"operation_mode must be one of {', '.join(OPERATION_MODES)}"
        )
    if not isinstance(value, str) or value != value.strip():
        raise ValueError(
            f"operation_mode must be one of {', '.join(OPERATION_MODES)}"
        )
    if allow_inherit and value == "inherit":
        return None
    if value not in OPERATION_MODES:
        allowed = (
            [*OPERATION_MODES, "inherit"] if allow_inherit else list(OPERATION_MODES)
        )
        raise ValueError(f"operation_mode must be one of {', '.join(allowed)}")
    return value


def operation_mode_policy(mode: str) -> dict[str, Any]:
    """Return a defensive copy of the policy metadata for a validated mode."""
    normalized = normalize_operation_mode(mode)
    assert normalized is not None
    return dict(OPERATION_MODE_DESCRIPTIONS[normalized])


def operation_mode_catalog() -> dict[str, Any]:
    """Return the full catalog of supported human-in-the-loop operation modes."""
    return {
        "default_mode": DEFAULT_OPERATION_MODE,
        "available_modes": list(OPERATION_MODES),
        "modes": {
            mode: dict(meta) for mode, meta in OPERATION_MODE_DESCRIPTIONS.items()
        },
        "human_approval_required": True,
        "ai_can_approve_or_execute": False,
    }
