"""Single source of truth for every constant, threshold and tunable in Omen.

Values marked "assumption" are not given by the brief; they are documented in
README.md (Assumptions) and can be changed here without touching any logic.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import IntEnum
from pathlib import Path

PROJECT_NAME = "Omen"
TAGLINE = "Omen: fewer alerts, earlier warnings, zero missed incidents."
REALISTIC_EXPECTATION = (
    "Realistic expectation: these simulated results are an upper bound (simulated noise is cleaner "
    "than real noise); the target for the real pilot is a 40-70% reduction in non-actionable alerts."
)
SEED = 7

# --------------------------------------------------------------------------- paths
PROJECT_ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = PROJECT_ROOT / "data"
RESULTS_DIR = PROJECT_ROOT / "results"
APP_TABLE_PATH = DATA_DIR / "app_table.csv"
PILOT_PLAN_PATH = PROJECT_ROOT / "PILOT_PLAN.md"

# ---------------------------------------------------------------------------- time
MINUTES_PER_HOUR = 60
HOURS_PER_DAY = 24
MINUTES_PER_DAY = MINUTES_PER_HOUR * HOURS_PER_DAY
DAYS_PER_WEEK = 7
WEEKEND_DAYS = (5, 6)  # simulated day 0 is a Monday
DAYS_PER_MONTH = 30  # the brief's downtime formula uses 43,200 min = 30 days
MINUTES_PER_MONTH = DAYS_PER_MONTH * MINUTES_PER_DAY
SIM_MONTHS = 12
SIM_DAYS = SIM_MONTHS * DAYS_PER_MONTH
SIM_MINUTES = SIM_DAYS * MINUTES_PER_DAY
TRAIN_MONTHS = 10
PILOT_WEEKS = 8
PILOT_DAYS = PILOT_WEEKS * DAYS_PER_WEEK

METRICS = ("cpu", "latency", "error_rate")
N_METRICS = len(METRICS)

# ---------------------------------------------------------------------- objectives
NON_ACTIONABLE_REDUCTION_TARGET = 0.40  # O1
MAX_PILOT_APPS = 2  # O4


class Severity(IntEnum):
    """Notification tiers. Lower value = more urgent."""

    P1 = 1  # page a human now
    P2 = 2  # ticket, worked in hours
    P3 = 3  # dashboard only, never interrupts anyone


CRITICALITY_SCORE = {"High": 1.0, "Medium": 0.5, "Low": 0.0}


@dataclass(frozen=True)
class Period:
    """Half-open range of simulated minutes [start, end)."""

    name: str
    start: int
    end: int

    @property
    def days(self) -> float:
        return (self.end - self.start) / MINUTES_PER_DAY

    def contains(self, minutes):
        return (minutes >= self.start) & (minutes < self.end)


TRAIN_PERIOD = Period("train (months 1-10)", 0, TRAIN_MONTHS * MINUTES_PER_MONTH)
TEST_PERIOD = Period("pilot test (last 8 weeks)", SIM_MINUTES - PILOT_DAYS * MINUTES_PER_DAY, SIM_MINUTES)


# ------------------------------------------------------------------ pilot selection
@dataclass(frozen=True)
class PilotSelectionConfig:
    """Weights (points out of 100) for ranking pilot candidates; see README for why."""

    weights: dict[str, float] = field(
        default_factory=lambda: {
            "noise_volume": 35.0,
            "criticality": 25.0,
            "downtime": 15.0,
            "testability": 15.0,
            "warning_gap": 10.0,
        }
    )
    sensitivity_step: float = 10.0
    min_stable_share: float = 0.8  # pick counts as robust if stable in >= 80% of shifts


# ------------------------------------------------------------------------ simulator
@dataclass(frozen=True)
class MetricUnits:
    """Maps the simulator's normalised units (noise sd = 1) to physical units."""

    offset: float
    scale: float
    lower: float
    upper: float


