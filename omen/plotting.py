"""Charts for the report. One shared style; every simulated figure says so in its title."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

from omen.classify import Label
from omen.config import METRICS, PROJECT_NAME
from omen.engine import EngineResult
from omen.simulate import AppSimulation

# reference palette (dataviz skill), light mode; categorical slots in fixed order
SERIES = ("#257de0", "#f47230", "#00b894", "#f2a600", "#ee7fac", "#008a17")
OMEN_COLOR, LEGACY_COLOR = SERIES[0], SERIES[1]
CRITICAL = "#d03b3b"
TEXT, MUTED, GRID = "#191919", "#666666", "#e6e6e6"
SIMULATED = "(simulated data)"
DPI = 150

PILOT_SCORES = "chart_pilot_scores.png"
ALERTS_BEFORE_AFTER = "chart_alerts_before_after.png"
TUNING_TRADEOFF = "chart_tuning_tradeoff.png"
ALERT_CLASSIFICATION = "chart_alert_classification.png"
INCIDENT_TIMELINE = "chart_incident_timeline.png"
WARNING_DISTRIBUTION = "chart_warning_distribution.png"
USEFUL_LEAD = "chart_useful_lead.png"

CAPTIONS = {
    PILOT_SCORES: "Weighted pilot score from the brief's table (not simulated): C and A lead every other app "
    "by more than 28 points.",
    ALERTS_BEFORE_AFTER: "Notifications per day in the 8 test weeks, log scale: Omen sends a handful a day where "
    "legacy sends hundreds.",
    TUNING_TRADEOFF: "Every setting tried on months 1-10: filled dots meet all hard constraints, the ring is the "
    "one chosen; the quietest settings miss minor issues.",
    ALERT_CLASSIFICATION: "How legacy alerts were labelled: mostly duplicate copies or flapping, very few useful.",
    INCIDENT_TIMELINE: "One major incident: legacy fires all the time, before and during it; Omen pages once and "
    "escalates at most once.",
    WARNING_DISTRIBUTION: "Warning per incident by kind; 'useful' only counts rules that stay quiet when nothing "
    "is wrong (the same window 1-3 days earlier).",
    USEFUL_LEAD: "Median warning that is not chance: legacy's raw lead shrinks once its always-firing rules are "
    "discounted.",
}


def _style() -> None:
    plt.rcParams.update(
        {
            "figure.facecolor": "white",
            "axes.facecolor": "white",
            "axes.edgecolor": GRID,
            "axes.labelcolor": TEXT,
            "axes.titlesize": 11,
            "axes.titleweight": "bold",
            "axes.grid": True,
            "grid.color": GRID,
            "grid.linewidth": 0.8,
            "axes.spines.top": False,
            "axes.spines.right": False,
            "xtick.color": MUTED,
            "ytick.color": MUTED,
            "font.size": 9,
            "legend.frameon": False,
            "lines.linewidth": 2,
        }
    )


def _save(fig: plt.Figure, path: Path) -> Path:
    fig.tight_layout()
    fig.savefig(path, dpi=DPI)
    plt.close(fig)
    return path


def _title(text: str) -> str:
    return f"{PROJECT_NAME}: {text} {SIMULATED}"


def alerts_before_after(table: pd.DataFrame, path: Path) -> Path:
    """Notifications per day, legacy vs Omen, on the 8-week shadow test (log scale)."""
    _style()
    fig, ax = plt.subplots(figsize=(8, 4))
    apps = table["app"].tolist()
    x = np.arange(len(apps))
    width = 0.38
    for offset, column, color, name in (
        (-width / 2, "legacy_per_day", LEGACY_COLOR, "Legacy alerts"),
        (width / 2, "omen_per_day", OMEN_COLOR, "Omen notifications (P1+P2)"),
    ):
        bars = ax.bar(x + offset, table[column], width - 0.04, color=color, label=name)
        ax.bar_label(bars, labels=[f"{v:,.1f}" for v in table[column]], padding=2, color=TEXT, fontsize=8)
    ax.set_yscale("log")
    ax.set_xticks(x, [f"{app}\n(pilot)" if pilot else app for app, pilot in zip(apps, table["pilot"], strict=True)])
    ax.set_ylabel("per day, log scale")
    ax.set_title(_title("alerts per day before vs after, last 8 weeks"))
    ax.legend(loc="upper right")
    ax.grid(axis="x", visible=False)
    return _save(fig, path)


def tuning_tradeoff(grid: pd.DataFrame, min_recall: float, path: Path) -> Path:
    """Noise vs minor-issue recall over the tuning grid; the chosen point is marked."""
    _style()
    fig, ax = plt.subplots(figsize=(7.5, 4.5))
    feasible = grid[grid["feasible"]]
    infeasible = grid[~grid["feasible"]]
    ax.scatter(
        infeasible["nonactionable_per_day"],
        infeasible["min_minor_recall"],
        s=36,
        facecolors="white",
        edgecolors=MUTED,
        linewidths=1.2,
        label="breaks a hard constraint",
    )
    ax.scatter(
        feasible["nonactionable_per_day"],
        feasible["min_minor_recall"],
        s=36,
        color=OMEN_COLOR,
        edgecolors="white",
        linewidths=1,
        label="meets all hard constraints",
    )
    chosen = grid[grid["chosen"]].iloc[0]
    ax.scatter(
        chosen["nonactionable_per_day"],
        chosen["min_minor_recall"],
        s=140,
        facecolors="none",
        edgecolors=TEXT,
        linewidths=2,
    )
    ax.annotate(
        "chosen",
        (chosen["nonactionable_per_day"], chosen["min_minor_recall"]),
        xytext=(12, -14),
        textcoords="offset points",
        color=TEXT,
        fontweight="bold",
    )
    ax.axhline(min_recall, color=CRITICAL, linewidth=1, linestyle="--")
    ax.text(
        ax.get_xlim()[1],
        min_recall,
        f" {min_recall:.0%} recall floor",
        va="bottom",
        ha="right",
        color=CRITICAL,
        fontsize=8,
    )
    ax.set_xscale("log")
    ax.set_xlabel("non-actionable notifications per day per pilot app (months 1-10, log scale)")
    ax.set_ylabel("minor-issue recall (worst pilot app)")
    ax.set_title(_title("tuning trade-off: noise vs missed issues"))
    ax.legend(loc="lower right")
    return _save(fig, path)


def alert_classification(shares: pd.DataFrame, path: Path) -> Path:
    """100% stacked bars: how each app's legacy alerts were labelled (T2)."""
    _style()
    order = [label.value for label in Label]
    fig, ax = plt.subplots(figsize=(8, 3.8))
    left = np.zeros(len(shares))
    for color, label in zip(SERIES, order, strict=False):
        values = shares[label].to_numpy()
        ax.barh(shares.index, values, left=left, color=color, edgecolor="white", linewidth=2, label=label)
        for y, (start, width) in enumerate(zip(left, values, strict=True)):
            if width >= 0.08:
                ax.text(
                    start + width / 2,
                    y,
                    f"{width:.0%}",
                    ha="center",
                    va="center",
                    color="white",
                    fontsize=8,
                    fontweight="bold",
                )
        left += values
    ax.set_xlim(0, 1)
    ax.xaxis.set_major_formatter(matplotlib.ticker.PercentFormatter(1.0))
    ax.invert_yaxis()
    ax.set_xlabel("share of legacy alerts (12 months)")
    ax.set_title(_title("legacy alert classification"))
    ax.legend(ncol=4, loc="upper center", bbox_to_anchor=(0.5, -0.2))
    ax.grid(axis="y", visible=False)
    return _save(fig, path)


