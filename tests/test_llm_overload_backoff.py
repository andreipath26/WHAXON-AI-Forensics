"""Tests for classified overload detection and adaptive backoff in LLMProvider (A091)."""
from __future__ import annotations

import json

from whaxon.ai.providers.backends.base import BackendError, LLMBackend
from whaxon.ai.providers.llm import LLMProvider


class _StubBackend(LLMBackend):
    name = "stub"
    requires_broker_authorization = False

    def __init__(self, responses: list[object]) -> None:
        super().__init__(model="stub-model")
        self._responses = list(responses)
        self.calls = 0

    def available(self) -> tuple[bool, str]:
        return True, ""

    def chat(self, messages, authorization_context=None) -> str:
        self.calls += 1
        item = self._responses.pop(0)
        if isinstance(item, Exception):
            raise item
        return str(item)


def _done_action_json() -> str:
    return json.dumps({
        "kind": "stop",
        "rationale": "complete",
    })


def test_overload_429_retries_with_retry_after_and_succeeds() -> None:
    err = BackendError("429 Too Many Requests")
    err.status_code = 429  # type: ignore[attr-defined]
    err.retry_after = 1.5  # type: ignore[attr-defined]

    sleeps: list[float] = []
    backend = _StubBackend([err, _done_action_json()])
    provider = LLMProvider(
        backend,
        max_retries=2,
        base_backoff_seconds=0.25,
        max_backoff_seconds=5.0,
        sleep_fn=sleeps.append,
    )

    action = provider.plan_step(
        goal="check target",
        history=[],
        catalog=[],
        scope_summary={},
        step=1,
        max_steps=5,
    )
    assert action.kind == "stop"
    assert backend.calls == 2
    assert provider.overload_retries_used == 1
    assert len(sleeps) == 1
    assert 1.5 <= sleeps[0] <= 5.0


def test_non_retryable_backend_error_fails_immediately() -> None:
    err = BackendError("401 Unauthorized: invalid API key")
    err.status_code = 401  # type: ignore[attr-defined]

    sleeps: list[float] = []
    backend = _StubBackend([err, _done_action_json()])
    provider = LLMProvider(
        backend,
        max_retries=2,
        base_backoff_seconds=0.5,
        sleep_fn=sleeps.append,
    )

    action = provider.plan_step(
        goal="check target",
        history=[],
        catalog=[],
        scope_summary={},
        step=1,
        max_steps=5,
    )
    assert action.kind == "ask_human"
    assert "non_retryable" in action.rationale
    assert backend.calls == 1
    assert provider.overload_retries_used == 0
    assert sleeps == []


def test_overload_exhausts_retry_budget() -> None:
    err = BackendError("503 Service Unavailable")
    err.status_code = 503  # type: ignore[attr-defined]

    sleeps: list[float] = []
    backend = _StubBackend([err, err, err])
    provider = LLMProvider(
        backend,
        max_retries=2,
        base_backoff_seconds=0.5,
        max_backoff_seconds=4.0,
        sleep_fn=sleeps.append,
    )

    action = provider.plan_step(
        goal="check target",
        history=[],
        catalog=[],
        scope_summary={},
        step=1,
        max_steps=5,
    )
    assert action.kind == "ask_human"
    assert "http_503" in action.rationale
    assert backend.calls == 3
    assert provider.overload_retries_used == 2
    assert len(sleeps) == 2
    assert sleeps[1] >= 0.99  # exponential growth from 0.5 -> 1.0 + jitter
