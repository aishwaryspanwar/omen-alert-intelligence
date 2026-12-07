"""T3 / T6: the Omen alerting engine (vendor-neutral, layered, explainable).

Pipeline for one application:
  1. data quality   stale readings become missing; gaps raise "data missing" directly
                    (never grouped away or held), and corroboration fails open
  2. detectors      seasonal z + persistence (P2), corroborated / extreme (P1),
                    early-warning trend (P1 on High-criticality apps, else P2),
                    joint early notice: 2+ metrics mildly elevated together (P2)
  3. legacy rules   routed by the scorecard policy; protected rules keep their tier;
                    cold-start metrics fall back to legacy static thresholds
  4. watchdog       if Omen stops heartbeating, deduped legacy rules take over
  5. maintenance    holds tickets on declared metrics, never pages, never protected rules
  6. grouping       one notification per problem, plus at most one escalation when it
                    worsens; pages group app-wide (one incident, one page), tickets by symptom;
                    rule copies (intentional duplicates) merge into the same problem
"""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
import pandas as pd

from omen.config import METRICS, EngineParams, EngineSettings, Severity
from omen.detectors import (
    SeasonalBaseline,
    Trend,
    early_warning_condition,
    joint_condition,
    page_condition,
    persistent,
    robust_trend,
)
from omen.intervals import interval_mask, runs
from omen.policy import RulePolicy

OMEN, LEGACY, WATCHDOG, DATA_QUALITY = "omen", "legacy", "watchdog", "data-quality"
MULTI_METRIC = -1
SIGNAL_COLUMNS = ["start", "end", "severity", "detector", "metric", "protected", "origin"]


@dataclass(frozen=True)
class Telemetry:
    """Inputs for one application over a contiguous range of minutes."""

    values: np.ndarray  # [minute, metric] physical units, NaN = no reading
    start_minute: int = 0  # absolute simulated minute of row 0
    maintenance: np.ndarray | None = None  # [minute] planned-maintenance calendar
    lag_minutes: np.ndarray | None = None  # [minute, metric] delivery delay of each reading
    heartbeat: np.ndarray | None = None  # [minute] True while Omen itself is alive

    @property
    def n_minutes(self) -> int:
        return len(self.values)


@dataclass(frozen=True)
class Prepared:
    """Parameter-independent work, computed once and reused across a tuning grid."""

    telemetry: Telemetry
    z: np.ndarray
    missing: np.ndarray
    legacy: pd.DataFrame  # minute relative to telemetry start, family, metric
    legacy_signals: pd.DataFrame  # legacy alerts routed to P1/P2 by policy
    dashboard: pd.DataFrame  # legacy alerts routed to P3: visible, never notify
    settings: EngineSettings
    _trends: dict[int, Trend] = field(default_factory=dict)

    def trend(self, half_window: int) -> Trend:
        if half_window not in self._trends:
            self._trends[half_window] = robust_trend(self.z, half_window, self.settings)
        return self._trends[half_window]


@dataclass(frozen=True)
class EngineResult:
    signals: pd.DataFrame  # detector firings that can notify (held tickets end up as P3)
    notifications: pd.DataFrame  # what reaches a human: opens, escalations, degraded notices
    dashboard: pd.DataFrame  # superseded legacy rules, kept visible at P3


