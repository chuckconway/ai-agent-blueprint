"""SAQ worker settings. Entry point: `saq app.worker.settings.settings`."""

from saq import Queue

from app.core.config import get_settings
from app.core.logging import configure_logging
from app.core.task_queue.config import QUEUE_NAME
from app.worker.cron import CRON_JOBS
from app.worker.tasks import ALL_TASKS

configure_logging()
settings_obj = get_settings()

settings = {
    "queue": Queue.from_url(settings_obj.redis_url, name=QUEUE_NAME),
    "functions": list(ALL_TASKS.values()),
    "cron_jobs": CRON_JOBS,
    "concurrency": 10,
}
