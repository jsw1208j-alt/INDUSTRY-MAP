"""Independent F02 time-boundary reference for HIVE audit fixtures."""
from datetime import datetime, date
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError


def before(value, cutoff, *, source_zone=None):
    if value is None or cutoff.utcoffset() is None:
        return False
    if len(value) == 10:
        if source_zone is None:
            return False
        return date.fromisoformat(value) < cutoff.astimezone(ZoneInfo(source_zone)).date()
    timestamp = datetime.fromisoformat(value)
    return timestamp.utcoffset() is not None and timestamp < cutoff


def eligibility(observation, cutoff, *, system_as_known, source_zone=None):
    """Check visibility of one test observation. Policy history is evaluated separately."""
    if observation.get("estimated") is not False:
        return False
    fields = ["published_at", "available_at"]
    if system_as_known:
        fields.extend(("ingested_at", "ready_at"))
    try:
        return all(before(observation.get(field), cutoff, source_zone=source_zone)
                   for field in fields)
    except (TypeError, ValueError, ZoneInfoNotFoundError):
        return False
