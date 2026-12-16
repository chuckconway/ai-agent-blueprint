"""Runs work that must finish even if the request that started it is cancelled."""

import asyncio
from collections.abc import Coroutine
from typing import Any

# The event loop only keeps weak references to tasks, so hold each one until it finishes.
_running: set[asyncio.Task[Any]] = set()


async def finish_even_if_cancelled[T](work: Coroutine[Any, Any, T]) -> T:
    """Wait for the work in its own task, which a client's disconnect doesn't cancel."""
    task = asyncio.create_task(work)
    _running.add(task)
    task.add_done_callback(_running.discard)
    return await asyncio.shield(task)
