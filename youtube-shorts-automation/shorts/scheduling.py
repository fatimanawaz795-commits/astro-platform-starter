from __future__ import annotations

from datetime import datetime, time, timedelta, timezone


def next_publish_times(
    times_utc: tuple[str, ...],
    count: int,
    lead_minutes: int,
    now: datetime | None = None,
) -> list[datetime]:
    if count < 1:
        raise ValueError("count must be positive.")
    current = now or datetime.now(timezone.utc)
    if current.tzinfo is None:
        current = current.replace(tzinfo=timezone.utc)
    current = current.astimezone(timezone.utc)
    earliest = current + timedelta(minutes=lead_minutes)
    candidates: list[datetime] = []
    for day_offset in range(8):
        day = (current + timedelta(days=day_offset)).date()
        for value in times_utc:
            hour, minute = (int(part) for part in value.split(":"))
            candidate = datetime.combine(day, time(hour, minute), tzinfo=timezone.utc)
            if candidate >= earliest:
                candidates.append(candidate)
        if len(candidates) >= count:
            return sorted(candidates)[:count]
    raise ValueError("Could not find enough future publication slots within eight days.")