class OmenEngine:
    def __init__(
        self,
        baseline: SeasonalBaseline,
        policy: RulePolicy,
        high_criticality: bool,
        settings: EngineSettings,
        maintenance_metrics: tuple[str, ...],
    ) -> None:
        self.baseline = baseline
        self.policy = policy
        self.high_criticality = high_criticality
        self.settings = settings
        self.maintenance_metrics = frozenset(METRICS.index(name) for name in maintenance_metrics)

    # ------------------------------------------------------------------ prepare
    def prepare(self, telemetry: Telemetry, legacy_alerts: pd.DataFrame) -> Prepared:
        values = telemetry.values.astype(float)
        if telemetry.lag_minutes is not None:
            values = np.where(telemetry.lag_minutes > self.settings.stale_after_min, np.nan, values)
        missing = np.isnan(values)
        minutes = telemetry.start_minute + np.arange(telemetry.n_minutes)
        z = self.baseline.zscores(values, minutes)
        in_range = (legacy_alerts["minute"] >= telemetry.start_minute) & (
            legacy_alerts["minute"] < telemetry.start_minute + telemetry.n_minutes
        )
        legacy = legacy_alerts.loc[in_range, ["minute", "family", "metric"]].copy()
        legacy["minute"] -= telemetry.start_minute
        routed = self.legacy_signals(legacy)
        dashboard = routed["severity"] == Severity.P3  # split once: never notifies, so off the hot path
        return Prepared(telemetry, z, missing, legacy, routed[~dashboard], routed[dashboard], self.settings)

    # ------------------------------------------------------------------- detect
    def detect(self, prepared: Prepared, params: EngineParams) -> pd.DataFrame:
        settings = self.settings
        z, missing = prepared.z, prepared.missing
        with np.errstate(invalid="ignore"):
            abnormal = persistent(z >= params.z_ticket, params.persist_minutes, settings.persist_fraction)
        page = page_condition(z, missing, params, settings)
        gap = persistent(missing, settings.gap_minutes, 1.0)
        ew_severity = Severity.P1 if self.high_criticality else Severity.P2
        frames = [
            _mask_signals(page, Severity.P1, "corroborated"),
            _mask_signals(
                early_warning_condition(prepared.trend(params.ew_half_window_min), params, settings),
                ew_severity,
                "early-warning",
            ),
            _mask_signals(joint_condition(z, params, settings), Severity.P2, "early-notice"),
            _mask_signals(gap.all(axis=1), Severity.P1, "telemetry-loss", origin=DATA_QUALITY),
        ]
        for metric, name in enumerate(METRICS):
            frames.append(_mask_signals(abnormal[:, metric], Severity.P2, f"seasonal:{name}", metric))
            frames.append(
                _mask_signals(gap[:, metric], Severity.P2, f"data-missing:{name}", metric, origin=DATA_QUALITY)
            )
        frames.append(prepared.legacy_signals)
        return pd.concat(frames, ignore_index=True)

    def legacy_signals(self, legacy: pd.DataFrame, fallback: bool = False) -> pd.DataFrame:
        """Route legacy alerts by policy; cold-start metrics and fallback keep legacy tiers."""
        policy = self.policy
        families = legacy["family"].astype(str)
        metrics = legacy["metric"].to_numpy(dtype=np.int64)
        not_ready = ~self.baseline.ready[metrics]
        routed = families.map(policy.tier).to_numpy(dtype=np.int64)
        original = families.map(policy.legacy_severity).to_numpy(dtype=np.int64)
        severity = np.where(not_ready | fallback, original, routed)
        return pd.DataFrame(
            {
                "start": legacy["minute"].to_numpy(),
                "end": legacy["minute"].to_numpy() + 1,
                "severity": severity,
                "detector": "rule:" + families.to_numpy(dtype=object),
                "metric": metrics,
                "protected": families.isin(policy.protected).to_numpy(),
                "origin": WATCHDOG if fallback else LEGACY,
            }
        )

    # ------------------------------------------------------------------ safety
    def apply_watchdog(self, signals: pd.DataFrame, prepared: Prepared) -> tuple[pd.DataFrame, pd.DataFrame]:
        """Omen outage: drop what Omen could not compute, replay deduped legacy rules.

        Returns the adjusted signals and the "degraded" notices sent to the SRE owner.
        """
        heartbeat = prepared.telemetry.heartbeat
        notices = _empty_notifications()
        if heartbeat is None or heartbeat.all():
            return signals, notices
        dead_starts, dead_ends = runs(~heartbeat)
        native = signals["origin"] != LEGACY
        keep = np.ones(len(signals), dtype=bool)
        start = signals["start"].to_numpy().copy()
        replays, notice_rows = [], []
        for dead_start, dead_end in zip(dead_starts, dead_ends, strict=True):
            inside = (start >= dead_start) & (start < dead_end)
            survives_outage = signals["end"].to_numpy() > dead_end
            start[native & inside & survives_outage] = dead_end  # conditions still true on restart
            keep &= ~(native & inside & ~survives_outage)
            detected = dead_start + self.settings.watchdog_timeout_min
            if dead_end <= detected:
                continue
            notice_rows.append(
                _notification_row(detected, Severity.P2, "degraded", -1, "watchdog: omen heartbeat lost")
            )
            buffered = prepared.legacy[
                (prepared.legacy["minute"] >= dead_start) & (prepared.legacy["minute"] < dead_end)
            ]
            replay = self.legacy_signals(buffered, fallback=True)
            replay["start"] = np.maximum(replay["start"], detected)
            replay["end"] = replay["start"] + 1
            replays.append(replay)
            keep &= ~((signals["origin"] == LEGACY).to_numpy() & inside)  # superseded by the replay
        adjusted = signals.assign(start=start)[keep]
        if notice_rows:
            notices = pd.DataFrame(notice_rows)
        return pd.concat([adjusted, *replays], ignore_index=True), notices

    def apply_maintenance(self, signals: pd.DataFrame, prepared: Prepared) -> pd.DataFrame:
        """Hold P2 tickets (declared metrics, or multi-metric) during planned work.

        A held ticket is released at the window end (plus grace) or after the maximum
        hold, whichever is first, if its anomaly is still active; otherwise it drops to
        P3 (dashboard). Pages, protected rules and data-quality alerts are never touched.
        """
        calendar = prepared.telemetry.maintenance
        if calendar is None or not calendar.any():
            return signals
        start = signals["start"].to_numpy()
        lookup = np.minimum(start, len(calendar) - 1)  # a signal may start at the very end
        held = (
            (signals["severity"].to_numpy() == Severity.P2)
            & ~signals["protected"].to_numpy()
            & (signals["origin"] != DATA_QUALITY).to_numpy()
            & signals["metric"].isin(self.maintenance_metrics | {MULTI_METRIC}).to_numpy()
            & calendar[lookup]
        )
        window_end = _next_free_minute(calendar)[lookup] + self.settings.maintenance_grace_min
        release = np.minimum(window_end, start + self.settings.maintenance_max_hold_min)
        still_active = _detector_active_at(signals, held, release, len(calendar))
        new_start = np.where(held & still_active, release, start)
        new_severity = np.where(held & ~still_active, Severity.P3, signals["severity"].to_numpy())
        return signals.assign(start=new_start, severity=new_severity)

    # ------------------------------------------------------------------- notify
    def group(self, signals: pd.DataFrame, start_minute: int) -> pd.DataFrame:
        """One notification per problem, plus at most one escalation when it gets worse.

        Safety exception: the first page in a problem is always delivered, even if a
        ticket-level escalation was already spent. Pages group app-wide: an incident that
        trips several page rules is one problem, so it pages once (plus one escalation).
        Tickets group by symptom (same metric, or a multi-metric problem), so an unrelated
        real issue is not masked by an open noisy ticket.
        """
        groupable = (signals["severity"] <= Severity.P2) & (signals["origin"] != DATA_QUALITY)
        active = signals[groupable].sort_values(["start", "severity"], kind="stable")
        gap, max_length = self.settings.group_gap_min, self.settings.max_problem_min
        open_problems: list[_Problem] = []
        rows = []
        for start, end, severity, metric, detector, urgency in zip(
            active["start"].to_numpy(),
            active["end"].to_numpy(),
            active["severity"].to_numpy(),
            active["metric"].to_numpy(),
            active["detector"].to_numpy(),
            _urgency(active["severity"].to_numpy(), active["metric"].to_numpy()),
            strict=True,
        ):
            open_problems = [p for p in open_problems if start <= p.last_end + gap and start - p.opened <= max_length]
            problem = _find_problem(open_problems, metric, is_page=severity == Severity.P1)
            if problem is None:
                problem = _Problem(ident=len(rows), opened=start, last_end=end, urgency=urgency)
                open_problems.append(problem)
                rows.append(_notification_row(start, severity, "open", problem.ident, detector))
            elif urgency > problem.urgency and (not problem.escalated or problem.first_page(urgency)):
                problem.urgency, problem.escalated = urgency, True
                rows.append(_notification_row(start, severity, "escalation", problem.ident, detector))
            problem.absorb(end, metric)
        notifications = pd.DataFrame(rows) if rows else _empty_notifications()
        notifications["minute"] = notifications["minute"].astype(np.int64) + start_minute
        return notifications

    def run(self, prepared: Prepared, params: EngineParams) -> EngineResult:
        signals = self.detect(prepared, params)
        signals, notices = self.apply_watchdog(signals, prepared)
        signals = self.apply_maintenance(signals, prepared)
        notifications = self.group(signals, prepared.telemetry.start_minute)
        direct = pd.concat([notices, _data_quality_notices(signals)], ignore_index=True)
        if len(direct):
            direct["minute"] = direct["minute"].astype(np.int64) + prepared.telemetry.start_minute
            notifications = pd.concat([notifications, direct], ignore_index=True)
        notifications = notifications.sort_values("minute", kind="stable").reset_index(drop=True)
        return EngineResult(signals=signals, notifications=notifications, dashboard=prepared.dashboard)


