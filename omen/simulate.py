"""Simulated 12-month world per application, calibrated to the brief's table.

Only the summary table is real. Metric readings, legacy alerts, incidents, operator
ratings and incident records are SIMULATED here so every method downstream can be
exercised and scored against a known ground truth.

World model (normalised units, noise sd = 1, converted to physical units at the end):
    metric = daily seasonality + AR(1) noise + injected events
Events: transient spikes, benign deploys/batch jobs (60% inside the maintenance
calendar), minor actionable issues and major incidents with a precursor ramp.
Legacy alerting: static thresholds, rising-edge firing, each rule copied across
several monitoring sources (intentional duplicates). The "warn" threshold sits below
the normal weekday peak, which is what makes it flap.
"""

from __future__ import annotations

import zlib
from dataclasses import dataclass, replace
from enum import IntEnum

import numpy as np
import pandas as pd

from omen.config import (
    HOURS_PER_DAY,
    METRICS,
    N_METRICS,
    SEED,
    SIM_DAYS,
    SIM_MINUTES,
    SIM_MONTHS,
    EvaluationConfig,
    OmenConfig,
    Severity,
    SimulationConfig,
)
from omen.data import AppProfile
from omen.intervals import first_in_window, interval_ids, rising_edges
from omen.logs import get_logger
from omen.timebase import calendar_mask, hour_of_day, is_weekend

log = get_logger(__name__)


class Cause(IntEnum):
    """Ground-truth generator of a minute's deviation; higher wins when events overlap."""

    NORMAL = 0
    SPIKE = 1
    BENIGN = 2
    MINOR = 3
    MAJOR = 4


class Stream(IntEnum):
    """Independent random streams, so changing one event rate leaves the rest unchanged."""

    NOISE = 0
    SOURCES = 1
    SPIKES = 2
    BENIGN = 3
    MINORS = 4
    MAJORS = 5
    OPERATIONS = 6


WARN, CRIT = "warn", "crit"
LEVEL_SEVERITY = {WARN: Severity.P2, CRIT: Severity.P1}


@dataclass(frozen=True)
class LegacyRule:
    family: str  # one logical rule; its copies are intentional duplicates
    app: str
    metric: int
    level: str
    threshold: float  # physical units
    severity: Severity
    copies: int


@dataclass(frozen=True)
class Knobs:
    """Per-app generator settings found by calibration."""

    warn_margin: float
    spikes_per_day: float
    minors_per_day: float
    ramp_mean_min: float


@dataclass
class AppSimulation:
    app: AppProfile
    values: np.ndarray  # [minute, metric] physical units, the stream Omen reads
    alerts: pd.DataFrame  # legacy alert log + simulation-only ground-truth columns
    issues: pd.DataFrame  # ground truth: majors and minor actionable issues
    benign: pd.DataFrame  # ground truth: deploys / batch jobs
    records: pd.DataFrame  # what operations recorded (imperfect)
    maintenance: np.ndarray  # [minute] bool, planned maintenance calendar
    rules: tuple[LegacyRule, ...]
    knobs: Knobs


@dataclass
class _World:
    """Event-independent part of the world, reused across calibration iterations."""

    base: np.ndarray  # [minute, metric] seasonality + AR noise
    source_noise: np.ndarray  # [copy, minute, metric]
    maintenance: np.ndarray
    minutes: np.ndarray


def _rng(app: AppProfile, stream: Stream) -> np.random.Generator:
    app_key = zlib.crc32(app.name.encode())
    return np.random.default_rng(np.random.SeedSequence([SEED, app_key, int(stream)]))


# ------------------------------------------------------------------- base world
def _seasonality(minutes: np.ndarray, cfg: SimulationConfig) -> np.ndarray:
    phase = 2 * np.pi * (hour_of_day(minutes) - cfg.trough_hour) / HOURS_PER_DAY
    load = 0.5 - 0.5 * np.cos(phase)
    amplitude = np.where(
        is_weekend(minutes), cfg.weekday_amplitude * cfg.weekend_amplitude_factor, cfg.weekday_amplitude
    )
    return amplitude * load


