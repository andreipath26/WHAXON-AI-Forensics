"""LLMProvider: shared audit/plan logic over any LLMBackend."""
from __future__ import annotations

import json
import random
import re
import time
from collections.abc import Callable
from typing import Any

from ..actions import Action
from ..costs import estimate_tokens
from ..prompts import planner_v1
from ..provider import Provider
from .backends.base import BackendError, LLMBackend

_JSON_OBJ = re.compile(r"\{.*\}", re.DOTALL)

_HISTORY_KEEP = 5
_TRUNCATE_CHARS = 120
_OVERLOAD_STATUS_CODES = frozenset({429, 502, 503, 504, 529})
_OVERLOAD_RE = re.compile(
    r"\b(429|502|503|504|529|rate[_ -]?limit|too many requests|overloaded|"
    r"service unavailable|temporarily unavailable|capacity)\b",
    re.IGNORECASE,
)


def _classify_backend_error(exc: Exception) -> tuple[bool, float | None, str]:
    """Return (is_retryable_overload, retry_after_seconds, category)."""
    if isinstance(exc, TimeoutError):
        return True, None, "timeout"
    status = getattr(exc, "status_code", None) or getattr(exc, "code", None)
    retry_after_raw = getattr(exc, "retry_after", None)
    retry_after: float | None = None
    if retry_after_raw is not None:
        try:
            parsed = float(retry_after_raw)
            if parsed >= 0:
                retry_after = parsed
        except (TypeError, ValueError):
            retry_after = None
    if isinstance(status, int) and status in _OVERLOAD_STATUS_CODES:
        return True, retry_after, f"http_{status}"
    if getattr(exc, "retryable", False):
        return True, retry_after, "retryable_backend_error"
    msg = str(exc)
    if _OVERLOAD_RE.search(msg):
        return True, retry_after, "overload_message"
    return False, None, "non_retryable"


def _slim_catalog(catalog: list[dict]) -> list[dict]:
    """Project catalog entries to {id, name, category}.

    The planner prompt only promises those three fields. The full
    Tool asdict includes args, binary, outfile_flag, and more — all
    noise that bloats the payload and slows small local models.
    """
    out: list[dict] = []
    for t in catalog or []:
        out.append({
            "id": t.get("id"),
            "name": t.get("name"),
            "category": t.get("category"),
        })
    return out


def _truncate(s, n=_TRUNCATE_CHARS):
    s = "" if s is None else str(s)
    return s if len(s) <= n else s[:n] + "..."


def _slim_history(history: list[dict], keep: int = _HISTORY_KEEP) -> list[dict]:
    """Project history entries to a small fixed-shape dict.

    Drops the findings array (which can be dozens of entries after a
    scan) and keeps only what a planner needs to avoid repeating work:
    what ran, against what, and whether it succeeded. Caps at the last
    N steps, with a sentinel at index 0 if anything was omitted.
    """
    items = list(history or [])
    omitted = max(0, len(items) - keep)
    items = items[-keep:] if keep > 0 else []
    out: list[dict] = []
    if omitted:
        out.append({"_omitted": omitted})
    for h in items:
        action = (h or {}).get("action") or {}
        out.append({
            "kind": action.get("kind"),
            "tool_id": action.get("tool_id"),
            "target": action.get("target"),
            "ok": h.get("ok"),
            "summary": _truncate(h.get("summary")),
            "error": _truncate(h.get("error")),
        })
    return out


