"""T4 / O1-O3: score alert streams against ground truth, tune, then shadow-test.

One scoring function judges legacy alerts and Omen notifications identically:
  actionable   notification inside an issue window [precursor start, end + grace)
  major paged  a P1 inside [precursor start, impact start + 10 min)
  minor seen   any P1/P2 inside [start, end + grace), or it overlaps a paged major
  warning      impact start minus the first notification in the major's window
Tuning runs on months 1-10; hard constraints are checked first, noise is optimised
second, and the earliest warning breaks ties. The last 8 weeks are the shadow test.
"""

from __future__ import annotations

import itertools
from dataclasses import asdict, dataclass, replace

import numpy as np
import pandas as pd

from omen.config import (
    TEST_PERIOD,
    TRAIN_PERIOD,
    EngineParams,
    EvaluationConfig,
    OmenConfig,
    Period,
    Severity,
    TuningGrid,
)
from omen.detectors import SeasonalBaseline
from omen.engine import EngineResult, OmenEngine, Prepared, Telemetry
from omen.intervals import TIE_BREAK, count_in_windows, count_prior_within, first_in_window
from omen.logs import get_logger
from omen.policy import RulePolicy
from omen.simulate import AppSimulation, issue_windows

log = get_logger(__name__)


@dataclass(frozen=True)
class StreamScore:
    days: float
    notifications: int
    non_actionable: int
    pages: int
    false_pages: int
    majors: int
    majors_paged: int
    minors: int
    minors_notified: int
    paged_flags: np.ndarray  # per major in the period
    lead_min: np.ndarray  # per major: warning from the first notification (NaN = none)
    page_lead_min: np.ndarray  # per major: warning from the first page
    useful_lead_min: np.ndarray  # per major: warning from placebo-quiet sources; 0 = none before impact
    pages_per_major: np.ndarray  # per major: P1 notifications between precursor start and end
    placebo_warned: int  # majors whose window, shifted one day earlier, also got a "warning"

    @property
    def warned_before_start(self) -> int:
        return int((self.lead_min > 0).sum())

    @property
    def per_day(self) -> float:
        return self.notifications / self.days

    @property
    def non_actionable_per_day(self) -> float:
        return self.non_actionable / self.days

    @property
    def false_pages_per_day(self) -> float:
        return self.false_pages / self.days

    @property
    def precision(self) -> float:
        return 1 - self.non_actionable / self.notifications if self.notifications else float("nan")

    @property
    def major_page_rate(self) -> float:
        return self.majors_paged / self.majors if self.majors else 1.0

    @property
    def minor_recall(self) -> float:
        return self.minors_notified / self.minors if self.minors else 1.0

    @property
    def median_lead(self) -> float:
        return _nanmedian(self.lead_min)

    @property
    def median_page_lead(self) -> float:
        return _nanmedian(self.page_lead_min)

    @property
    def median_useful_lead(self) -> float:
        return _nanmedian(self.useful_lead_min)

    def leads(self) -> dict[str, np.ndarray]:
        """Per-major warning minutes by kind, for tables and charts."""
        return {
            "first notification": self.lead_min,
            "useful first notification": self.useful_lead_min,
            "first page": self.page_lead_min,
        }

    @property
    def max_pages_per_major(self) -> int:
        return int(self.pages_per_major.max()) if len(self.pages_per_major) else 0


def _nanmedian(values: np.ndarray) -> float:
    return float(np.nanmedian(values)) if np.isfinite(values).any() else float("nan")