def _ar_noise(rng: np.random.Generator, n: int, cfg: SimulationConfig) -> np.ndarray:
    """Unit-variance AR(1)-like noise via a truncated exponential kernel (fast, vectorised)."""
    kernel = cfg.noise_ar_coef ** np.arange(cfg.noise_kernel_len)
    kernel /= np.sqrt(np.sum(kernel**2))
    white = rng.standard_normal(n + cfg.noise_kernel_len - 1)
    return np.convolve(white, kernel, mode="valid")


def _build_world(app: AppProfile, cfg: SimulationConfig) -> _World:
    minutes = np.arange(SIM_MINUTES)
    season = _seasonality(minutes, cfg)
    noise_rng = _rng(app, Stream.NOISE)
    base = np.stack([season + _ar_noise(noise_rng, SIM_MINUTES, cfg) for _ in METRICS], axis=1)
    copies = cfg.copies_per_rule[app.name]
    source_noise = _rng(app, Stream.SOURCES).normal(0.0, cfg.source_noise_sd, size=(copies, SIM_MINUTES, N_METRICS))
    maintenance = calendar_mask(minutes, cfg.maintenance_windows)
    return _World(
        base=base.astype(np.float32),
        source_noise=source_noise.astype(np.float32),
        maintenance=maintenance,
        minutes=minutes,
    )


def _copy_lag(copy: int, cfg: SimulationConfig) -> int:
    return min(copy, cfg.max_copy_lag_min)


def _source_series(signal: np.ndarray, world: _World, copy: int, metric: int, cfg: SimulationConfig) -> np.ndarray:
    """What monitoring source `copy` observes: delayed by its collection lag, own noise."""
    lag = _copy_lag(copy, cfg)
    series = signal[:, metric]
    if lag:
        series = np.concatenate((np.full(lag, series[0], dtype=series.dtype), series[:-lag]))
    return series + world.source_noise[copy, :, metric]


def _thresholds(warn_margin: float, cfg: SimulationConfig) -> dict[str, float]:
    return {
        WARN: cfg.weekday_amplitude + warn_margin,
        CRIT: cfg.weekday_amplitude + cfg.crit_margin,
    }


# ------------------------------------------------------------------------ events
def _uniform_ints(rng: np.random.Generator, bounds: tuple[int, int], size: int) -> np.ndarray:
    return rng.integers(bounds[0], bounds[1] + 1, size=size)


def _event_metrics(rng: np.random.Generator, first: int, second_prob: float) -> list[int]:
    metrics = [first]
    if rng.random() < second_prob:
        metrics.append(int(rng.choice([m for m in range(N_METRICS) if m != first])))
    return metrics


@dataclass
class _Canvas:
    """Event effects added to the metrics, plus the ground-truth cause of every minute."""

    effect: np.ndarray  # [minute, metric]
    cause: np.ndarray  # [minute, metric] Cause codes

    def mark(self, start: int, end: int, metric: int, kind: Cause) -> None:
        window = self.cause[start:end, metric]
        np.maximum(window, np.int8(kind), out=window)

    def add_plateau(self, start: int, end: int, metric: int, magnitude: float, onset: int, kind: Cause) -> None:
        end = min(end, SIM_MINUTES)
        length = end - start
        if length <= 0:
            return
        self.effect[start:end, metric] += np.minimum(np.arange(1, length + 1) / max(onset, 1), 1.0) * magnitude
        self.mark(start, end, metric, kind)


