"""Synthetic-only qualification for Batch 8 P7 bounded fan-out."""
from __future__ import annotations

import asyncio
import time

import pytest

from whaxon.core.fanout import (
    FanoutBudget,
    FanoutExecutionResult,
    FanoutLimits,
    FanoutOrchestrator,
    FanoutTarget,
)


def test_fanout_is_bounded_and_failure_isolated():
    active = 0
    peak = 0
    calls: list[str] = []

    async def worker(target, budget):
        nonlocal active, peak
        calls.append(target.target_id)
        active += 1
        peak = max(peak, active)
        await asyncio.sleep(0.01)
        active -= 1
        if target.target_id == "bad":
            return FanoutExecutionResult("failed", error="synthetic failure")
        return FanoutExecutionResult("succeeded", result={"attempt": budget.attempt})

    aggregate = asyncio.run(FanoutOrchestrator(FanoutLimits(
        max_targets=5, max_concurrency=2, max_starts_per_second=1_000, max_total_units=5,
    )).run([
        FanoutTarget("a", "192.0.2.10"), FanoutTarget("bad", "192.0.2.11"),
        FanoutTarget("c", "192.0.2.12"),
    ], worker))
    assert peak <= 2
    assert calls == ["a", "bad", "c"]
    assert aggregate.records["a"].status == "succeeded"
    assert aggregate.records["bad"].status == "failed"
    assert aggregate.records["c"].status == "succeeded"
    assert aggregate.partial is True
    assert aggregate.complete is True


def test_per_target_attempt_budget_and_non_tested_aggregation():
    calls: list[str] = []

    async def worker(target, budget):
        calls.append(target.target_id)
        return FanoutExecutionResult("failed", error="retryable synthetic failure")

    aggregate = asyncio.run(FanoutOrchestrator(FanoutLimits(
        max_concurrency=3, max_starts_per_second=1_000, max_total_units=20,
    )).run([
        FanoutTarget("retry", "192.0.2.20", FanoutBudget(max_attempts=3, max_units=3)),
        FanoutTarget("excluded", "192.0.2.21", testable=False, not_tested_reason="out of scope"),
    ], worker))
    assert calls == ["retry", "retry", "retry"]
    assert aggregate.records["retry"].attempts == 3
    assert aggregate.records["excluded"].status == "not_tested"
    assert aggregate.not_tested_targets == 1
    assert aggregate.tested_targets == 1
    assert aggregate.to_dict()["summary"]["coverage_ratio"] == 0.5


def test_cancellation_marks_active_target_uncertain_and_pending_cancelled():
    cancel = asyncio.Event()
    started = asyncio.Event()

    async def worker(target, budget):
        started.set()
        await asyncio.sleep(10)
        return FanoutExecutionResult("succeeded")

    async def scenario():
        task = asyncio.create_task(FanoutOrchestrator(FanoutLimits(
            max_concurrency=1, max_starts_per_second=1_000, max_runtime_s=60,
        )).run([
            FanoutTarget("first", "192.0.2.30"), FanoutTarget("second", "192.0.2.31"),
        ], worker, cancel_event=cancel))
        await started.wait()
        cancel.set()
        return await task

    aggregate = asyncio.run(scenario())
    assert aggregate.cancelled is True
    assert aggregate.records["first"].status == "uncertain"
    assert aggregate.records["second"].status == "cancelled"


def test_recovery_retries_failed_but_preserves_uncertain_and_not_tested():
    calls: list[str] = []

    async def worker(target, budget):
        calls.append(target.target_id)
        return FanoutExecutionResult("succeeded", result="recovered")

    prior = {
        "records": {
            "ok": {"status": "succeeded", "attempts": 1, "units_used": 1},
            "failed": {"status": "failed", "attempts": 1, "units_used": 1},
            "uncertain": {"status": "uncertain", "attempts": 1, "units_used": 1},
            "skip": {"status": "not_tested", "attempts": 0, "units_used": 0},
        }
    }
    aggregate = asyncio.run(FanoutOrchestrator(FanoutLimits(
        max_concurrency=2, max_starts_per_second=1_000, max_total_units=10,
    )).run([
        FanoutTarget("ok", "192.0.2.40"), FanoutTarget("failed", "192.0.2.41"),
        FanoutTarget("uncertain", "192.0.2.42"), FanoutTarget("skip", "192.0.2.43"),
    ], worker, resume_from=prior))
    assert calls == ["failed"]
    assert aggregate.records["ok"].status == "succeeded"
    assert aggregate.records["failed"].status == "succeeded"
    assert aggregate.records["uncertain"].status == "uncertain"
    assert aggregate.records["skip"].status == "not_tested"


def test_rate_and_global_budget_are_enforced():
    starts: list[float] = []

    async def worker(target, budget):
        starts.append(time.monotonic())
        return FanoutExecutionResult("succeeded", units_used=1)

    aggregate = asyncio.run(FanoutOrchestrator(FanoutLimits(
        max_concurrency=3, max_starts_per_second=20, max_total_units=2,
    )).run([
        FanoutTarget("one", "192.0.2.50"), FanoutTarget("two", "192.0.2.51"),
        FanoutTarget("three", "192.0.2.52"),
    ], worker))
    assert len(starts) == 2
    assert aggregate.global_units_used == 2
    assert sum(record.status == "blocked" for record in aggregate.records.values()) == 1
    assert starts[1] - starts[0] >= 0.04


def test_invalid_or_duplicate_target_contracts_fail_closed():
    with pytest.raises(ValueError):
        asyncio.run(FanoutOrchestrator().run([
            FanoutTarget("same", "192.0.2.60"), FanoutTarget("same", "192.0.2.61"),
        ], lambda target, budget: FanoutExecutionResult("succeeded")))
    with pytest.raises(ValueError):
        FanoutBudget(max_attempts=0)

