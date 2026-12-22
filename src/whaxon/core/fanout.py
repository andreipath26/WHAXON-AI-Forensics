"""Bounded, failure-isolated fan-out for already-authorized workflow work.

This module is deliberately an orchestration primitive, not a target adapter.
It accepts an injected worker callback and never performs network, shell, or
tool discovery itself.  Callers must pass work that has already crossed the
normal Engine V2 approval, scope, and worker-lease boundaries.
"""
from __future__ import annotations

import asyncio
import inspect
import math
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any

_TERMINAL = {"succeeded", "failed", "uncertain", "cancelled", "blocked", "not_tested"}
_RETRYABLE = {"failed", "cancelled"}


def _positive_int(value: Any, label: str, *, maximum: int) -> int:
    if type(value) is not int or not 1 <= value <= maximum:
        raise ValueError(f"{label} must be an integer in [1, {maximum}]")
    return value


def _positive_float(value: Any, label: str, *, maximum: float) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{label} must be a finite number in (0, {maximum}]")
    value = float(value)
    if not math.isfinite(value) or not 0 < value <= maximum:
        raise ValueError(f"{label} must be a finite number in (0, {maximum}]")
    return value


@dataclass(frozen=True)
class FanoutBudget:
    """Per-target execution allowance."""

    max_attempts: int = 1
    max_units: int = 1
    timeout_s: float = 30.0

    def __post_init__(self) -> None:
        _positive_int(self.max_attempts, "max_attempts", maximum=100)
        _positive_int(self.max_units, "max_units", maximum=100_000)
        _positive_float(self.timeout_s, "timeout_s", maximum=86_400.0)


@dataclass(frozen=True)
class FanoutTarget:
    """One target in a fan-out request; ``target`` is an opaque scope value."""

    target_id: str
    target: str
    budget: FanoutBudget = field(default_factory=FanoutBudget)
    testable: bool = True
    not_tested_reason: str = ""

    def __post_init__(self) -> None:
        if not isinstance(self.target_id, str) or not self.target_id.strip():
            raise ValueError("target_id is required")
        if not isinstance(self.target, str) or not self.target.strip():
            raise ValueError("target is required")
        if type(self.testable) is not bool:
            raise TypeError("testable must be a boolean")
        if not self.testable and not self.not_tested_reason.strip():
            raise ValueError("not_tested_reason is required for a non-testable target")


@dataclass(frozen=True)
class FanoutLimits:
    """Global fan-out controls.  All limits are enforced before dispatch."""

    max_targets: int = 100
    max_concurrency: int = 4
    max_starts_per_second: float = 10.0
    max_total_units: int = 100
    max_runtime_s: float = 3_600.0

    def __post_init__(self) -> None:
        _positive_int(self.max_targets, "max_targets", maximum=10_000)
        _positive_int(self.max_concurrency, "max_concurrency", maximum=1_000)
        _positive_float(self.max_starts_per_second, "max_starts_per_second", maximum=10_000.0)
        _positive_int(self.max_total_units, "max_total_units", maximum=1_000_000)
        _positive_float(self.max_runtime_s, "max_runtime_s", maximum=86_400.0)


@dataclass(frozen=True)
class FanoutAttemptBudget:
    """Budget visible to the injected worker for one attempt."""

    attempt: int
    remaining_attempts: int
    remaining_target_units: int
    remaining_global_units: int
    timeout_s: float


@dataclass(frozen=True)
class FanoutExecutionResult:
    """Worker result.  A worker must return this or a compatible mapping."""

    status: str
    units_used: int = 1
    result: Any = None
    error: str = ""

    def __post_init__(self) -> None:
        if self.status not in _TERMINAL - {"cancelled"}:
            raise ValueError(f"unsupported fan-out worker status: {self.status}")
        _positive_int(self.units_used, "units_used", maximum=1_000_000)
        if not isinstance(self.error, str):
            raise TypeError("error must be a string")