def _inject_spikes(canvas: _Canvas, knobs: Knobs, app: AppProfile, cfg: SimulationConfig) -> None:
    rng = _rng(app, Stream.SPIKES)
    count = round(knobs.spikes_per_day * SIM_DAYS)
    max_duration = cfg.spike_duration_min[1]
    starts = rng.integers(0, SIM_MINUTES - max_duration, size=count)
    durations = _uniform_ints(rng, cfg.spike_duration_min, count)
    magnitudes = rng.uniform(*cfg.spike_magnitude, size=count)
    metrics = rng.integers(0, N_METRICS, size=count)
    spikes = np.zeros_like(canvas.effect)  # overlapping spikes do not stack: one glitch, not two
    for offset in range(max_duration):
        active = durations > offset
        flat = (starts[active] + offset) * N_METRICS + metrics[active]
        np.maximum.at(spikes.reshape(-1), flat, magnitudes[active].astype(spikes.dtype))
        np.maximum.at(canvas.cause.reshape(-1), flat, np.int8(Cause.SPIKE))
    canvas.effect += spikes


def _inject_benign(canvas: _Canvas, world: _World, app: AppProfile, cfg: SimulationConfig) -> pd.DataFrame:
    rng = _rng(app, Stream.BENIGN)
    count = round(cfg.benign_per_day * SIM_DAYS)
    scheduled = rng.random(count) < cfg.benign_scheduled_share
    maintenance_minutes = np.flatnonzero(world.maintenance)
    starts = np.where(
        scheduled,
        rng.choice(maintenance_minutes, size=count),
        rng.integers(0, SIM_MINUTES, size=count),
    )
    durations = _uniform_ints(rng, cfg.benign_duration_min, count)
    rows = []
    for start, duration, is_scheduled in zip(starts, durations, scheduled, strict=True):
        metrics = _event_metrics(rng, METRICS.index("cpu"), cfg.benign_second_metric_prob)
        for metric in metrics:
            magnitude = rng.uniform(*cfg.benign_magnitude)
            canvas.add_plateau(start, start + duration, metric, magnitude, cfg.benign_onset_min, Cause.BENIGN)
        rows.append({"start": int(start), "end": int(start + duration), "scheduled": bool(is_scheduled)})
    return pd.DataFrame(rows)


def _inject_minors(canvas: _Canvas, knobs: Knobs, app: AppProfile, cfg: SimulationConfig) -> pd.DataFrame:
    rng = _rng(app, Stream.MINORS)
    count = round(knobs.minors_per_day * SIM_DAYS)
    max_duration = cfg.minor_duration_min[1]
    starts = rng.integers(0, SIM_MINUTES - max_duration, size=count)
    durations = _uniform_ints(rng, cfg.minor_duration_min, count)
    first_metrics = rng.integers(0, N_METRICS, size=count)
    rows = []
    for start, duration, first in zip(starts, durations, first_metrics, strict=True):
        metrics = _event_metrics(rng, int(first), cfg.minor_second_metric_prob)
        magnitude = rng.uniform(*cfg.minor_magnitude)
        for metric in metrics:
            canvas.add_plateau(start, start + duration, metric, magnitude, cfg.minor_onset_min, Cause.MINOR)
        rows.append(_issue_row("minor", start, start, start + duration, metrics, magnitude))
    return pd.DataFrame(rows)


def _major_starts(rng: np.random.Generator, count: int, margin: int, cfg: SimulationConfig) -> np.ndarray:
    """Uniform random impact starts, kept apart so incidents do not merge into one."""
    chosen: list[int] = []
    while len(chosen) < count:
        candidate = int(rng.integers(margin, SIM_MINUTES - margin))
        if all(abs(candidate - other) >= cfg.min_gap_between_majors_min for other in chosen):
            chosen.append(candidate)
    return np.sort(np.array(chosen, dtype=np.int64))