@dataclass(frozen=True)
class TimelineData:
    """One major incident, minute by minute: shared by the PNG chart and the dashboard."""

    app: str
    metrics: pd.DataFrame  # offset_min (from impact start), phase, one z-score column per metric
    events: pd.DataFrame  # offset_min, system (legacy / Omen), severity, kind, detector


def timeline_data(sim: AppSimulation, result: EngineResult, issue: pd.Series, z: np.ndarray) -> TimelineData:
    before, after = 90, 60
    impact = int(issue["start"])
    start, end = int(issue["precursor_start"]) - before, impact + after
    minutes = np.arange(start, end)
    phase = np.select(
        [minutes < issue["precursor_start"], minutes < impact, minutes < issue["end"]],
        ["normal", "precursor", "impact"],
        default="recovery",
    )
    metrics = pd.DataFrame({"offset_min": minutes - impact, "phase": phase})
    for index, name in enumerate(METRICS):
        metrics[name] = np.round(z[start:end, index], 2)
    legacy = sim.alerts[(sim.alerts["minute"] >= start) & (sim.alerts["minute"] < end)]
    notes = result.notifications[(result.notifications["minute"] >= start) & (result.notifications["minute"] < end)]
    events = pd.concat(
        [
            pd.DataFrame(
                {
                    "offset_min": legacy["minute"] - impact,
                    "system": "legacy",
                    "severity": legacy["severity"],
                    "kind": "alert",
                    "detector": legacy["family"].astype(str),
                }
            ),
            pd.DataFrame(
                {
                    "offset_min": notes["minute"] - impact,
                    "system": "Omen",
                    "severity": notes["severity"],
                    "kind": notes["kind"],
                    "detector": notes["detector"],
                }
            ),
        ],
        ignore_index=True,
    )
    return TimelineData(app=sim.app.name, metrics=metrics, events=events)


