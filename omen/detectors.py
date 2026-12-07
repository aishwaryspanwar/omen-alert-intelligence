"""Explainable detection layers used by the Omen engine.

Each layer is a few lines of statistics an on-call engineer can check by hand:
seasonal median + MAD baseline, persistence, multi-metric corroboration and a
robust trend projection. All windows are trailing, so every decision is causal.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

from omen.config import HOURS_PER_DAY, MINUTES_PER_DAY, MINUTES_PER_HOUR, EngineParams, EngineSettings
from omen.intervals import trailing_count
from omen.timebase import is_weekend

DAY_TYPES = 2  # weekday, weekend


def _bucket_position(minutes: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    """Day type, the two neighbouring hour buckets and the interpolation weight."""
    day_type = is_weekend(minutes).astype(np.int64)
    position = (minutes % MINUTES_PER_DAY) / MINUTES_PER_HOUR - 0.5  # bucket centres at h + 0.5
    lower = np.floor(position).astype(np.int64)
    weight = position - lower
    return day_type, lower % HOURS_PER_DAY, (lower + 1) % HOURS_PER_DAY, weight


def _per_bucket(values: np.ndarray, bucket: np.ndarray, how: str) -> np.ndarray:
    """Median (or count) of each column per bucket id, shaped [DAY_TYPES, 24, metric]."""
    frame = pd.DataFrame(values).groupby(bucket)
    stat = frame.median() if how == "median" else frame.count()
    full = stat.reindex(range(DAY_TYPES * HOURS_PER_DAY))
    return full.to_numpy(dtype=float).reshape(DAY_TYPES, HOURS_PER_DAY, values.shape[1])


@dataclass(frozen=True)
class SeasonalBaseline:
    """Robust 'normal' per (weekday/weekend, hour of day) and metric: median and MAD."""

    median: np.ndarray  # [day type, hour, metric]
    scale: np.ndarray  # robust sd = 1.4826 * MAD, same shape
    ready: np.ndarray  # [metric] enough history in (nearly) every bucket?

    @classmethod
    def fit(cls, values: np.ndarray, minutes: np.ndarray, settings: EngineSettings) -> SeasonalBaseline:
        bucket = is_weekend(minutes).astype(np.int64) * HOURS_PER_DAY + (minutes % MINUTES_PER_DAY) // MINUTES_PER_HOUR
        enough = np.nan_to_num(_per_bucket(values, bucket, "count")) >= settings.baseline_min_samples
        median = _fill_from_neighbours(np.where(enough, _per_bucket(values, bucket, "median"), np.nan))
        # residuals against the interpolated median, so within-hour drift is not counted as spread
        residual = np.abs(values - _interpolate(median, minutes))
        mad = _fill_from_neighbours(np.where(enough, _per_bucket(residual, bucket, "median"), np.nan))
        floor = settings.min_scale_fraction * np.abs(np.nan_to_num(median)) + np.finfo(float).eps
        ready = enough.mean(axis=(0, 1)) >= settings.baseline_min_ready_share
        return cls(median=median, scale=np.maximum(settings.mad_to_sd * mad, floor), ready=ready)

    def zscores(self, values: np.ndarray, minutes: np.ndarray) -> np.ndarray:
        """Robust z per minute and metric; NaN where data is missing or the baseline is not ready."""
        z = (values - _interpolate(self.median, minutes)) / _interpolate(self.scale, minutes)
        z[:, ~self.ready] = np.nan
        return z


def _fill_from_neighbours(table: np.ndarray) -> np.ndarray:
    """Fill thin hour buckets (e.g. excluded maintenance hours) from the hours around them."""
    hours = np.arange(HOURS_PER_DAY)
    filled = table.copy()
    for day_type in range(table.shape[0]):
        for metric in range(table.shape[2]):
            column = table[day_type, :, metric]
            known = np.isfinite(column)
            if known.any() and not known.all():
                filled[day_type, ~known, metric] = np.interp(
                    hours[~known], hours[known], column[known], period=HOURS_PER_DAY
                )
    return filled


def _interpolate(table: np.ndarray, minutes: np.ndarray) -> np.ndarray:
    day_type, lower, upper, weight = _bucket_position(minutes)
    weight = weight[:, None]
    return (1 - weight) * table[day_type, lower] + weight * table[day_type, upper]


def persistent(mask: np.ndarray, window: int, fraction: float) -> np.ndarray:
    """True now and in at least `fraction` of the last `window` minutes: filters blips."""
    needed = int(np.ceil(fraction * window))
    return mask & (trailing_count(mask, window) >= needed)


def page_condition(z: np.ndarray, missing: np.ndarray, params: EngineParams, settings: EngineSettings) -> np.ndarray:
    """P1 when 2+ metrics agree at page level, or one metric is extreme.

    Fail open: while any metric is missing, one metric at page level is enough.
    """
    window, fraction = params.persist_minutes, settings.persist_fraction
    with np.errstate(invalid="ignore"):
        high = persistent(z >= params.z_page, window, fraction)
        extreme = persistent(z >= params.z_extreme, window, fraction).any(axis=1)
    required = np.where(missing.any(axis=1), 1, settings.min_corroborating_metrics)
    return (high.sum(axis=1) >= required) | extreme


def joint_condition(z: np.ndarray, params: EngineParams, settings: EngineSettings) -> np.ndarray:
    """Early notice: 2+ metrics elevated together at a level too low to trust on one metric.

    Real precursors move several metrics at once; noise rarely does, so agreement buys
    a lower threshold and a shorter persistence than a single-metric ticket.
    """
    if params.z_joint <= 0:
        return np.zeros(len(z), dtype=bool)
    with np.errstate(invalid="ignore"):
        elevated = persistent(z >= params.z_joint, settings.joint_persist_min, settings.persist_fraction)
    return elevated.sum(axis=1) >= settings.min_corroborating_metrics


@dataclass(frozen=True)
class Trend:
    level: np.ndarray  # rolling median of z, [minute, metric]
    slope: np.ndarray  # z per minute between consecutive half-windows
    sustained_slope: np.ndarray  # smallest of the last few consecutive slopes


def _delayed(values: np.ndarray, minutes: int) -> np.ndarray:
    out = np.full_like(values, np.nan)
    out[minutes:] = values[: len(values) - minutes]
    return out


def robust_trend(z: np.ndarray, half: int, settings: EngineSettings) -> Trend:
    """Median-of-halves slope: insensitive to single spikes, unlike a least-squares fit."""
    level = pd.DataFrame(z).rolling(half, min_periods=half).median().to_numpy()
    slope = (level - _delayed(level, half)) / half
    sustained = slope
    for windows_back in range(1, settings.ew_rising_windows):
        sustained = np.minimum(sustained, _delayed(slope, windows_back * half))
    return Trend(level=level, slope=slope, sustained_slope=sustained)


def early_warning_condition(trend: Trend, params: EngineParams, settings: EngineSettings) -> np.ndarray:
    """2+ metrics rising steadily and projected to reach page level within the horizon.

    Requiring the rise across several consecutive half-windows rejects step changes
    such as deploys, which jump once and then sit flat.
    """
    if params.ew_horizon_min <= 0:
        return np.zeros(len(trend.level), dtype=bool)
    with np.errstate(invalid="ignore", divide="ignore"):
        time_to_breach = (params.z_page - trend.level) / trend.slope
        candidate = (
            (trend.sustained_slope > settings.ew_slope_min)
            & (trend.level >= settings.ew_z_min)
            & (trend.level < params.z_page)
            & (time_to_breach <= params.ew_horizon_min)
        )
    agreeing = candidate.sum(axis=1) >= settings.ew_min_metrics
    return persistent(agreeing, settings.ew_persist_min, 1.0)