def _inject_majors(canvas: _Canvas, knobs: Knobs, app: AppProfile, cfg: SimulationConfig) -> pd.DataFrame:
    rng = _rng(app, Stream.MAJORS)
    count = round(app.major_incidents_per_month * SIM_MONTHS)
    max_ramp = int(np.ceil(knobs.ramp_mean_min * cfg.major_ramp_spread[1]))
    margin = max_ramp + cfg.major_duration_min[1] + cfg.major_decay_min + 1
    rows = []
    for start in _major_starts(rng, count, margin, cfg):
        ramp = max(round(knobs.ramp_mean_min * rng.uniform(*cfg.major_ramp_spread)), 2)
        duration = int(_uniform_ints(rng, cfg.major_duration_min, 1)[0])
        severity = rng.uniform(*cfg.major_severity)
        ramp_fraction = rng.uniform(*cfg.major_ramp_fraction)
        metrics = [METRICS.index("latency"), METRICS.index("error_rate")]
        if rng.random() < cfg.major_cpu_prob:
            metrics.append(METRICS.index("cpu"))
        precursor = start - ramp
        end = start + duration
        for metric in metrics:
            level = severity * rng.uniform(*cfg.major_metric_spread)
            shape = np.concatenate(
                (
                    np.linspace(0.0, ramp_fraction * level, ramp, endpoint=False),
                    np.full(duration, level),
                    np.linspace(level, 0.0, cfg.major_decay_min),
                )
            )
            canvas.effect[precursor : precursor + len(shape), metric] += shape
            canvas.mark(precursor, precursor + len(shape), metric, Cause.MAJOR)
        rows.append(_issue_row("major", precursor, start, end + cfg.major_decay_min, metrics, severity))
    return pd.DataFrame(rows)


def _issue_row(kind: str, precursor: int, start: int, end: int, metrics: list[int], size: float) -> dict:
    return {
        "kind": kind,
        "precursor_start": int(precursor),
        "start": int(start),
        "end": int(end),
        "metrics": ",".join(METRICS[m] for m in sorted(metrics)),
        "magnitude": float(size),
    }


# ----------------------------------------------------------------- legacy alerts
def legacy_rules(app: AppProfile, knobs: Knobs, cfg: SimulationConfig) -> tuple[LegacyRule, ...]:
    thresholds = _thresholds(knobs.warn_margin, cfg)
    copies = cfg.copies_per_rule[app.name]
    return tuple(
        LegacyRule(
            family=f"{app.name}.{metric}.{level}",
            app=app.name,
            metric=index,
            level=level,
            threshold=to_physical(np.array([thresholds[level]]), index, cfg)[0],
            severity=LEVEL_SEVERITY[level],
            copies=copies,
        )
        for index, metric in enumerate(METRICS)
        for level in (WARN, CRIT)
    )


def _fire_legacy_rules(
    signal: np.ndarray, world: _World, knobs: Knobs, cfg: SimulationConfig, rules: tuple[LegacyRule, ...]
) -> pd.DataFrame:
    thresholds = _thresholds(knobs.warn_margin, cfg)
    frames = []
    for rule in rules:
        for copy in range(rule.copies):
            series = _source_series(signal, world, copy, rule.metric, cfg)
            fired = rising_edges(series > thresholds[rule.level])
            frames.append(
                pd.DataFrame(
                    {
                        "minute": fired,
                        "family": rule.family,
                        "metric": np.int8(rule.metric),
                        "level": rule.level,
                        "copy": np.int8(copy),
                        "severity": np.int8(rule.severity),
                        "lag": np.int8(_copy_lag(copy, cfg)),
                    }
                )
            )
    alerts = pd.concat(frames, ignore_index=True)
    alerts["family"] = alerts["family"].astype("category")
    alerts["level"] = alerts["level"].astype("category")
    return alerts.sort_values(["minute", "family", "copy"], kind="stable").reset_index(drop=True)


def issue_windows(issues: pd.DataFrame, cfg: EvaluationConfig) -> tuple[np.ndarray, np.ndarray]:
    """[start, end) of each issue's actionable window: precursor start to end + grace."""
    starts = issues["precursor_start"].to_numpy()
    ends = issues["end"].to_numpy() + cfg.actionable_grace_min
    return starts, ends