def incident_timeline(data: TimelineData, path: Path) -> Path:
    """Each metric's seasonal z-score around one major, with legacy alerts and Omen notifications."""
    _style()
    fig, axes = plt.subplots(
        len(METRICS) + 1, 1, figsize=(9, 7), sharex=True, gridspec_kw={"height_ratios": [2, 2, 2, 1.4]}
    )
    offset = data.metrics["offset_min"]
    for name, ax in zip(METRICS, axes[: len(METRICS)], strict=False):
        ax.plot(offset, data.metrics[name], color=OMEN_COLOR, linewidth=1.5)
        ax.set_ylabel(f"{name}\nz-score", fontsize=8)
        _shade_incident(ax, data.metrics)
    legacy = data.events[data.events["system"] == "legacy"]
    omen = data.events[data.events["system"] == "Omen"]
    strip = axes[-1]
    strip.scatter(
        legacy["offset_min"],
        np.ones(len(legacy)),
        marker="|",
        s=80,
        color=LEGACY_COLOR,
        label=f"legacy alerts ({len(legacy)})",
    )
    for severity, marker in ((1, "v"), (2, "o")):
        subset = omen[omen["severity"] == severity]
        strip.scatter(
            subset["offset_min"],
            np.zeros(len(subset)),
            marker=marker,
            s=70,
            color=OMEN_COLOR,
            edgecolors="white",
            label=f"Omen P{severity} ({len(subset)})",
        )
    strip.set_yticks([0, 1], ["Omen", "legacy"])
    strip.set_ylim(-0.6, 1.6)
    strip.set_xlabel("minutes from impact start")
    strip.legend(ncol=3, loc="upper center", bbox_to_anchor=(0.5, -0.55), fontsize=8)
    _shade_incident(strip, data.metrics)
    axes[0].set_title(_title(f"app {data.app}, one major incident timeline"))
    return _save(fig, path)


def _shade_incident(ax: plt.Axes, metrics: pd.DataFrame) -> None:
    for phase, color, alpha in (("precursor", SERIES[3], 0.15), ("impact", CRITICAL, 0.08)):
        offsets = metrics.loc[metrics["phase"] == phase, "offset_min"]
        if len(offsets):
            ax.axvspan(offsets.min(), offsets.max() + 1, color=color, alpha=alpha, linewidth=0)
    ax.axvline(0, color=CRITICAL, linewidth=1)