# ----------------------------------------------------------------------- helpers
@dataclass
class _Problem:
    """An open group of related signals that has already notified someone."""

    ident: int
    opened: int
    last_end: int
    urgency: int
    escalated: bool = False
    metrics: set[int] = field(default_factory=set)

    @property
    def paged(self) -> bool:
        return self.urgency >= PAGE_URGENCY

    def first_page(self, urgency: int) -> bool:
        return urgency >= PAGE_URGENCY and not self.paged

    def shares_symptom(self, metric: int) -> bool:
        return metric == MULTI_METRIC or MULTI_METRIC in self.metrics or metric in self.metrics

    def absorb(self, end: int, metric: int) -> None:
        self.last_end = max(self.last_end, end)
        self.metrics.add(metric)


def _find_problem(open_problems: list[_Problem], metric: int, is_page: bool) -> _Problem | None:
    """Pages join any open problem (one already paging first); tickets need a shared symptom."""
    newest_first = list(reversed(open_problems))
    if is_page:
        return next((p for p in newest_first if p.paged), newest_first[0] if newest_first else None)
    return next((p for p in newest_first if p.shares_symptom(metric)), None)


PAGE_URGENCY = 2


def _urgency(severity: np.ndarray, metric: np.ndarray) -> np.ndarray:
    """How bad a signal is: a problem 'worsens' when a more urgent signal joins it.

    0 single-metric ticket < 1 multi-metric ticket (the problem is spreading)
    < 2 single-source page < 3 page corroborated across metrics.
    """
    multi = (metric == MULTI_METRIC).astype(np.int64)
    return np.where(severity == Severity.P1, PAGE_URGENCY + multi, multi)