def score_stream(
    minutes: np.ndarray,
    severity: np.ndarray,
    sources: np.ndarray,
    issues: pd.DataFrame,
    period: Period,
    cfg: EvaluationConfig,
) -> StreamScore:
    """Score any stream of notifications (minute, severity, source rule/detector) for one app."""
    notifying = severity <= Severity.P2
    order = np.argsort(minutes[notifying], kind="stable")
    all_minutes, all_sources = minutes[notifying][order], sources[notifying][order]
    keep = period.contains(minutes) & notifying
    order = np.argsort(minutes[keep], kind="stable")
    minutes, severity = minutes[keep][order], severity[keep][order]
    pages = minutes[severity == Severity.P1]

    window_starts, window_ends = issue_windows(issues, cfg)
    window_order = np.argsort(window_starts)
    covered = _covered(minutes, window_starts[window_order], window_ends[window_order])
    page_covered = covered[severity == Severity.P1]

    in_period = issues[period.contains(issues["start"])]
    majors = in_period[in_period["kind"] == "major"]
    minors = in_period[in_period["kind"] == "minor"]
    major_open = majors["precursor_start"].to_numpy()
    major_close = majors["start"].to_numpy() + cfg.page_deadline_min
    major_start = majors["start"].to_numpy()
    first_any = first_in_window(minutes, major_open, major_close)
    first_page = first_in_window(pages, major_open, major_close)
    placebo = first_in_window(
        all_minutes, major_open - cfg.placebo_shifts_min[0], major_start - cfg.placebo_shifts_min[0]
    )
    minor_hits = count_in_windows(
        minutes, minors["start"].to_numpy(), minors["end"].to_numpy() + cfg.minor_notify_grace_min
    )
    inside_paged_major = _overlaps_any(
        minors["start"].to_numpy(),
        minors["end"].to_numpy(),
        major_open[np.isfinite(first_page)],
        majors["end"].to_numpy()[np.isfinite(first_page)] + cfg.actionable_grace_min,
    )
    return StreamScore(
        days=period.days,
        notifications=len(minutes),
        non_actionable=int((~covered).sum()),
        pages=len(pages),
        false_pages=int((~page_covered).sum()),
        majors=len(majors),
        majors_paged=int(np.isfinite(first_page).sum()),
        minors=len(minors),
        minors_notified=int(((minor_hits > 0) | inside_paged_major).sum()),
        paged_flags=np.isfinite(first_page),
        lead_min=major_start - first_any,
        page_lead_min=major_start - first_page,
        useful_lead_min=np.clip(
            np.nan_to_num(major_start - _first_useful(all_minutes, all_sources, major_open, major_close, cfg)), 0, None
        ),
        pages_per_major=count_in_windows(pages, major_open, majors["end"].to_numpy()),
        placebo_warned=int(np.isfinite(placebo).sum()),
    )


def _first_useful(
    minutes: np.ndarray, sources: np.ndarray, opens: np.ndarray, closes: np.ndarray, cfg: EvaluationConfig
) -> np.ndarray:
    """First notification in each window from a source that was quiet in its placebo windows.

    A rule that also fires in the same window 1-3 days earlier, when nothing was wrong,
    gives no information about this incident: its "warning" is chance, so it is skipped.
    """
    first = np.full(len(opens), np.nan)
    for index, (open_, close) in enumerate(zip(opens, closes, strict=True)):
        chatty = set()
        for shift in cfg.placebo_shifts_min:
            lo, hi = np.searchsorted(minutes, [open_ - shift, close - shift])
            chatty.update(sources[lo:hi])
        lo, hi = np.searchsorted(minutes, [open_, close])
        informative = [t for t, src in zip(minutes[lo:hi], sources[lo:hi], strict=True) if src not in chatty]
        if informative:
            first[index] = informative[0]
    return first


def _overlaps_any(starts: np.ndarray, ends: np.ndarray, other_starts: np.ndarray, other_ends: np.ndarray) -> np.ndarray:
    """A minor issue inside a paged major is handled by that major's response."""
    return ((starts[:, None] < other_ends[None, :]) & (ends[:, None] > other_starts[None, :])).any(axis=1)


def _covered(minutes: np.ndarray, starts: np.ndarray, ends: np.ndarray) -> np.ndarray:
    """Whether each minute lies inside any window (windows sorted by start; may overlap)."""
    if len(starts) == 0:
        return np.zeros(len(minutes), dtype=bool)
    reach = np.maximum.accumulate(ends)
    idx = np.searchsorted(starts, minutes, side="right") - 1
    return (idx >= 0) & (minutes < reach[np.maximum(idx, 0)])


def legacy_score(sim: AppSimulation, period: Period, cfg: EvaluationConfig) -> StreamScore:
    """Legacy: every alert notifies someone; crit rules page, warn rules ticket."""
    return _score_alerts(sim.alerts, sim, period, cfg)


