"""Logging setup shared by the API and the worker."""

import structlog


def configure_logging() -> None:
    """Configure structlog for every process entry point.

    Uses plain tracebacks: structlog's default prints local variables, which
    include LLM clients and settings, and so writes API keys to the logs.
    """
    structlog.configure(
        processors=[
            structlog.contextvars.merge_contextvars,
            structlog.processors.add_log_level,
            structlog.processors.StackInfoRenderer(),
            structlog.processors.TimeStamper(fmt="iso"),
            structlog.dev.ConsoleRenderer(exception_formatter=structlog.dev.plain_traceback),
        ]
    )