def _detector_active_at(signals: pd.DataFrame, held: np.ndarray, release: np.ndarray, n: int) -> np.ndarray:
    """Is the held signal's detector still firing at its release minute?

    Judged per detector, not per fragment: an anomaly hovering at the threshold breaks
    into short runs, and each run alone would wrongly look over before its release.
    """
    active = np.zeros(len(signals), dtype=bool)
    detectors = signals["detector"].to_numpy()
    starts, ends = signals["start"].to_numpy(), signals["end"].to_numpy()
    for detector in np.unique(detectors[held]):
        same = detectors == detector
        firing = interval_mask(n, starts[same], ends[same])
        rows = held & same
        active[rows] = firing[np.minimum(release[rows], n - 1)]
    return active


def _data_quality_notices(signals: pd.DataFrame) -> pd.DataFrame:
    """Missing telemetry is announced directly: never grouped away, never held."""
    gaps = signals[signals["origin"] == DATA_QUALITY]
    rows = [
        _notification_row(start, severity, "data-missing", -1, detector)
        for start, severity, detector in zip(gaps["start"], gaps["severity"], gaps["detector"], strict=True)
    ]
    return pd.DataFrame(rows) if rows else _empty_notifications()


def _mask_signals(
    mask: np.ndarray, severity: Severity, detector: str, metric: int = MULTI_METRIC, origin: str = OMEN
) -> pd.DataFrame:
    starts, ends = runs(mask)
    return pd.DataFrame(
        {
            "start": starts,
            "end": ends,
            "severity": int(severity),
            "detector": detector,
            "metric": metric,
            "protected": False,
            "origin": origin,
        },
        columns=SIGNAL_COLUMNS,
    )


def _next_free_minute(calendar: np.ndarray) -> np.ndarray:
    """For each minute, the first minute at or after it that is outside maintenance."""
    n = len(calendar)
    free_index = np.where(~calendar, np.arange(n), n)
    return np.minimum.accumulate(free_index[::-1])[::-1]


def _notification_row(minute: int, severity: int, kind: str, problem: int, detector: str) -> dict:
    return {
        "minute": int(minute),
        "severity": int(severity),
        "kind": kind,
        "problem": int(problem),
        "detector": detector,
    }


def _empty_notifications() -> pd.DataFrame:
    return pd.DataFrame(
        {
            "minute": pd.Series(dtype=np.int64),
            "severity": pd.Series(dtype=np.int64),
            "kind": pd.Series(dtype=object),
            "problem": pd.Series(dtype=np.int64),
            "detector": pd.Series(dtype=object),
        }
    )