def _score_alerts(alerts: pd.DataFrame, sim: AppSimulation, period: Period, cfg: EvaluationConfig) -> StreamScore:
    return score_stream(
        alerts["minute"].to_numpy(),
        alerts["severity"].to_numpy(),
        alerts["family"].astype(str).to_numpy(),
        sim.issues,
        period,
        cfg,
    )


def engine_score(result: EngineResult, sim: AppSimulation, period: Period, cfg: EvaluationConfig) -> StreamScore:
    notes = result.notifications
    return _score_notifications(notes, sim, period, cfg)


def _score_notifications(notes: pd.DataFrame, sim: AppSimulation, period: Period, cfg: EvaluationConfig) -> StreamScore:
    return score_stream(
        notes["minute"].to_numpy(),
        notes["severity"].to_numpy(),
        notes["detector"].astype(str).to_numpy(),
        sim.issues,
        period,
        cfg,
    )


# ----------------------------------------------------------------- engine setup
@dataclass
class AppContext:
    """Everything needed to run Omen on one simulated app."""

    sim: AppSimulation
    engine: OmenEngine
    prepared: Prepared
    legacy_train: StreamScore
    legacy_test: StreamScore


def build_context(sim: AppSimulation, policy: RulePolicy, cfg: OmenConfig) -> AppContext:
    """Learn the baseline on training months only, then prepare the whole year once."""
    minutes = np.arange(len(sim.values))
    train = TRAIN_PERIOD.contains(minutes)
    if cfg.engine.baseline_excludes_maintenance:
        train &= ~sim.maintenance
    baseline = SeasonalBaseline.fit(sim.values[train], minutes[train], cfg.engine)
    engine = OmenEngine(baseline, policy, sim.app.is_high_criticality, cfg.engine, cfg.simulation.maintenance_metrics)
    telemetry = Telemetry(values=sim.values, maintenance=sim.maintenance)
    return AppContext(
        sim=sim,
        engine=engine,
        prepared=engine.prepare(telemetry, sim.alerts),
        legacy_train=legacy_score(sim, TRAIN_PERIOD, cfg.evaluation),
        legacy_test=legacy_score(sim, TEST_PERIOD, cfg.evaluation),
    )


# ----------------------------------------------------------------------- tuning
def grid_params(grid: TuningGrid, z_extreme: float) -> list[EngineParams]:
    return [
        EngineParams(
            z_ticket=zt,
            persist_minutes=n,
            z_page=zp,
            z_extreme=z_extreme,
            ew_horizon_min=ew,
            ew_half_window_min=half,
            z_joint=joint,
        )
        for zt, n, zp, ew, half, joint in itertools.product(
            grid.z_ticket,
            grid.persist_minutes,
            grid.z_page,
            grid.ew_horizon_min,
            grid.ew_half_window_min,
            grid.z_joint,
        )
    ]


def reduction(new: StreamScore, legacy: StreamScore) -> float:
    """O1 as written: share of non-actionable alerts removed versus legacy."""
    return 1 - new.non_actionable / legacy.non_actionable if legacy.non_actionable else 0.0


def _feasible(score: StreamScore, cfg: EvaluationConfig) -> bool:
    """Hard constraints on the training months, with a guard band on minor recall."""
    return (
        score.major_page_rate >= cfg.min_major_page_rate
        and score.minor_recall >= cfg.min_minor_recall + cfg.tuning_recall_margin
        and score.false_pages_per_day <= cfg.max_false_pages_per_day
    )


