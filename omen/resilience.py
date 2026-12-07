"""T6: behaviour when data is unavailable or Omen itself fails.

Principle: fail open (more alerts), never fail silent. Each scenario injects one fault
into a pilot app's 8-week test period and checks the promised behaviour.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
import pandas as pd

from omen.config import METRICS, MINUTES_PER_DAY, MINUTES_PER_HOUR, TEST_PERIOD, EngineParams, OmenConfig
from omen.detectors import SeasonalBaseline
from omen.engine import EngineResult, OmenEngine, Telemetry
from omen.evaluate import AppContext, StreamScore, engine_score
from omen.logs import get_logger

log = get_logger(__name__)


@dataclass(frozen=True)
class ScenarioResult:
    name: str
    passed: bool
    expectation: str
    observed: str
    details: dict = field(default_factory=dict)


def _test_slice(ctx: AppContext) -> tuple[slice, np.ndarray]:
    window = slice(TEST_PERIOD.start, TEST_PERIOD.end)
    return window, ctx.sim.values[window].astype(float)


def _run(ctx: AppContext, telemetry: Telemetry, params: EngineParams, engine: OmenEngine | None = None) -> EngineResult:
    engine = engine or ctx.engine
    return engine.run(engine.prepare(telemetry, ctx.sim.alerts), params)


def _telemetry(ctx: AppContext, values: np.ndarray, **faults: np.ndarray) -> Telemetry:
    window, _ = _test_slice(ctx)
    return Telemetry(values=values, start_minute=TEST_PERIOD.start, maintenance=ctx.sim.maintenance[window], **faults)


def _first_after(notifications: pd.DataFrame, detector: str, start: int) -> float:
    hits = notifications[(notifications["detector"] == detector) & (notifications["minute"] >= start)]
    return float(hits["minute"].min() - start) if len(hits) else float("nan")


def _quiet_minute(ctx: AppContext, hours: float) -> int:
    """Start of the first test-period stretch of `hours` with no issue in progress."""
    length = int(hours * MINUTES_PER_HOUR)
    busy = ctx.sim.issues[["precursor_start", "end"]].to_numpy()
    for candidate in range(TEST_PERIOD.start + MINUTES_PER_DAY, TEST_PERIOD.end - length, MINUTES_PER_HOUR):
        if not ((busy[:, 0] < candidate + length) & (busy[:, 1] > candidate)).any():
            return candidate
    raise ValueError("no quiet stretch found in the test period")


def telemetry_gap(ctx: AppContext, params: EngineParams, cfg: OmenConfig) -> ScenarioResult:
    res = cfg.resilience
    _, values = _test_slice(ctx)
    start = _quiet_minute(ctx, res.gap_hours)
    length = int(res.gap_hours * MINUTES_PER_HOUR)
    values[start - TEST_PERIOD.start : start - TEST_PERIOD.start + length, METRICS.index(res.gap_metric)] = np.nan
    result = _run(ctx, _telemetry(ctx, values), params)
    delay = _first_after(result.notifications, f"data-missing:{res.gap_metric}", start)
    limit = cfg.engine.gap_minutes
    return ScenarioResult(
        name="telemetry gap",
        passed=bool(np.isfinite(delay) and delay <= limit),
        expectation=f"'data missing' alert within {limit} min of a {res.gap_hours:g} h {res.gap_metric} gap",
        observed=f"alert after {delay:g} min",
        details={"gap_start_minute": start, "alert_delay_min": delay},
    )


def stale_data(ctx: AppContext, params: EngineParams, cfg: OmenConfig) -> ScenarioResult:
    res = cfg.resilience
    _, values = _test_slice(ctx)
    start = _quiet_minute(ctx, res.stale_hours)
    length = int(res.stale_hours * MINUTES_PER_HOUR)
    lag = np.zeros_like(values)
    offset = start - TEST_PERIOD.start
    lag[offset : offset + length, METRICS.index(res.stale_metric)] = res.stale_lag_min
    result = _run(ctx, _telemetry(ctx, values, lag_minutes=lag), params)
    delay = _first_after(result.notifications, f"data-missing:{res.stale_metric}", start)
    limit = cfg.engine.gap_minutes
    return ScenarioResult(
        name="stale data",
        passed=bool(np.isfinite(delay) and delay <= limit),
        expectation=(
            f"readings {res.stale_lag_min} min late (> {cfg.engine.stale_after_min} min) treated as missing; "
            f"alert within {limit} min"
        ),
        observed=f"alert after {delay:g} min",
        details={"stale_start_minute": start, "alert_delay_min": delay},
    )


def cold_start(ctx: AppContext, params: EngineParams, cfg: OmenConfig, warm: StreamScore) -> ScenarioResult:
    """A new app with days, not months, of history: fall back to legacy static thresholds."""
    days = cfg.resilience.cold_start_days * MINUTES_PER_DAY
    minutes = np.arange(TEST_PERIOD.start - days, TEST_PERIOD.start)
    baseline = SeasonalBaseline.fit(ctx.sim.values[minutes], minutes, cfg.engine)
    engine = OmenEngine(
        baseline,
        ctx.engine.policy,
        ctx.engine.high_criticality,
        cfg.engine,
        cfg.simulation.maintenance_metrics,
    )
    _, values = _test_slice(ctx)
    score = engine_score(_run(ctx, _telemetry(ctx, values), params, engine), ctx.sim, TEST_PERIOD, cfg.evaluation)
    fallback = not baseline.ready.any()
    passed = fallback and score.major_page_rate == 1.0 and score.per_day >= warm.per_day
    return ScenarioResult(
        name="cold start",
        passed=bool(passed),
        expectation=(
            "baseline not ready -> legacy static thresholds (deduped); all majors still paged; more alerts, not fewer"
        ),
        observed=(
            f"baseline ready={bool(baseline.ready.any())}; majors paged {score.majors_paged}/{score.majors}; "
            f"{score.per_day:.1f} notifications/day vs {warm.per_day:.1f} when warm"
        ),
        details={"notifications_per_day": score.per_day, "majors_paged": score.majors_paged, "majors": score.majors},
    )


def engine_outage(ctx: AppContext, params: EngineParams, cfg: OmenConfig) -> ScenarioResult:
    """Omen stops heartbeating across a major incident; the watchdog must cover it."""
    res, ev = cfg.resilience, cfg.evaluation
    majors = ctx.sim.issues[(ctx.sim.issues["kind"] == "major") & TEST_PERIOD.contains(ctx.sim.issues["start"])]
    major = majors.iloc[0]
    outage_start = int(major["precursor_start"]) - res.outage_before_min
    outage_end = int(major["start"]) + res.outage_after_min
    _, values = _test_slice(ctx)
    heartbeat = np.ones(len(values), dtype=bool)
    heartbeat[outage_start - TEST_PERIOD.start : outage_end - TEST_PERIOD.start] = False
    notes = _run(ctx, _telemetry(ctx, values, heartbeat=heartbeat), params).notifications
    notice_delay = _first_after(notes, "watchdog: omen heartbeat lost", outage_start)
    pages = notes[
        (notes["severity"] == 1)
        & (notes["minute"] >= major["precursor_start"])
        & (notes["minute"] < major["start"] + ev.page_deadline_min)
    ]
    page_delay = float(pages["minute"].min() - major["start"]) if len(pages) else float("nan")
    timeout = cfg.engine.watchdog_timeout_min
    passed = notice_delay <= timeout and np.isfinite(page_delay)
    return ScenarioResult(
        name="engine outage (watchdog)",
        passed=bool(passed),
        expectation=(
            f"'degraded' notice within {timeout} min; deduped legacy rules page the major "
            f"inside the outage within {ev.page_deadline_min} min of impact"
        ),
        observed=f"notice after {notice_delay:g} min; major paged at {page_delay:+g} min vs impact start",
        details={
            "outage_minutes": outage_end - outage_start,
            "notice_delay_min": notice_delay,
            "page_delay_min": page_delay,
        },
    )


def run_scenarios(ctx: AppContext, params: EngineParams, warm: StreamScore, cfg: OmenConfig) -> list[ScenarioResult]:
    results = [
        telemetry_gap(ctx, params, cfg),
        stale_data(ctx, params, cfg),
        cold_start(ctx, params, cfg, warm),
        engine_outage(ctx, params, cfg),
    ]
    for result in results:
        log.info("T6 %-26s %s: %s", result.name, "PASS" if result.passed else "FAIL", result.observed)
    return results