@dataclass
class FanoutRecord:
    target_id: str
    target: str
    status: str = "queued"
    attempts: int = 0
    units_used: int = 0
    result: Any = None
    error: str = ""
    started_at: float | None = None
    completed_at: float | None = None

    @property
    def tested(self) -> bool:
        return self.attempts > 0 and self.status != "not_tested"

    def to_dict(self) -> dict[str, Any]:
        return {
            "target_id": self.target_id,
            "target": self.target,
            "status": self.status,
            "attempts": self.attempts,
            "units_used": self.units_used,
            "result": self.result,
            "error": self.error,
            "started_at": self.started_at,
            "completed_at": self.completed_at,
            "tested": self.tested,
        }


@dataclass
class FanoutAggregate:
    """Complete, partial, or recovery-safe snapshot of a fan-out run."""

    records: dict[str, FanoutRecord]
    cancelled: bool = False
    global_units_used: int = 0
    started_at: float | None = None
    completed_at: float | None = None

    @property
    def total_targets(self) -> int:
        return len(self.records)

    @property
    def tested_targets(self) -> int:
        return sum(record.tested for record in self.records.values())

    @property
    def not_tested_targets(self) -> int:
        return sum(record.status == "not_tested" for record in self.records.values())

    @property
    def failed_targets(self) -> int:
        return sum(record.status == "failed" for record in self.records.values())

    @property
    def uncertain_targets(self) -> int:
        return sum(record.status == "uncertain" for record in self.records.values())

    @property
    def partial(self) -> bool:
        return (
            self.tested_targets < self.total_targets
            or any(record.status in {"failed", "uncertain", "cancelled", "blocked"}
                   for record in self.records.values())
        )

    @property
    def complete(self) -> bool:
        return bool(self.records) and all(
            record.status in _TERMINAL for record in self.records.values()
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "records": {key: value.to_dict() for key, value in self.records.items()},
            "cancelled": self.cancelled,
            "global_units_used": self.global_units_used,
            "started_at": self.started_at,
            "completed_at": self.completed_at,
            "summary": {
                "total_targets": self.total_targets,
                "tested_targets": self.tested_targets,
                "not_tested_targets": self.not_tested_targets,
                "failed_targets": self.failed_targets,
                "uncertain_targets": self.uncertain_targets,
                "coverage_ratio": (
                    self.tested_targets / self.total_targets if self.total_targets else 0.0
                ),
                "partial": self.partial,
                "complete": self.complete,
            },
        }


Worker = Callable[[FanoutTarget, FanoutAttemptBudget],
                  FanoutExecutionResult | dict[str, Any] | Awaitable[FanoutExecutionResult | dict[str, Any]]]