class LLMProvider(Provider):
    """Provider that delegates to an LLMBackend.

    Owns: system prompt, JSON parsing, action validation, retries.
    Delegates: HTTP, auth, provider-specific message shapes.
    """

    name = "llm"

    @property
    def usage(self) -> dict:
        return {"tokens_in": self._tokens_in,
                "tokens_out": self._tokens_out}

    def __init__(
        self,
        backend: LLMBackend,
        max_retries: int = 2,
        *,
        base_backoff_seconds: float = 0.5,
        max_backoff_seconds: float = 16.0,
        sleep_fn: Callable[[float], None] = time.sleep,
    ) -> None:
        self.backend = backend
        self.max_retries = max_retries
        self.base_backoff_seconds = max(0.0, float(base_backoff_seconds))
        self.max_backoff_seconds = max(self.base_backoff_seconds, float(max_backoff_seconds))
        self._sleep = sleep_fn
        self.name = backend.name
        self._system = planner_v1()
        self._tokens_in = 0
        self._tokens_out = 0
        self.overload_retries_used = 0

    def _compute_backoff(self, attempt: int, retry_after: float | None) -> float:
        exp = min(self.max_backoff_seconds, self.base_backoff_seconds * (2 ** attempt))
        jitter = random.uniform(0.0, min(0.5, exp * 0.25)) if exp > 0 else 0.0
        delay = exp + jitter
        if retry_after is not None:
            delay = max(delay, min(self.max_backoff_seconds, retry_after))
        return min(self.max_backoff_seconds, delay)

    def audit_prompt(self, goal: str, authorization_context=None) -> dict[str, Any]:
        if (
            getattr(self.backend, "requires_broker_authorization", False)
            and authorization_context is None
        ):
            return {
                "feasible": False,
                "reason": "remote AI provider requires persisted disclosure authorization",
                "extracted": {},
            }
        ok, reason = self.backend.available()
        if not ok:
            return {"feasible": False, "reason": reason, "extracted": {}}
        if not goal or not goal.strip():
            return {"feasible": False, "reason": "empty goal", "extracted": {}}
        return {"feasible": True, "reason": "", "extracted": {}}

    def plan_step(self, goal, history, catalog, scope_summary, step,
                  max_steps, phase="recon", prior_runs=None,
                  authorization_context=None, workflow_task=None):
        if authorization_context is None and workflow_task is not None:
            authorization_context = getattr(
                workflow_task, "_provider_authorization_context", None,
            )
        user = json.dumps({
            "GOAL": goal,
            "CATALOG": _slim_catalog(catalog),
            "SCOPE": scope_summary,
            "HISTORY": _slim_history(history),
            "STEP": step,
            "MAX_STEPS": max_steps,
            "PHASE": phase,
            "PRIOR_RUNS": prior_runs or {},
            "PHASE_RULES": (
                "To propose moving to a new kill-chain phase, emit an "
                "ask_human Action with proposed_phase set to one of: "
                "recon, enumeration, vulnerability, initial-access, "
                "post-access, lateral, done. The human will approve or "
                "reject; the current PHASE only changes on approval."
            ),
        }, default=str)
        messages = [
            {"role": "system", "content": self._system},
            {"role": "user", "content": user},
        ]
        if (
            getattr(self.backend, "requires_broker_authorization", False)
            and authorization_context is None
        ):
            return Action.ask_human(
                rationale="remote AI provider denied without persisted disclosure authorization",
                ai_source=self.name,
            )
        last_err = ""
        overload_attempt = 0
        for _attempt in range(self.max_retries + 1):
            try:
                if authorization_context is None:
                    raw = self.backend.chat(messages)
                else:
                    raw = self.backend.chat(messages, authorization_context=authorization_context)
            except (BackendError, TimeoutError) as e:
                retryable, retry_after, category = _classify_backend_error(e)
                if retryable and _attempt < self.max_retries:
                    delay = self._compute_backoff(overload_attempt, retry_after)
                    overload_attempt += 1
                    self.overload_retries_used += 1
                    if delay > 0:
                        self._sleep(delay)
                    last_err = f"{category}: {e}"
                    continue
                return Action.ask_human(
                    rationale=f"LLM backend error ({category}): {e}",
                    ai_source=self.name)
            except Exception as e:
                return Action.ask_human(
                    rationale="LLM backend crashed: %r" % (e,),
                    ai_source=self.name)
            self._tokens_in += estimate_tokens(self._system) + estimate_tokens(user)
            self._tokens_out += estimate_tokens(raw)
            parsed = self._parse(raw)
            if parsed is not None:
                return self._to_action(parsed)
            last_err = "model returned invalid JSON"
            messages.append({"role": "assistant", "content": raw})
            messages.append({"role": "user", "content": "Your previous reply was not a single JSON object. Reply again with exactly one JSON object and nothing else."})
        return Action.ask_human(
            rationale="could not obtain valid plan from model: %s" % last_err,
            ai_source=self.name)

    def _parse(self, raw: str) -> dict | None:
        if not raw:
            return None
        text = raw.strip()
        if text.startswith("```"):
            lines = text.splitlines()
            if lines and lines[0].startswith("```"):
                lines = lines[1:]
            if lines and lines[-1].strip().startswith("```"):
                lines = lines[:-1]
            text = chr(10).join(lines)
        m = _JSON_OBJ.search(text)
        if not m:
            return None
        try:
            obj = json.loads(m.group(0))
        except Exception:
            return None
        return obj if isinstance(obj, dict) else None

    def _to_action(self, obj: dict) -> Action:
        kind = obj.get("kind")
        rationale = str(obj.get("rationale") or "")[:500]
        try:
            confidence = float(obj.get("confidence", 0.0))
        except (TypeError, ValueError):
            confidence = 0.0
        confidence = max(0.0, min(1.0, confidence))
        if kind == "stop":
            return Action.stop(rationale=rationale or "done",
                               confidence=confidence or 1.0,
                               ai_source=self.name)
        if kind == "ask_human":
            return Action.ask_human(rationale=rationale or "need input",
                                    confidence=confidence or 1.0,
                                    ai_source=self.name)
        if kind == "run_tool":
            tool_id = obj.get("tool_id")
            target = obj.get("target")
            extra = obj.get("extra_args") or ""
            if not isinstance(tool_id, str) or not tool_id.strip():
                return Action.ask_human(
                    rationale="model produced run_tool without tool_id",
                    ai_source=self.name)
            if not isinstance(target, str) or not target.strip():
                return Action.ask_human(
                    rationale="model produced run_tool without target",
                    ai_source=self.name)
            if not isinstance(extra, str):
                extra = ""
            if "{" in extra or "}" in extra:
                extra = ""
            return Action.run_tool(tool_id.strip(), target.strip(),
                                   extra_args=extra.strip()[:200],
                                   rationale=rationale,
                                   confidence=confidence,
                                   ai_source=self.name)
        return Action.ask_human(
            rationale="model produced unknown kind %r" % (kind,),
            ai_source=self.name)
