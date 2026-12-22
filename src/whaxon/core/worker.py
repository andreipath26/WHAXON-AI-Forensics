"""Lease-based durable worker for pending jobs."""
from __future__ import annotations

import asyncio
import logging

_log = logging.getLogger(__name__)
_DEFAULT_LEASE_TTL_S = 120.0


async def _renew_lease(store, runner, job_id: str, token: str, interval_s: float) -> None:
    """Keep a live job owned; terminate its process if its fencing token is lost."""
    while True:
        await asyncio.sleep(interval_s)
        try:
            renewed = store.heartbeat_job(job_id, token)
        except Exception:
            _log.exception("heartbeat failed for job %s", job_id)
            renewed = False
        if not renewed:
            _log.error("worker lost lease for job %s; cancelling execution", job_id)
            try:
                await runner.cancel(job_id)
            except Exception:
                _log.exception("could not cancel job after lease loss: %s", job_id)
            return


async def drain_async(
    store, runner, *, max_jobs: int = 50, exclude_ids=None, include_ids=None,
    lease_ttl_s: float = _DEFAULT_LEASE_TTL_S, worker_id: str | None = None,
) -> int:
    """Retired legacy queue entry point.

    Engine V2 requests are owned by ``Core.drain_workflow_run_requests``. A
    stale caller must not turn a legacy JobStore row into an unapproved direct
    ToolRunner execution, so this compatibility function is deliberately
    inert and returns zero.
    """
    if lease_ttl_s < 3:
        raise ValueError("lease_ttl_s must be at least 3 seconds")
    del store, runner, max_jobs, exclude_ids, include_ids, worker_id
    return 0


def drain(store, runner, *, max_jobs: int = 50, exclude_ids=None) -> int:
    """Synchronous wrapper for CLI/one-shot callers."""
    return asyncio.run(drain_async(
        store, runner, max_jobs=max_jobs, exclude_ids=exclude_ids,
    ))