def _annotate_truth(alerts: pd.DataFrame, cause: np.ndarray, issues: pd.DataFrame, cfg: OmenConfig) -> None:
    """Simulation-only ground truth: generating cause and the issue an alert relates to."""
    observed = np.maximum(alerts["minute"].to_numpy() - alerts["lag"].to_numpy(), 0)
    alerts["cause"] = cause[observed, alerts["metric"].to_numpy()]
    # majors are listed last so they win when a minor overlaps a major's window
    ordered = issues.sort_values("kind", key=lambda kind: kind.eq("major"), kind="stable")
    starts, ends = issue_windows(ordered, cfg.evaluation)
    per_minute = interval_ids(SIM_MINUTES, starts, ends, ordered.index.to_numpy())
    alerts["issue_id"] = per_minute[alerts["minute"].to_numpy()]
    alerts["actionable"] = alerts["issue_id"] >= 0


# -------------------------------------------------------------- operations data
def _operations_data(
    alerts: pd.DataFrame, issues: pd.DataFrame, app: AppProfile, cfg: SimulationConfig
) -> pd.DataFrame:
    """Incident/ticket records (all majors, most minors, jittered) and operator ratings."""
    rng = _rng(app, Stream.OPERATIONS)
    recorded = (issues["kind"] == "major") | (rng.random(len(issues)) < cfg.minor_record_prob)
    records = issues.loc[recorded, ["kind", "start", "end"]].copy()
    jitter = cfg.record_jitter_min
    records["start"] += rng.integers(-jitter, jitter + 1, size=len(records))
    records["end"] += rng.integers(-jitter, jitter + 1, size=len(records))
    records = records.reset_index(names="issue_id")

    rated = rng.random(len(alerts)) < cfg.rating_prob
    useful_prob = np.where(alerts["actionable"], cfg.rated_useful_prob_actionable, cfg.rated_useful_prob_noise)
    rating = (rng.random(len(alerts)) < useful_prob).astype(float)
    alerts["operator_rating"] = np.where(rated, rating, np.nan)
    return records


# ----------------------------------------------------------------- one simulation
def to_physical(normalised: np.ndarray, metric: int, cfg: SimulationConfig) -> np.ndarray:
    units = cfg.units[metric]
    return np.clip(units.offset + units.scale * normalised, units.lower, units.upper)


def _simulate(app: AppProfile, world: _World, knobs: Knobs, cfg: OmenConfig) -> AppSimulation:
    sim_cfg = cfg.simulation
    canvas = _Canvas(effect=np.zeros_like(world.base), cause=np.zeros(world.base.shape, dtype=np.int8))
    _inject_spikes(canvas, knobs, app, sim_cfg)
    benign = _inject_benign(canvas, world, app, sim_cfg)
    minors = _inject_minors(canvas, knobs, app, sim_cfg)
    majors = _inject_majors(canvas, knobs, app, sim_cfg)
    issues = pd.concat([majors, minors], ignore_index=True)
    signal = world.base + canvas.effect

    rules = legacy_rules(app, knobs, sim_cfg)
    alerts = _fire_legacy_rules(signal, world, knobs, sim_cfg, rules)
    _annotate_truth(alerts, canvas.cause, issues, cfg)
    records = _operations_data(alerts, issues, app, sim_cfg)

    values = np.stack(
        [to_physical(_source_series(signal, world, 0, m, sim_cfg), m, sim_cfg) for m in range(N_METRICS)],
        axis=1,
    ).astype(np.float32)
    return AppSimulation(
        app=app,
        values=values,
        alerts=alerts,
        issues=issues,
        benign=benign,
        records=records,
        maintenance=world.maintenance,
        rules=rules,
        knobs=knobs,
    )


# ------------------------------------------------------------------- calibration
@dataclass(frozen=True)
class SimulatedStats:
    alerts_per_day: float
    actionable_pct: float
    incidents_per_month: float
    avg_warning_min: float
    spike_noise_per_day: float
    other_noise_per_day: float
    actionable_per_day: float
    minor_actionable_per_day: float


