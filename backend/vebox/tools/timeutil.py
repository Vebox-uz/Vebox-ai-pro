"""Time & date helpers (voice-safe)."""

from __future__ import annotations

from datetime import datetime
from datetime import timezone as dt_timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from .registry import ToolError, tool

DEFAULT_ZONE = "Asia/Tashkent"


@tool(
    name="time",
    description="Current date and time in an IANA timezone (default Asia/Tashkent).",
    parameters={
        "type": "object",
        "properties": {
            "timezone": {
                "type": "string",
                "description": "IANA timezone name, e.g. 'Europe/London'",
            }
        },
    },
)
async def current_time(timezone: str = DEFAULT_ZONE) -> str:
    tz_name = (timezone or DEFAULT_ZONE).strip()
    try:
        tz = ZoneInfo(tz_name)
    except (ZoneInfoNotFoundError, ValueError):
        raise ToolError(f"Unknown timezone '{tz_name}'.") from None
    now = datetime.now(tz)
    local = now.strftime("%A, %d %B %Y, %H:%M")
    utc = datetime.now(dt_timezone.utc).strftime("%H:%M UTC")
    return f"{local} ({tz_name}), {utc}"
