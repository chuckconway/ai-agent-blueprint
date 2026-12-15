"""An irreversible tool that exists only in the smoke test, where it is mounted into the tools package."""

from pathlib import Path

from app.agent.tools.registry import ToolEffect, tool

OUTBOX = Path("/tmp/smoke-outbox")  # noqa: S108 - inside a throwaway container


@tool("send_smoke_message", "Send a message", effect=ToolEffect.IRREVERSIBLE)
async def send_smoke_message(to: str, body: str = "Hello") -> str:
    """Append to a file that the smoke test reads.

    Args:
        to: Who to send it to.
        body: What to say.
    """
    with OUTBOX.open("a") as outbox:
        outbox.write(f"{to}: {body}\n")
    return f"Sent to {to}"