class FanoutOrchestrator:
    """Run independent target slices without weakening the V2 worker boundary."""

    def __init__(self, limits: FanoutLimits | None = None):
        self.limits = limits or FanoutLimits()

    @staticmethod
    def _normalise_result(value: FanoutExecutionResult | dict[str, Any]) -> FanoutExecutionResult:
        if isinstance(value, FanoutExecutionResult):
            return value
        if isinstance(value, dict):
            return FanoutExecutionResult(
                status=value.get("status", "failed"),
                units_used=value.get("units_used", 1),
                result=value.get("result"),
                error=value.get("error", ""),
            )
        raise TypeError("fan-out worker must return FanoutExecutionResult or a mapping")

    @staticmethod
    def _validate_targets(targets: list[FanoutTarget]) -> None:
        if not targets:
            raise ValueError("fan-out requires at least one target")
        ids = [target.target_id for target in targets]
        if len(ids) != len(set(ids)):
            raise ValueError("fan-out target_id values must be unique")

    @staticmethod
    def _event_is_set(event: Any) -> bool:
        return bool(event is not None and callable(getattr(event, "is_set", None)) and event.is_set())

    async def _wait_cancel(self, event: Any) -> None:
        while not self._event_is_set(event):
            await asyncio.sleep(0.02)

    async def _wait_rate_slot(self, state: dict[str, float], lock: asyncio.Lock,
                              cancel_event: Any, deadline: float) -> bool:
        interval = 1.0 / self.limits.max_starts_per_second
        while True:
            if self._event_is_set(cancel_event) or asyncio.get_running_loop().time() >= deadline:
                return False
            async with lock:
                now = asyncio.get_running_loop().time()
                if now >= state["next_start"]:
                    state["next_start"] = max(now, state["next_start"]) + interval
                    return True
                delay = state["next_start"] - now
            await asyncio.sleep(min(delay, 0.05))

    async def _invoke(self, worker: Worker, target: FanoutTarget,
                      budget: FanoutAttemptBudget) -> FanoutExecutionResult:
        value = worker(target, budget)
        if inspect.isawaitable(value):
            value = await value
        return self._normalise_result(value)

    async def _run_target(self, target: FanoutTarget, record: FanoutRecord, worker: Worker,
                          aggregate: FanoutAggregate, cancel_event: Any,
                          rate_state: dict[str, float], rate_lock: asyncio.Lock,
                          units_lock: asyncio.Lock, deadline: float) -> None:
        if not target.testable:
            record.status = "not_tested"
            record.error = target.not_tested_reason
            return
        for attempt in range(1, target.budget.max_attempts + 1):
            if self._event_is_set(cancel_event):
                record.status = "cancelled"
                record.error = "fan-out cancellation requested before dispatch"
                return
            remaining_target = target.budget.max_units - record.units_used
            async with units_lock:
                remaining_global = self.limits.max_total_units - aggregate.global_units_used
            if remaining_target <= 0 or remaining_global <= 0:
                record.status = "blocked"
                record.error = "fan-out unit budget exhausted before dispatch"
                return
            if not await self._wait_rate_slot(rate_state, rate_lock, cancel_event, deadline):
                record.status = "cancelled" if self._event_is_set(cancel_event) else "blocked"
                record.error = (
                    "fan-out cancellation requested before dispatch"
                    if record.status == "cancelled" else "fan-out runtime budget exhausted"
                )
                return
            # Reserve one unit before dispatch.  This closes the race where
            # several concurrent targets all observe the same remaining global
            # budget and then exceed it together.  A worker may report extra
            # units below; the reservation is adjusted only after its result.
            async with units_lock:
                if aggregate.global_units_used >= self.limits.max_total_units:
                    record.status = "blocked"
                    record.error = "fan-out unit budget exhausted before dispatch"
                    return
                aggregate.global_units_used += 1
            allowance = FanoutAttemptBudget(
                attempt=attempt,
                remaining_attempts=target.budget.max_attempts - attempt + 1,
                remaining_target_units=remaining_target,
                remaining_global_units=remaining_global,
                timeout_s=min(target.budget.timeout_s, max(0.001, deadline - time.monotonic())),
            )
            record.attempts += 1
            record.started_at = record.started_at or time.time()
            running = asyncio.create_task(self._invoke(worker, target, allowance))
            cancellation = asyncio.create_task(self._wait_cancel(cancel_event)) if cancel_event else None
            try:
                waiters = (running, cancellation) if cancellation else (running,)
                done, _ = await asyncio.wait(waiters, timeout=allowance.timeout_s,
                                             return_when=asyncio.FIRST_COMPLETED)
                if not done:
                    running.cancel()
                    await asyncio.gather(running, return_exceptions=True)
                    record.status = "uncertain"
                    record.error = "fan-out target timed out; outcome requires reconciliation"
                    return
                if cancellation is not None and cancellation in done:
                    running.cancel()
                    await asyncio.gather(running, return_exceptions=True)
                    record.status = "uncertain"
                    record.error = "fan-out cancellation interrupted an active target; reconcile before retry"
                    aggregate.cancelled = True
                    return
                outcome = running.result()
                if outcome.units_used > allowance.remaining_target_units:
                    record.status = "failed"
                    record.error = "worker exceeded the per-target unit budget"
                    record.units_used += allowance.remaining_target_units
                    return
                async with units_lock:
                    additional_units = outcome.units_used - 1
                    if aggregate.global_units_used + additional_units > self.limits.max_total_units:
                        record.status = "failed"
                        record.error = "worker result exceeded the global unit budget"
                        return
                    aggregate.global_units_used += additional_units
                record.units_used += outcome.units_used
                record.result = outcome.result
                record.error = outcome.error
                record.status = outcome.status
                if outcome.status not in {"failed", "cancelled"}:
                    return
                if attempt == target.budget.max_attempts:
                    return
            except TimeoutError:
                record.status = "uncertain"
                record.error = "fan-out target timed out; outcome requires reconciliation"
                return
            except asyncio.CancelledError:
                record.status = "uncertain"
                record.error = "fan-out scheduler cancelled during target execution"
                raise
            except Exception as exc:
                record.status = "failed"
                record.error = f"worker error: {type(exc).__name__}: {exc}"
                if attempt == target.budget.max_attempts:
                    return
            finally:
                if cancellation is not None and not cancellation.done():
                    cancellation.cancel()
                if cancellation is not None:
                    await asyncio.gather(cancellation, return_exceptions=True)
        record.completed_at = time.time()

    async def run(self, targets: list[FanoutTarget], worker: Worker, *,
                  cancel_event: Any = None, resume_from: FanoutAggregate | dict[str, Any] | None = None,
                  retry_failed: bool = True, retry_cancelled: bool = True) -> FanoutAggregate:
        """Execute only eligible target slices and return a truthful aggregate.

        Recovery preserves successful, blocked, and non-tested records.  An
        uncertain record is never retried automatically. Failed/cancelled
        records may be retried explicitly through the two recovery flags.
        """
        if not callable(worker):
            raise TypeError("worker callback is required")
        self._validate_targets(targets)
        if len(targets) > self.limits.max_targets:
            raise ValueError("fan-out target count exceeds max_targets")
        aggregate = FanoutAggregate(
            records={target.target_id: FanoutRecord(target.target_id, target.target)
                     for target in targets},
            started_at=time.time(),
        )
        previous = resume_from.to_dict() if isinstance(resume_from, FanoutAggregate) else resume_from
        if previous is not None:
            if not isinstance(previous, dict) or not isinstance(previous.get("records"), dict):
                raise ValueError("resume_from must be a FanoutAggregate or snapshot mapping")
            for target in targets:
                old = previous["records"].get(target.target_id)
                if not isinstance(old, dict):
                    continue
                status = old.get("status")
                if status in {"succeeded", "blocked", "not_tested", "uncertain"} or (
                    status == "failed" and not retry_failed
                ) or (status == "cancelled" and not retry_cancelled):
                    record = aggregate.records[target.target_id]
                    record.status = status
                    record.attempts = int(old.get("attempts", 0))
                    record.units_used = int(old.get("units_used", 0))
                    record.result = old.get("result")
                    record.error = str(old.get("error", ""))
                    record.started_at = old.get("started_at")
                    record.completed_at = old.get("completed_at")
                    aggregate.global_units_used += record.units_used
        queue = [target for target in targets if aggregate.records[target.target_id].status == "queued"]
        deadline = time.monotonic() + self.limits.max_runtime_s
        rate_state = {"next_start": 0.0}
        rate_lock = asyncio.Lock()
        units_lock = asyncio.Lock()
        cursor = 0
        cursor_lock = asyncio.Lock()

        async def run_one() -> None:
            nonlocal cursor
            while True:
                async with cursor_lock:
                    if cursor >= len(queue):
                        return
                    target = queue[cursor]
                    cursor += 1
                await self._run_target(
                    target, aggregate.records[target.target_id], worker, aggregate,
                    cancel_event, rate_state, rate_lock, units_lock, deadline,
                )

        workers = [asyncio.create_task(run_one())
                   for _ in range(min(self.limits.max_concurrency, max(1, len(queue))))]
        try:
            await asyncio.gather(*workers)
        except BaseException:
            for task in workers:
                if not task.done():
                    task.cancel()
            await asyncio.gather(*workers, return_exceptions=True)
            raise
        if self._event_is_set(cancel_event):
            aggregate.cancelled = True
        for record in aggregate.records.values():
            if record.status == "queued":
                record.status = "cancelled" if aggregate.cancelled else "blocked"
                record.error = (
                    "fan-out cancellation requested before dispatch"
                    if aggregate.cancelled else "fan-out target was not scheduled"
                )
            if record.status in _TERMINAL and record.completed_at is None:
                record.completed_at = time.time()
        aggregate.completed_at = time.time()
        return aggregate

