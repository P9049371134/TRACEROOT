"""Organization timezone helpers for accurate MSME business date boundaries."""

from __future__ import annotations

from datetime import UTC, date, datetime, time, timedelta
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

DEFAULT_FACTORY_TZ = "Asia/Kolkata"


def resolve_tz(tz_name: str | None) -> ZoneInfo:
    """Resolve an IANA timezone name, falling back safely to Asia/Kolkata."""
    candidate = (tz_name or DEFAULT_FACTORY_TZ).strip() or DEFAULT_FACTORY_TZ
    try:
        return ZoneInfo(candidate)
    except ZoneInfoNotFoundError:
        return ZoneInfo(DEFAULT_FACTORY_TZ)


def factory_today(tz_name: str | None = None, *, now_utc: datetime | None = None) -> date:
    """Return the current local calendar date in the organization's timezone."""
    ref = now_utc if now_utc is not None else datetime.now(UTC)
    if ref.tzinfo is None:
        ref = ref.replace(tzinfo=UTC)
    return ref.astimezone(resolve_tz(tz_name)).date()


def date_bounds_to_utc(
    date_from: date,
    date_to: date,
    tz_name: str | None = None,
) -> tuple[datetime, datetime]:
    """Convert inclusive local factory calendar dates [date_from, date_to] to UTC bounds.

    Returns (start_inclusive_utc, end_exclusive_utc) so midnight boundaries
    (e.g., 00:00:00 IST = 18:30:00 UTC previous day) are exact without gaps or overlaps.
    """
    tz = resolve_tz(tz_name)
    start_local = datetime.combine(date_from, time.min, tzinfo=tz)
    end_local_excl = datetime.combine(date_to + timedelta(days=1), time.min, tzinfo=tz)
    return start_local.astimezone(UTC), end_local_excl.astimezone(UTC)


def preset_date_range(
    preset: str,
    tz_name: str | None = None,
    *,
    now_utc: datetime | None = None,
) -> tuple[date, date]:
    """Compute inclusive calendar date range in factory timezone for standard presets."""
    today = factory_today(tz_name, now_utc=now_utc)
    key = preset.strip().lower()
    if key == "today":
        return today, today
    if key == "last_7d":
        return today - timedelta(days=6), today
    if key == "last_30d":
        return today - timedelta(days=29), today
    if key == "current_month":
        return today.replace(day=1), today
    if key == "previous_month":
        first_this = today.replace(day=1)
        last_prev = first_this - timedelta(days=1)
        return last_prev.replace(day=1), last_prev
    return today - timedelta(days=29), today
