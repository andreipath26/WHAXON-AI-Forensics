"""Reusable frontend state management envelope (A190) for V2 UI pages."""
from __future__ import annotations

from typing import Any

UI_VIEW_STATES = frozenset({"loading", "ready", "empty", "offline", "error", "blocked"})


def build_frontend_state_envelope(
    *,
    route: str,
    state: str,
    data: dict[str, Any] | None = None,
    error_message: str = "",
    unavailable_controls: tuple[str, ...] = (),
) -> dict[str, Any]:
    """Return a canonical, truthful UI state envelope shared across V2 pages (A190)."""
    if state not in UI_VIEW_STATES:
        raise ValueError(f"unsupported UI view state: {state!r}")
    return {
        "route": route,
        "state": state,
        "data": dict(data or {}),
        "error_message": error_message if state in {"error", "blocked", "offline"} else "",
        "unavailable_controls": list(unavailable_controls),
    }