@dataclass(frozen=True)
class SimulationConfig:
    """Shape of the simulated world. All values are assumptions (simulated data)."""

    units: tuple[MetricUnits, ...] = (
        MetricUnits(offset=30.0, scale=3.0, lower=0.0, upper=100.0),  # cpu %
        MetricUnits(offset=180.0, scale=20.0, lower=1.0, upper=1e6),  # latency ms
        MetricUnits(offset=0.8, scale=0.08, lower=0.0, upper=100.0),  # error rate %
    )
    # daily seasonality: smooth load curve, trough 03:00, peak 15:00
    trough_hour: float = 3.0
    weekday_amplitude: float = 4.0
    weekend_amplitude_factor: float = 0.8
    noise_ar_coef: float = 0.6
    noise_kernel_len: int = 25
    source_noise_sd: float = 0.15  # per monitoring source, so rule copies differ slightly
    max_copy_lag_min: int = 2

    # legacy static rules
    # warn = seasonal weekday peak + margin: still below the typical observed daily maximum
    # (peak + noise), so it flaps around busy hours; calibrated per app within these bounds
    warn_margin_bounds: tuple[float, float] = (-1.5, 3.0)
    crit_margin: float = 9.5  # crit = seasonal weekday peak + margin
    copies_per_rule: dict[str, int] = field(default_factory=lambda: {"A": 3, "B": 2, "C": 4, "D": 2, "E": 3, "F": 2})
    flapping_share_of_noise: float = 0.45

    # transient spikes (noise)
    spike_duration_min: tuple[int, int] = (1, 3)
    spike_magnitude: tuple[float, float] = (3.0, 5.5)

    # benign sustained events: deploys and batch jobs (noise)
    benign_per_day: float = 1.5
    benign_scheduled_share: float = 0.6
    benign_duration_min: tuple[int, int] = (20, 90)
    benign_magnitude: tuple[float, float] = (2.5, 4.5)
    benign_second_metric_prob: float = 0.6
    benign_onset_min: int = 5

    # minor actionable issues
    minor_duration_min: tuple[int, int] = (15, 90)
    minor_magnitude: tuple[float, float] = (5.0, 9.0)
    minor_second_metric_prob: float = 0.3
    minor_onset_min: int = 3

    # major incidents with a precursor ramp
    major_severity: tuple[float, float] = (16.0, 24.0)
    major_metric_spread: tuple[float, float] = (0.9, 1.0)  # per-metric share of severity
    major_duration_min: tuple[int, int] = (30, 150)
    major_ramp_fraction: tuple[float, float] = (0.35, 0.6)
    major_ramp_spread: tuple[float, float] = (0.5, 1.5)  # x calibrated mean ramp length
    major_cpu_prob: float = 0.5
    major_decay_min: int = 10
    min_gap_between_majors_min: int = 360

    # maintenance calendar: (weekdays, start hour, end hour); declares expected symptoms
    maintenance_windows: tuple[tuple[tuple[int, ...], float, float], ...] = (
        ((0, 1, 2, 3, 4, 5, 6), 2.0, 3.0),  # nightly batch window
        ((1, 3), 10.0, 11.5),  # Tue/Thu deploy window
    )
    maintenance_metrics: tuple[str, ...] = ("cpu", "latency")

    # operations data quality (simulated imperfection)
    minor_record_prob: float = 0.9
    record_jitter_min: int = 2
    rating_prob: float = 0.3
    rated_useful_prob_actionable: float = 0.85
    rated_useful_prob_noise: float = 0.04

    # calibration loop
    calibration_max_iter: int = 12
    calibration_tolerance: float = 0.03
    calibration_max_step: float = 2.0
    bisection_iter: int = 18


# ------------------------------------------------------------------------ evaluation
@dataclass(frozen=True)
class EvaluationConfig:
    """Hard constraints (checked first) and windows used to judge any alert stream."""

    page_deadline_min: int = 10  # majors must be paged within 10 min of impact start
    actionable_grace_min: int = 15  # alerts shortly after an issue ends still relate to it
    minor_notify_grace_min: int = 5
    min_major_page_rate: float = 1.0
    min_minor_recall: float = 0.95
    # guard band used only while tuning: 8 test weeks hold ~20-40 minor issues, so one miss
    # moves recall by 2.5-5 points; a setting must clear the floor with room to spare
    tuning_recall_margin: float = 0.02
    max_false_pages_per_day: float = 0.5
    # settings within this many extra non-actionable notifications/day of the quietest
    # feasible one count as tied; ties go to the most useful warning
    tie_break_noise_per_day: float = 0.5
    # placebo windows: the same warning window 1, 2 and 3 days earlier, when nothing was wrong
    placebo_shifts_min: tuple[int, ...] = (1440, 2880, 4320)


# ------------------------------------------------------------------------ classifier
@dataclass(frozen=True)
class ClassifierConfig:
    """Rules for labelling historical alerts useful / duplicate / flapping / transient."""

    duplicate_window_min: int = 5
    flapping_window_min: int = 30
    major_lookback_min: int = 90  # records carry impact start; precursors come earlier
    minor_lookback_min: int = 5
    operator_corroboration_window_min: int = 30
    operator_min_votes: int = 2
    keep_min_useful_share: float = 0.5
    min_label_accuracy: float = 0.8  # checklist bar for T2 label quality
    dominant_share: float = 0.5