def tune(contexts: dict[str, AppContext], cfg: OmenConfig) -> tuple[pd.DataFrame, EngineParams]:
    """Grid search on months 1-10: one shared parameter set for all pilot apps."""
    ev = cfg.evaluation
    rows = []
    candidates = grid_params(cfg.grid, cfg.default_params.z_extreme)
    for params in candidates:
        row = asdict(params)
        scores = {}
        for name, ctx in contexts.items():
            score = engine_score(ctx.engine.run(ctx.prepared, params), ctx.sim, TRAIN_PERIOD, ev)
            scores[name] = score
            row[f"{name}_reduction"] = reduction(score, ctx.legacy_train)
            row[f"{name}_nonactionable_per_day"] = score.non_actionable_per_day
            row[f"{name}_minor_recall"] = score.minor_recall
            row[f"{name}_major_page_rate"] = score.major_page_rate
            row[f"{name}_false_pages_per_day"] = score.false_pages_per_day
        row["mean_reduction"] = np.mean([row[f"{n}_reduction"] for n in contexts])
        row["nonactionable_per_day"] = np.mean([s.non_actionable_per_day for s in scores.values()])
        row["min_minor_recall"] = min(s.minor_recall for s in scores.values())
        row["min_major_page_rate"] = min(s.major_page_rate for s in scores.values())
        row["max_false_pages_per_day"] = max(s.false_pages_per_day for s in scores.values())
        row["median_lead_min"] = _pooled_median([s.lead_min for s in scores.values()])
        row["median_page_lead_min"] = _pooled_median([s.page_lead_min for s in scores.values()])
        row["median_useful_lead_min"] = _pooled_median([s.useful_lead_min for s in scores.values()])
        row["feasible"] = all(_feasible(s, ev) for s in scores.values())
        rows.append(row)
    grid = pd.DataFrame(rows)
    chosen_index = _choose(grid, ev)
    grid["chosen"] = grid.index == chosen_index
    chosen = candidates[chosen_index]
    log.info(
        "tuning: %d/%d grid points meet the hard constraints; chosen %s (train reduction %.1f%%)",
        int(grid["feasible"].sum()),
        len(grid),
        chosen.label(),
        100 * grid.loc[chosen_index, "mean_reduction"],
    )
    return grid, chosen


def _pooled_median(leads: list[np.ndarray]) -> float:
    return _nanmedian(np.concatenate(leads))


def _choose(grid: pd.DataFrame, cfg: EvaluationConfig) -> int:
    """Constraints first, then least noise, then most useful warning, then earliest page.

    Points within a small absolute band of the quietest feasible one count as tied: at
    99%+ reduction, half a ticket a day matters less than minutes of real warning.
    """
    feasible = grid[grid["feasible"]]
    if feasible.empty:
        log.warning("no grid point meets every hard constraint; choosing the least-violating one")
        ranked = grid.sort_values(
            ["min_major_page_rate", "min_minor_recall", "max_false_pages_per_day"], ascending=[False, False, True]
        )
        return int(ranked.index[0])
    best = feasible["nonactionable_per_day"].min()
    near_best = feasible[feasible["nonactionable_per_day"] <= best + cfg.tie_break_noise_per_day]
    ranked = near_best.sort_values(
        ["median_useful_lead_min", "median_page_lead_min", "nonactionable_per_day"],
        ascending=[False, False, True],
        kind="stable",
    )
    return int(ranked.index[0])


# ------------------------------------------------------------------ shadow test
def comparison_row(name: str, pilot: bool, new: StreamScore, legacy: StreamScore) -> dict:
    """Legacy vs Omen for one app and period: the numbers O1-O3 are judged on."""
    extra_missed = int((legacy.paged_flags & ~new.paged_flags).sum())
    return {
        "app": name,
        "pilot": pilot,
        "legacy_per_day": legacy.per_day,
        "omen_per_day": new.per_day,
        "legacy_nonactionable_per_day": legacy.non_actionable_per_day,
        "omen_nonactionable_per_day": new.non_actionable_per_day,
        "nonactionable_reduction": reduction(new, legacy),
        "total_reduction": 1 - new.notifications / legacy.notifications if legacy.notifications else 0.0,
        "legacy_precision": legacy.precision,
        "omen_precision": new.precision,
        "legacy_false_pages_per_day": legacy.false_pages_per_day,
        "omen_false_pages_per_day": new.false_pages_per_day,
        "majors": new.majors,
        "legacy_majors_paged": legacy.majors_paged,
        "omen_majors_paged": new.majors_paged,
        "extra_missed_vs_legacy": extra_missed,
        "minors": new.minors,
        "legacy_minor_recall": legacy.minor_recall,
        "omen_minor_recall": new.minor_recall,
        "legacy_median_warning_min": legacy.median_lead,
        "omen_median_warning_min": new.median_lead,
        "legacy_median_page_warning_min": legacy.median_page_lead,
        "omen_median_page_warning_min": new.median_page_lead,
        "legacy_majors_warned_before_start": legacy.warned_before_start,
        "omen_majors_warned_before_start": new.warned_before_start,
        "legacy_placebo_warned": legacy.placebo_warned,
        "omen_placebo_warned": new.placebo_warned,
        "legacy_median_useful_warning_min": legacy.median_useful_lead,
        "omen_median_useful_warning_min": new.median_useful_lead,
        "legacy_majors_useful_warning": int((legacy.useful_lead_min > 0).sum()),
        "omen_majors_useful_warning": int((new.useful_lead_min > 0).sum()),
        "omen_max_pages_per_major": new.max_pages_per_major,
    }


