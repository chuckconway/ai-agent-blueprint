"""Example tool. Copy this file to add your own."""

from datetime import UTC, datetime
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from app.agent.tools.registry import ToolEffect, tool
from app.core.exceptions import ValidationError


@tool("get_current_time", "Get the current date and time in a time zone", effect=ToolEffect.READ)
async def get_current_time(timezone: str = "UTC") -> str:
    """Return the current time.

    Args:
        timezone: IANA time zone name, such as "America/New_York".
    """
    try:
        zone = ZoneInfo(timezone)
    except (ZoneInfoNotFoundError, ValueError) as exc:
        raise ValidationError(f"Unknown time zone: {timezone}") from exc
    return datetime.now(UTC).astimezone(zone).strftime("%Y-%m-%d %H:%M:%S %Z")