def legacy_lead_times(alerts: pd.DataFrame, issues: pd.DataFrame, cfg: EvaluationConfig) -> np.ndarray:
    """Minutes between the first legacy alert in a major's window and impact start."""
    majors = issues[issues["kind"] == "major"]
    first = first_in_window(
        np.sort(alerts["minute"].to_numpy()),
        majors["precursor_start"].to_numpy(),
        majors["start"].to_numpy() + cfg.page_deadline_min,
    )
    return majors["start"].to_numpy() - first


def measure(sim: AppSimulation, cfg: EvaluationConfig) -> SimulatedStats:
    alerts = sim.alerts
    noise = alerts[~alerts["actionable"]]
    issue_kind = sim.issues["kind"].to_numpy()
    actionable = alerts[alerts["actionable"]]
    minor_related = issue_kind[actionable["issue_id"].to_numpy()] == "minor"
    leads = legacy_lead_times(alerts, sim.issues, cfg)
    return SimulatedStats(
        alerts_per_day=len(alerts) / SIM_DAYS,
        actionable_pct=100 * float(alerts["actionable"].mean()),
        incidents_per_month=float((issue_kind == "major").sum()) / SIM_MONTHS,
        avg_warning_min=float(np.nanmean(leads)) if np.isfinite(leads).any() else 0.0,
        spike_noise_per_day=float((noise["cause"] == Cause.SPIKE).sum()) / SIM_DAYS,
        other_noise_per_day=float((noise["cause"] != Cause.SPIKE).sum()) / SIM_DAYS,
        actionable_per_day=len(actionable) / SIM_DAYS,
        minor_actionable_per_day=float(minor_related.sum()) / SIM_DAYS,
    )


def _flapping_per_day(world: _World, warn_margin: float, copies: int, cfg: SimulationConfig) -> float:
    """Expected warn-rule firings/day on the event-free world (copy 0 scaled by copies)."""
    threshold = _thresholds(warn_margin, cfg)[WARN]
    edges = sum(len(rising_edges(_source_series(world.base, world, 0, m, cfg) > threshold)) for m in range(N_METRICS))
    return copies * edges / SIM_DAYS


def _solve_warn_margin(world: _World, app: AppProfile, cfg: SimulationConfig) -> float:
    """Bisection: place the warn threshold so normal-peak flapping gives its share of noise."""
    noise_target = app.alerts_per_day * (1 - app.actionable_share)
    target = cfg.flapping_share_of_noise * noise_target
    copies = cfg.copies_per_rule[app.name]
    low, high = cfg.warn_margin_bounds  # firing rate falls as the threshold rises
    if _flapping_per_day(world, low, copies, cfg) < target:
        log.warning("app %s: max flapping below target; spikes will fill the gap", app.name)
        return low
    for _ in range(cfg.bisection_iter):
        middle = (low + high) / 2
        if _flapping_per_day(world, middle, copies, cfg) > target:
            low = middle
        else:
            high = middle
    return (low + high) / 2


def _bounded(factor: float, cfg: SimulationConfig) -> float:
    if not np.isfinite(factor) or factor <= 0:
        return cfg.calibration_max_step
    return float(np.clip(factor, 1 / cfg.calibration_max_step, cfg.calibration_max_step))


def _next_knobs(knobs: Knobs, stats: SimulatedStats, app: AppProfile, cfg: SimulationConfig) -> Knobs:
    noise_target = app.alerts_per_day * (1 - app.actionable_share)
    actionable_target = app.alerts_per_day * app.actionable_share
    spike_target = noise_target - stats.other_noise_per_day
    spike_factor = spike_target / stats.spike_noise_per_day if stats.spike_noise_per_day else 1.0
    minor_gap = actionable_target - stats.actionable_per_day
    minor_factor = 1 + minor_gap / stats.minor_actionable_per_day if stats.minor_actionable_per_day else 1.0
    warning_factor = app.avg_warning_min / stats.avg_warning_min if stats.avg_warning_min > 0 else np.inf
    return replace(
        knobs,
        spikes_per_day=knobs.spikes_per_day * _bounded(spike_factor, cfg),
        minors_per_day=knobs.minors_per_day * _bounded(minor_factor, cfg),
        ramp_mean_min=knobs.ramp_mean_min * _bounded(warning_factor, cfg),
    )