@dataclass(frozen=True)
class ShadowResult:
    table: pd.DataFrame  # one comparison row per app
    results: dict[str, EngineResult]
    scores: dict[str, StreamScore]


def shadow_test(
    contexts: dict[str, AppContext], params: EngineParams, pilots: tuple[str, ...], cfg: OmenConfig
) -> ShadowResult:
    """Run Omen alongside legacy on the last 8 weeks (shadow mode) and compare."""
    rows, results, scores = [], {}, {}
    for name, ctx in contexts.items():
        result = ctx.engine.run(ctx.prepared, params)
        score = engine_score(result, ctx.sim, TEST_PERIOD, cfg.evaluation)
        results[name], scores[name] = result, score
        rows.append(comparison_row(name, name in pilots, score, ctx.legacy_test))
    return ShadowResult(table=pd.DataFrame(rows), results=results, scores=scores)


# --------------------------------------------------------------- staged rollout
def _dedupe_copies(alerts: pd.DataFrame, window: int) -> pd.DataFrame:
    """Stage 1: drop an alert if another copy of the same rule fired within `window` minutes."""
    family = alerts["family"].cat.codes.to_numpy().astype(np.int64)
    keys = alerts["minute"].to_numpy() + TIE_BREAK * alerts["copy"].to_numpy()
    seen = count_prior_within(family, keys, window) > 0
    return alerts[~seen]


def rollout_stages(ctx: AppContext, params: EngineParams, cfg: OmenConfig) -> pd.DataFrame:
    """What each pilot phase buys on the test weeks: one layer added at a time."""
    ev = cfg.evaluation
    deduped = _dedupe_copies(ctx.sim.alerts, cfg.classifier.duplicate_window_min)
    grouped = ctx.engine.group(
        ctx.engine.legacy_signals(ctx.prepared.legacy, fallback=True), ctx.prepared.telemetry.start_minute
    )
    no_early_warning = replace(params, ew_horizon_min=0, z_joint=0.0)
    stages = [
        ("0 legacy as-is", ctx.legacy_test),
        (
            "1 merge duplicate copies",
            _score_alerts(deduped, ctx.sim, TEST_PERIOD, ev),
        ),
        (
            "2 + group into problems",
            _score_notifications(grouped, ctx.sim, TEST_PERIOD, ev),
        ),
        (
            "3 + seasonal thresholds and persistence",
            engine_score(ctx.engine.run(ctx.prepared, no_early_warning), ctx.sim, TEST_PERIOD, ev),
        ),
        (
            "4 + early warning and joint notice (full Omen)",
            engine_score(ctx.engine.run(ctx.prepared, params), ctx.sim, TEST_PERIOD, ev),
        ),
    ]
    return pd.DataFrame(
        [
            {
                "app": ctx.sim.app.name,
                "stage": name,
                "notifications_per_day": score.per_day,
                "nonactionable_per_day": score.non_actionable_per_day,
                "nonactionable_reduction": reduction(score, ctx.legacy_test),
                "false_pages_per_day": score.false_pages_per_day,
                "majors_paged": f"{score.majors_paged}/{score.majors}",
                "minor_recall": score.minor_recall,
                "median_page_lead_min": score.median_page_lead,
                "median_useful_lead_min": score.median_useful_lead,
            }
            for name, score in stages
        ]
    )
