"""Calendar helpers on integer simulated minutes (minute 0 = Monday 00:00)."""

from __future__ import annotations

import numpy as np

from omen.config import DAYS_PER_WEEK, MINUTES_PER_DAY, MINUTES_PER_HOUR, WEEKEND_DAYS


def hour_of_day(minutes: np.ndarray) -> np.ndarray:
    """Fractional hour of day, 0 <= h < 24."""
    return (minutes % MINUTES_PER_DAY) / MINUTES_PER_HOUR


def day_of_week(minutes: np.ndarray) -> np.ndarray:
    return (minutes // MINUTES_PER_DAY) % DAYS_PER_WEEK


def is_weekend(minutes: np.ndarray) -> np.ndarray:
    return np.isin(day_of_week(minutes), WEEKEND_DAYS)


def calendar_mask(minutes: np.ndarray, windows: tuple[tuple[tuple[int, ...], float, float], ...]) -> np.ndarray:
    """True for minutes inside any (weekdays, start hour, end hour) recurring window."""
    hours = hour_of_day(minutes)
    weekday = day_of_week(minutes)
    mask = np.zeros(len(minutes), dtype=bool)
    for days, start_hour, end_hour in windows:
        mask |= np.isin(weekday, days) & (hours >= start_hour) & (hours < end_hour)
    return mask
