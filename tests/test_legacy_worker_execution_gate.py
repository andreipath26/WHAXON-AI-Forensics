"""The retired legacy queue cannot execute behind the Engine V2 boundary."""

from __future__ import annotations

import asyncio
import math

from whaxon.core.worker import drain_async


def test_legacy_worker_drain_is_inert():
    class Store:
        def claim_pending(self, **_kwargs):
            raise AssertionError("retired worker must not claim legacy jobs")

    class Runner:
        async def run_tool(self, **_kwargs):
            raise AssertionError("retired worker must not invoke ToolRunner")

    assert asyncio.run(drain_async(Store(), Runner())) == 0


def test_retired_worker_rejects_non_finite_or_unbounded_inputs():
    class Store:
        pass

    class Runner:
        pass

    for value in (True, 0, -1, math.nan, math.inf, "120"):
        try:
            asyncio.run(drain_async(Store(), Runner(), lease_ttl_s=value))
        except ValueError:
            pass
        else:
            raise AssertionError("invalid lease TTL was accepted")

    for value in (True, 0, -1, 1001, 1.5, "50"):
        try:
            asyncio.run(drain_async(Store(), Runner(), max_jobs=value))
        except ValueError:
            pass
        else:
            raise AssertionError("invalid job bound was accepted")
