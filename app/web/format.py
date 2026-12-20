"""Small pure helpers that turn data into words for the pages."""

from datetime import datetime

from app.web.constants import MINUTES_PER_DAY, MINUTES_PER_HOUR


def age_text(then: datetime, now: datetime) -> str:
    """How long ago something happened: "just now", "12 min ago", "3 h ago", "2 d ago"."""
    minutes = max(int((now - then).total_seconds() // 60), 0)
    if minutes < 1:
        return "just now"
    if minutes < MINUTES_PER_HOUR:
        return f"{minutes} min ago"
    if minutes < MINUTES_PER_DAY:
        return f"{minutes // MINUTES_PER_HOUR} h ago"
    return f"{minutes // MINUTES_PER_DAY} d ago"