# ---------------------------------------------------------------------------- engine
@dataclass(frozen=True)
class EngineParams:
    """Tunable engine knobs; the evaluation grid searches over these."""

    z_ticket: float = 4.0
    persist_minutes: int = 5
    z_page: float = 6.0
    z_extreme: float = 10.0
    ew_horizon_min: int = 30  # 0 disables the trend early warning
    ew_half_window_min: int = 5
    z_joint: float = 0.0  # joint early notice: 2+ metrics at this z together; 0 disables

    def label(self) -> str:
        return (
            f"z_ticket={self.z_ticket:g} persist={self.persist_minutes}min z_page={self.z_page:g} "
            f"ew_horizon={self.ew_horizon_min}min ew_window={self.ew_half_window_min}min z_joint={self.z_joint:g}"
        )


@dataclass(frozen=True)
class EngineSettings:
    """Fixed engine behaviour (safety rules), not tuned."""

    persist_fraction: float = 0.8
    min_corroborating_metrics: int = 2
    joint_persist_min: int = 5
    ew_rising_windows: int = 3  # consecutive rising half-windows: rejects one-off steps
    ew_rising_windows: int = 3  # consecutive rising half-windows: rejects one-off steps
    ew_slope_min: float = 0.05  # z-units per minute
    ew_z_min: float = 2.0
    ew_min_metrics: int = 2
    ew_persist_min: int = 2
    baseline_min_samples: int = 240  # per (day type, hour) bucket, ~4 weeks of an hour
    baseline_min_ready_share: float = 0.9  # buckets that may be filled from neighbouring hours
    baseline_excludes_maintenance: bool = True  # planned work must not define "normal"
    mad_to_sd: float = 1.4826
    min_scale_fraction: float = 1e-3  # guards zero MAD on flat metrics
    gap_minutes: int = 3  # telemetry missing this long -> "data missing" ticket
    stale_after_min: int = 3  # readings delayed more than this are treated as missing
    group_gap_min: int = 30
    max_problem_min: int = 120
    maintenance_grace_min: int = 10
    maintenance_max_hold_min: int = 20  # planned work explains a blip, not a sustained deviation
    watchdog_timeout_min: int = 2


@dataclass(frozen=True)
class TuningGrid:
    z_ticket: tuple[float, ...] = (3.0, 4.0, 5.0)
    persist_minutes: tuple[int, ...] = (3, 5, 10)
    z_page: tuple[float, ...] = (5.0, 6.0, 8.0)
    ew_horizon_min: tuple[int, ...] = (0, 40)
    ew_half_window_min: tuple[int, ...] = (5, 10)
    z_joint: tuple[float, ...] = (0.0, 2.5, 3.0)


# -------------------------------------------------------------------------- feedback
@dataclass(frozen=True)
class FeedbackConfig:
    """Weekly operator-feedback loop; it only ever proposes, humans approve."""

    lookback_weeks: int = 4
    min_ratings: int = 20
    demote_below: float = 0.10
    promote_above: float = 0.50
    model_learning_rate: float = 0.5
    model_iterations: int = 400
    model_l2: float = 1e-3
    model_flap_lookback_min: int = 60


@dataclass(frozen=True)
class ResilienceConfig:
    """Fault-injection scenarios for T6, run on a pilot app's test period."""

    gap_metric: str = "latency"
    gap_hours: float = 3.0
    stale_metric: str = "error_rate"
    stale_lag_min: int = 10
    stale_hours: float = 2.0
    cold_start_days: int = 3
    outage_before_min: int = 60
    outage_after_min: int = 120


@dataclass(frozen=True)
class OmenConfig:
    pilot: PilotSelectionConfig = field(default_factory=PilotSelectionConfig)
    simulation: SimulationConfig = field(default_factory=SimulationConfig)
    evaluation: EvaluationConfig = field(default_factory=EvaluationConfig)
    classifier: ClassifierConfig = field(default_factory=ClassifierConfig)
    engine: EngineSettings = field(default_factory=EngineSettings)
    default_params: EngineParams = field(default_factory=EngineParams)
    grid: TuningGrid = field(default_factory=TuningGrid)
    feedback: FeedbackConfig = field(default_factory=FeedbackConfig)
    resilience: ResilienceConfig = field(default_factory=ResilienceConfig)
