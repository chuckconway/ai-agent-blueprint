"""Task queue interface. Use this to enqueue background tasks from any layer."""

from typing import Any

from saq import Queue

from app.core.config import get_settings
from app.core.task_queue.config import QUEUE_NAME

_queue: Queue | None = None


async def get_queue() -> Queue:
    """Get or create the SAQ queue instance."""
    global _queue  # noqa: PLW0603 - module-level singleton by design
    if _queue is None:
        settings = get_settings()
        _queue = Queue.from_url(settings.redis_url, name=QUEUE_NAME)
    return _queue


async def enqueue(task_name: str, *, timeout: int, **kwargs: Any) -> str | None:
    """Enqueue a task by name.

    IMPORTANT: Always specify timeout explicitly. SAQ defaults to 10 seconds
    which is far too short for I/O or LLM calls. Use DEFAULT_JOB_TIMEOUT (300s)
    from app.core.task_queue.config.

    Args:
        task_name: Name of the task (must be registered in ALL_TASKS)
        timeout: Job timeout in seconds (required, no default — forces explicit choice)
        **kwargs: Arguments passed to the task function

    Returns:
        Job ID, or None if SAQ dropped the job because one with the same key is already queued
    """
    queue = await get_queue()
    job = await queue.enqueue(task_name, timeout=timeout, **kwargs)
    return job.id if job else None