def useful_lead(table: pd.DataFrame, path: Path) -> Path:
    """Median warning per pilot app: legacy raw lead vs legacy useful lead vs Omen useful lead."""
    _style()
    series = (
        ("legacy_median_warning_min", "legacy, raw first alert", GRID),
        ("legacy_median_useful_warning_min", "legacy, useful", LEGACY_COLOR),
        ("omen_median_useful_warning_min", "Omen, useful", OMEN_COLOR),
    )
    fig, ax = plt.subplots(figsize=(8, 3.6))
    y = np.arange(len(table))
    height = 0.26
    for index, (column, label, color) in enumerate(series):
        bars = ax.barh(y + (index - 1) * height, table[column], height - 0.03, color=color, label=label)
        ax.bar_label(bars, labels=[f"{v:g} min" for v in table[column]], padding=3, color=TEXT, fontsize=8)
    ax.set_yticks(y, table["app"])
    ax.invert_yaxis()
    ax.set_xlabel("median minutes of warning before impact")
    ax.set_title(_title("useful lead time: warning that is not chance"))
    ax.legend(loc="lower right")
    ax.grid(axis="y", visible=False)
    return _save(fig, path)


def warning_distribution(leads: pd.DataFrame, path: Path) -> Path:
    """Per-incident warning time, legacy vs Omen, for each kind of warning."""
    _style()
    kinds = list(pd.unique(leads["kind"]))
    fig, axes = plt.subplots(1, len(kinds), figsize=(4.4 * len(kinds), 3.8), sharey=True)
    rng = np.random.default_rng(0)  # jitter only, so overlapping dots stay visible
    for ax, kind in zip(axes, kinds, strict=True):
        for row, (system, color) in enumerate((("legacy", LEGACY_COLOR), ("Omen", OMEN_COLOR))):
            values = leads[(leads["system"] == system) & (leads["kind"] == kind)]["lead_min"].dropna()
            jitter = rng.uniform(-0.15, 0.15, len(values))
            ax.scatter(values, row + jitter, s=28, color=color, edgecolors="white", linewidths=0.8, label=system)
            if len(values):
                ax.plot([values.median()] * 2, [row - 0.3, row + 0.3], color=TEXT, linewidth=2)
                ax.text(
                    values.median(),
                    row + 0.34,
                    f"median {values.median():.0f} min",
                    ha="center",
                    fontsize=8,
                    color=TEXT,
                )
        ax.axvline(0, color=CRITICAL, linewidth=1)
        ax.set_title(kind, fontsize=10)
        ax.set_yticks([0, 1], ["legacy", "Omen"])
        ax.set_ylim(-0.6, 1.8)
        ax.set_xlabel("minutes of warning before impact (negative = after)")
    fig.suptitle(_title("warning time per major incident, pilot apps, last 8 weeks"), fontweight="bold", fontsize=11)
    return _save(fig, path)


def pilot_scores(scores: pd.DataFrame, picks: tuple[str, ...], path: Path) -> Path:
    """Weighted pilot-selection score per app (from the brief's table, not simulated)."""
    _style()
    fig, ax = plt.subplots(figsize=(7, 3.2))
    ordered = scores.sort_values("score")
    colors = [OMEN_COLOR if app in picks else GRID for app in ordered.index]
    bars = ax.barh(ordered.index, ordered["score"], color=colors)
    ax.bar_label(bars, labels=[f"{v:.1f}" for v in ordered["score"]], padding=3, color=TEXT, fontsize=8)
    ax.set_xlim(0, 100)
    ax.set_xlabel("weighted score (0-100)")
    ax.set_title(f"{PROJECT_NAME}: pilot selection score (from the given table)")
    ax.grid(axis="y", visible=False)
    return _save(fig, path)
