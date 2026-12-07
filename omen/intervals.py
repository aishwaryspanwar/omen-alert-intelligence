"""Vectorised time-window helpers shared by the simulator, classifier, engine and evaluation.

Times are integer minutes; intervals are half-open [start, end).
"""

from __future__ import annotations

import numpy as np

TIE_BREAK = 1e-4  # add tie_rank * TIE_BREAK to a minute to order simultaneous events


def runs(mask: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Start (inclusive) and end (exclusive) indices of each run of True in a 1-D mask."""
    padded = np.concatenate(([0], np.asarray(mask, dtype=np.int8), [0]))
    step = np.diff(padded)
    return np.flatnonzero(step == 1), np.flatnonzero(step == -1)


def rising_edges(mask: np.ndarray) -> np.ndarray:
    """Indices where a 1-D mask turns True: how a naive static-threshold rule fires."""
    return runs(mask)[0]


def trailing_count(mask: np.ndarray, window: int) -> np.ndarray:
    """Number of True values in the trailing `window` samples (inclusive), along axis 0."""
    totals = np.cumsum(mask, axis=0, dtype=np.int32)
    counts = totals.copy()
    counts[window:] -= totals[:-window]
    return counts


def interval_mask(n: int, starts: np.ndarray, ends: np.ndarray) -> np.ndarray:
    """Boolean mask of length n that is True inside any [start, end) interval."""
    delta = np.zeros(n + 1, dtype=np.int32)
    np.add.at(delta, np.clip(starts, 0, n), 1)
    np.add.at(delta, np.clip(ends, 0, n), -1)
    return np.cumsum(delta[:n]) > 0


def interval_ids(n: int, starts: np.ndarray, ends: np.ndarray, ids: np.ndarray) -> np.ndarray:
    """Per-minute id of the covering interval (-1 if none); later intervals win overlaps."""
    out = np.full(n, -1, dtype=np.int32)
    for start, end, ident in zip(np.clip(starts, 0, n), np.clip(ends, 0, n), ids, strict=True):
        out[start:end] = ident
    return out


def first_in_window(sorted_times: np.ndarray, starts: np.ndarray, ends: np.ndarray) -> np.ndarray:
    """First time inside each [start, end) window, NaN when the window holds none."""
    result = np.full(len(starts), np.nan)
    if len(sorted_times) == 0:
        return result
    idx = np.searchsorted(sorted_times, starts, side="left")
    in_range = idx < len(sorted_times)
    candidate = sorted_times[np.minimum(idx, len(sorted_times) - 1)]
    hit = in_range & (candidate < ends)
    result[hit] = candidate[hit]
    return result


def count_in_windows(sorted_times: np.ndarray, starts: np.ndarray, ends: np.ndarray) -> np.ndarray:
    """Number of sorted times inside each [start, end) window."""
    return np.searchsorted(sorted_times, ends, side="left") - np.searchsorted(sorted_times, starts, side="left")


def count_prior_within(groups: np.ndarray, keys: np.ndarray, window: float) -> np.ndarray:
    """For each event, how many earlier events of the same group lie within `window`.

    `keys` order events in time; add a unique fractional tie-break so simultaneous
    events have a defined order. Returned counts align with the input order.
    """
    n = len(keys)
    if n == 0:
        return np.zeros(0, dtype=np.int64)
    order = np.lexsort((keys, groups))
    span = float(keys.max() - keys.min()) + window + 1.0
    composite = groups[order].astype(np.float64) * span + (keys[order] - keys.min())
    left = np.searchsorted(composite, composite - window, side="left")
    counts = np.empty(n, dtype=np.int64)
    counts[order] = np.arange(n) - left
    return counts


def count_next_within(groups: np.ndarray, keys: np.ndarray, window: float) -> np.ndarray:
    """Mirror of count_prior_within: how many later events of the same group within `window`."""
    return count_prior_within(groups, -keys, window)
