"""Safe bridge for synchronous entry points that invoke async Engine V2 APIs.

CLI and one-shot worker entry points are synchronous public APIs, but they are
also called by embedded hosts and tests that may already own an event loop.
``asyncio.run`` rejects that supported embedding case.  Keep the async work in
the existing loop when there is no caller loop; otherwise isolate the bridge
in a short-lived thread with its own loop.  This does not alter provider or
authorization behavior and avoids monkey-patching asyncio globally.
"""
from __future__ import annotations

import asyncio
import threading
from collections.abc import Coroutine
from typing import Any, TypeVar

T = TypeVar("T")


def run_sync(awaitable: Coroutine[Any, Any, T]) -> T:
    """Resolve an awaitable from ordinary or event-loop-hosted sync code."""
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return asyncio.run(awaitable)

    result: list[T] = []
    failure: list[BaseException] = []

    def run_in_isolated_loop() -> None:
        try:
            result.append(asyncio.run(awaitable))
        except BaseException as exc:  # propagate the original failure to caller
            failure.append(exc)

    thread = threading.Thread(
        target=run_in_isolated_loop,
        name="whaxon-async-compat",
        daemon=True,
    )
    thread.start()
    thread.join()
    if failure:
        raise failure[0]
    if not result:
        raise RuntimeError("async bridge completed without a result")
    return result[0]
