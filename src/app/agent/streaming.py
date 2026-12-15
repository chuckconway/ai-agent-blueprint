"""SSE streaming utilities for the agent layer."""

import json
from collections.abc import AsyncGenerator, AsyncIterator
from contextlib import aclosing
from dataclasses import dataclass
from typing import Any

import structlog
from fastapi.responses import StreamingResponse

logger = structlog.get_logger()

# Without these, a proxy such as nginx can hold the reply back and deliver it all at once.
STREAM_HEADERS = {"Cache-Control": "no-cache", "X-Accel-Buffering": "no"}


@dataclass
class StreamEvent:
    """A server-sent event emitted during agent execution.

    Event types: conversation, text_delta, tool_call_started, tool_call_completed,
    action_requested, done, error.
    """

    event: str
    data: dict[str, Any]


def sse_stream(events: AsyncGenerator[StreamEvent]) -> StreamingResponse:
    """Create an SSE StreamingResponse from an async generator of events.

    Args:
        events: Async generator yielding StreamEvent instances.

    Returns:
        A StreamingResponse with text/event-stream content type.
    """

    async def generate() -> AsyncIterator[str]:
        # Headers are already sent, so a failure can only be reported as an event.
        try:
            async with aclosing(events):
                async for event in events:
                    payload = {"event": event.event, **event.data}
                    yield f"data: {json.dumps(payload)}\n\n"
        except Exception:  # noqa: BLE001 - outermost API boundary, the client must be told the stream failed
            logger.exception("agent_stream_failed")
            yield 'data: {"event": "error", "message": "Failed to get a response"}\n\n'
        yield 'data: {"event": "done"}\n\n'

    return StreamingResponse(generate(), media_type="text/event-stream", headers=STREAM_HEADERS)
