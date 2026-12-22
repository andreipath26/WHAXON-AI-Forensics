"""The retired legacy queue cannot execute behind the Engine V2 boundary."""

from __future__ import annotations

import asyncio

from whaxon.core.worker import drain_async


def test_legacy_worker_drain_is_inert():
    class Store:
        def claim_pending(self, **_kwargs):
            raise AssertionError("retired worker must not claim legacy jobs")

    class Runner:
        async def run_tool(self, **_kwargs):
            raise AssertionError("retired worker must not invoke ToolRunner")

    assert asyncio.run(drain_async(Store(), Runner())) == 0