def _relative_errors(stats: SimulatedStats, app: AppProfile) -> dict[str, float]:
    return {
        "alerts_per_day": stats.alerts_per_day / app.alerts_per_day - 1,
        "actionable_pct": stats.actionable_pct / app.actionable_pct - 1,
        "avg_warning_min": stats.avg_warning_min / app.avg_warning_min - 1,
    }


def _initial_knobs(app: AppProfile, warn_margin: float, cfg: SimulationConfig) -> Knobs:
    copies = cfg.copies_per_rule[app.name]
    noise_target = app.alerts_per_day * (1 - app.actionable_share)
    return Knobs(
        warn_margin=warn_margin,
        spikes_per_day=noise_target * (1 - cfg.flapping_share_of_noise) / copies,
        minors_per_day=app.alerts_per_day * app.actionable_share / (2.5 * copies),
        ramp_mean_min=1.5 * app.avg_warning_min,
    )


def calibrate_app(app: AppProfile, cfg: OmenConfig) -> tuple[AppSimulation, SimulatedStats, int]:
    """Iterate generator knobs until the simulated app reproduces its table row."""
    sim_cfg = cfg.simulation
    world = _build_world(app, sim_cfg)
    knobs = _initial_knobs(app, _solve_warn_margin(world, app, sim_cfg), sim_cfg)
    for iteration in range(1, sim_cfg.calibration_max_iter + 1):
        sim = _simulate(app, world, knobs, cfg)
        stats = measure(sim, cfg.evaluation)
        errors = _relative_errors(stats, app)
        if max(abs(e) for e in errors.values()) <= sim_cfg.calibration_tolerance:
            return sim, stats, iteration
        knobs = _next_knobs(knobs, stats, app, sim_cfg)
    log.warning("app %s: calibration stopped at max iterations, errors %s", app.name, errors)
    return sim, stats, sim_cfg.calibration_max_iter


def calibration_table(stats: dict[str, SimulatedStats], apps: list[AppProfile]) -> pd.DataFrame:
    rows = []
    for app in apps:
        simulated = stats[app.name]
        for field_name in ("alerts_per_day", "actionable_pct", "incidents_per_month", "avg_warning_min"):
            target = getattr(app, "major_incidents_per_month" if field_name == "incidents_per_month" else field_name)
            value = getattr(simulated, field_name)
            rows.append(
                {
                    "app": app.name,
                    "measure": field_name,
                    "target": target,
                    "simulated": round(value, 2),
                    "error_pct": round(100 * (value / target - 1), 1),
                }
            )
    return pd.DataFrame(rows)


def simulate_portfolio(apps: list[AppProfile], cfg: OmenConfig) -> tuple[dict[str, AppSimulation], pd.DataFrame]:
    sims: dict[str, AppSimulation] = {}
    stats: dict[str, SimulatedStats] = {}
    for app in apps:
        sim, app_stats, iterations = calibrate_app(app, cfg)
        sims[app.name], stats[app.name] = sim, app_stats
        log.info(
            "simulated app %s in %d iterations: %.0f alerts/day (target %.0f), "
            "%.1f%% actionable (%.0f), %.2f majors/month (%.0f), warning %.1f min (%.0f)",
            app.name,
            iterations,
            app_stats.alerts_per_day,
            app.alerts_per_day,
            app_stats.actionable_pct,
            app.actionable_pct,
            app_stats.incidents_per_month,
            app.major_incidents_per_month,
            app_stats.avg_warning_min,
            app.avg_warning_min,
        )
    return sims, calibration_table(stats, apps)
