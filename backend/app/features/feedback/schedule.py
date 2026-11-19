"""When a project's next scheduled import is due (all times UTC)."""

from __future__ import annotations

from datetime import datetime, timedelta


def next_run_after(now: datetime, cadence: str, hour_utc: int, day_of_week: int | None) -> datetime:
    """The first slot strictly after ``now``: the next full hour (hourly), the next
    ``hour_utc:00`` (daily), or the next ``hour_utc:00`` on ``day_of_week`` (weekly, Monday = 0)."""
    if cadence == "hourly":
        return now.replace(minute=0, second=0, microsecond=0) + timedelta(hours=1)
    candidate = now.replace(hour=hour_utc, minute=0, second=0, microsecond=0)
    if cadence == "weekly":
        candidate += timedelta(days=((day_of_week or 0) - now.weekday()) % 7)
        return candidate if candidate > now else candidate + timedelta(days=7)
    return candidate if candidate > now else candidate + timedelta(days=1)
