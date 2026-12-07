"""Turn a run's outputs into results/metrics.json, results/report.md and the PASS/FAIL checklist."""

from __future__ import annotations

import json
import math
from dataclasses import asdict, dataclass
from pathlib import Path

import numpy as np
import pandas as pd

from omen.classify import LabelAccuracy
from omen.config import (
    MAX_PILOT_APPS,
    NON_ACTIONABLE_REDUCTION_TARGET,
    PILOT_DAYS,
    PILOT_PLAN_PATH,
    PROJECT_NAME,
    REALISTIC_EXPECTATION,
    TAGLINE,
    EngineParams,
    OmenConfig,
)
from omen.evaluate import ShadowResult
from omen.feedback import Phase2Result
from omen.pilot_selection import PilotSelection
from omen.plotting import CAPTIONS
from omen.resilience import ScenarioResult

ENGINE_LAYERS = ("seasonal:", "corroborated", "early-warning", "rule:")
PILOT_PLAN_METRICS = (
    "non-actionable",
    "actionable %",
    "missed critical",
    "lead time",
    "false pages",
    "duplicate rate",
    "usefulness",
    "MTTA",
    "telemetry-gap",
    "fallback",
)


@dataclass(frozen=True)
class CheckItem:
    item: str
    passed: bool
    evidence: str


@dataclass
class RunOutputs:
    cfg: OmenConfig
    insights: pd.DataFrame
    selection: PilotSelection
    calibration: pd.DataFrame
    accuracy: dict[str, LabelAccuracy]
    scorecards: pd.DataFrame
    tuning_grid: pd.DataFrame
    chosen: EngineParams
    shadow: ShadowResult
    rollout: pd.DataFrame
    scenarios: list[ScenarioResult]
    feedback: pd.DataFrame
    phase2: dict[str, Phase2Result]
    charts: list[Path]


def _pct(value: float) -> str:
    return f"{100 * value:.1f}%"


def _feasible_count(grid: pd.DataFrame) -> str:
    return f"{int(grid['feasible'].sum())}/{len(grid)}"


def _pilot_rows(outputs: RunOutputs) -> pd.DataFrame:
    table = outputs.shadow.table
    return table[table["pilot"]]


# ------------------------------------------------------------------ checklist
def build_checklist(outputs: RunOutputs) -> list[CheckItem]:
    pilots = _pilot_rows(outputs)
    ev = outputs.cfg.evaluation
    names = ", ".join(pilots["app"])

    def per_app(column: str, fmt=_pct) -> str:
        return "; ".join(f"{row.app} {fmt(getattr(row, column))}" for row in pilots.itertuples())

    leads_ok = (pilots["omen_median_page_warning_min"] >= pilots["legacy_median_page_warning_min"]).all()
    detectors = pd.concat([outputs.shadow.results[app].signals["detector"] for app in pilots["app"]])
    layers_seen = {layer: bool(detectors.str.startswith(layer).any()) for layer in ENGINE_LAYERS}
    plan_text = PILOT_PLAN_PATH.read_text(encoding="utf-8") if PILOT_PLAN_PATH.is_file() else ""
    missing_metrics = [m for m in PILOT_PLAN_METRICS if m.lower() not in plan_text.lower()]
    chosen_row = outputs.tuning_grid[outputs.tuning_grid["chosen"]].iloc[0]
    min_accuracy = min(acc.accuracy for acc in outputs.accuracy.values())
    return [
        CheckItem(
            "O1 non-actionable alerts down >= 40% (pilot apps, test weeks)",
            bool((pilots["nonactionable_reduction"] >= NON_ACTIONABLE_REDUCTION_TARGET).all()),
            per_app("nonactionable_reduction"),
        ),
        CheckItem(
            "O2 no increase in missed critical incidents",
            bool(
                (pilots["extra_missed_vs_legacy"] == 0).all()
                and (pilots["omen_majors_paged"] == pilots["majors"]).all()
            ),
            "; ".join(
                f"{r.app} paged {r.omen_majors_paged}/{r.majors} (legacy {r.legacy_majors_paged}), "
                f"extra missed {r.extra_missed_vs_legacy}"
                for r in pilots.itertuples()
            ),
        ),
        CheckItem(
            "O3 useful warning before incidents (median page lead >= legacy)",
            bool(leads_ok),
            "; ".join(
                f"{r.app} page lead {r.omen_median_page_warning_min:g} vs {r.legacy_median_page_warning_min:g} min, "
                f"any-alert lead {r.omen_median_warning_min:g} vs {r.legacy_median_warning_min:g} min "
                f"(placebo windows warned: Omen {r.omen_placebo_warned}/{r.majors}, "
                f"legacy {r.legacy_placebo_warned}/{r.majors})"
                for r in pilots.itertuples()
            ),
        ),
        CheckItem(
            "O4 at most two pilot apps for 8 weeks",
            len(outputs.selection.picks) <= MAX_PILOT_APPS and PILOT_DAYS == 56,
            f"pilots {names}; test window {PILOT_DAYS} days",
        ),
        CheckItem(
            "T1 pilot apps selected and explained",
            outputs.selection.stable_share >= outputs.cfg.pilot.min_stable_share,
            f"{names}; pick unchanged in {_pct(outputs.selection.stable_share)} of +/-10 point weight shifts",
        ),
        CheckItem(
            "T2 alerts labelled useful / duplicate / noisy",
            min_accuracy >= outputs.cfg.classifier.min_label_accuracy,
            "; ".join(f"{app} {_pct(acc.accuracy)}" for app, acc in outputs.accuracy.items())
            + " label accuracy vs ground truth",
        ),
        CheckItem(
            "T3 layered vendor-neutral engine active",
            all(layers_seen.values()),
            ", ".join(f"{layer.rstrip(':')} {'yes' if seen else 'NO'}" for layer, seen in layers_seen.items()),
        ),
        CheckItem(
            "T4 balance: chosen setting meets hard constraints on months 1-10",
            bool(chosen_row["feasible"]),
            f"{outputs.chosen.label()}; {_feasible_count(outputs.tuning_grid)} grid points feasible",
        ),
        CheckItem(
            "T4 hard constraint (test): 100% majors paged within 10 min",
            bool((pilots["omen_majors_paged"] == pilots["majors"]).all()),
            per_app("omen_majors_paged", fmt=lambda v: f"{v:g}"),
        ),
        CheckItem(
            f"Self-imposed target (test, stricter than the brief): minor-issue recall >= {ev.min_minor_recall:.0%}",
            bool((pilots["omen_minor_recall"] >= ev.min_minor_recall).all()),
            "; ".join(
                f"{r.app} {_pct(r.omen_minor_recall)} of {r.minors} (legacy {_pct(r.legacy_minor_recall)})"
                for r in pilots.itertuples()
            ),
        ),
        CheckItem(
            f"T4 hard constraint (test): false pages <= {ev.max_false_pages_per_day} per day",
            bool((pilots["omen_false_pages_per_day"] <= ev.max_false_pages_per_day).all()),
            per_app("omen_false_pages_per_day", fmt=lambda v: f"{v:.2f}/day"),
        ),
        CheckItem(
            "T5 pilot metrics defined (PILOT_PLAN.md)",
            bool(plan_text) and not missing_metrics,
            "all metrics present" if plan_text and not missing_metrics else f"missing: {missing_metrics or 'file'}",
        ),
        CheckItem(
            "T6 failure and missing-data behaviour",
            all(s.passed for s in outputs.scenarios),
            "; ".join(f"{s.name} {'PASS' if s.passed else 'FAIL'}" for s in outputs.scenarios),
        ),
    ]


def format_checklist(items: list[CheckItem]) -> str:
    width = max(len(item.item) for item in items)
    lines = [f"{'PASS' if item.passed else 'FAIL'}  {item.item.ljust(width)}  | {item.evidence}" for item in items]
    return "\n".join(lines)


# --------------------------------------------------------------------- writing
def markdown_table(frame: pd.DataFrame, digits: int = 2) -> str:
    def cell(value: object) -> str:
        if isinstance(value, float | np.floating):
            return "-" if math.isnan(value) else f"{value:,.{digits}f}"
        return str(value)

    header = "| " + " | ".join(map(str, frame.columns)) + " |"
    rule = "|" + "|".join("---" for _ in frame.columns) + "|"
    body = ["| " + " | ".join(cell(v) for v in row) + " |" for row in frame.itertuples(index=False)]
    return "\n".join([header, rule, *body])


def json_ready(value: object) -> object:
    if isinstance(value, dict):
        return {str(k): json_ready(v) for k, v in value.items()}
    if isinstance(value, list | tuple):
        return [json_ready(v) for v in value]
    if isinstance(value, np.generic):
        value = value.item()
    if isinstance(value, float) and math.isnan(value):
        return None
    return value


def write_metrics(outputs: RunOutputs, checklist: list[CheckItem], path: Path) -> Path:
    payload = {
        "project": PROJECT_NAME,
        "data_note": "all metric, alert and incident data are SIMULATED from the brief's summary table",
        "pilot_apps": list(outputs.selection.picks),
        "chosen_params": asdict(outputs.chosen),
        "shadow_test": outputs.shadow.table.to_dict(orient="records"),
        "label_accuracy": {
            app: {
                "four_class": acc.accuracy,
                "useful_vs_noise": acc.useful_side_accuracy,
                "useful_precision": acc.useful_side_precision,
                "useful_recall": acc.useful_side_recall,
                "evidence_resolution": acc.resolution_counts.to_dict(),
            }
            for app, acc in outputs.accuracy.items()
        },
        "resilience": [asdict(s) for s in outputs.scenarios],
        "phase2_model": {
            app: {
                "train_ratings": r.train_ratings,
                "test_ratings": r.test_ratings,
                "auc_vs_operator_ratings": r.auc_vs_ratings,
                "auc_vs_ground_truth": r.auc_vs_truth,
            }
            for app, r in outputs.phase2.items()
        },
        "checklist": [asdict(item) for item in checklist],
    }
    path.write_text(json.dumps(json_ready(payload), indent=2), encoding="utf-8")
    return path


TUNING_COLUMNS = [
    "z_ticket",
    "persist_minutes",
    "z_page",
    "ew_horizon_min",
    "ew_half_window_min",
    "z_joint",
    "nonactionable_per_day",
    "min_minor_recall",
    "max_false_pages_per_day",
    "median_useful_lead_min",
    "median_page_lead_min",
    "feasible",
    "chosen",
]


def tuning_view(grid: pd.DataFrame) -> pd.DataFrame:
    """Chosen setting first, then feasible ones (quietest first), then infeasible ones."""
    ordered = grid.sort_values(["chosen", "feasible", "nonactionable_per_day"], ascending=[False, False, True])
    return ordered[TUNING_COLUMNS].reset_index(drop=True)


def useful_lead_view(table: pd.DataFrame) -> pd.DataFrame:
    """Legacy vs Omen warning per app: raw first-alert lead next to useful lead."""
    return pd.DataFrame(
        {
            "app": table["app"],
            "majors": table["majors"],
            "legacy raw lead (median min)": table["legacy_median_warning_min"],
            "legacy useful lead (median min)": table["legacy_median_useful_warning_min"],
            "Omen useful lead (median min)": table["omen_median_useful_warning_min"],
            "majors with useful warning (legacy / Omen)": table["legacy_majors_useful_warning"].astype(str)
            + " / "
            + table["omen_majors_useful_warning"].astype(str),
            "Omen max pages per incident": table["omen_max_pages_per_major"],
        }
    )


def _shadow_view(outputs: RunOutputs) -> pd.DataFrame:
    table = outputs.shadow.table
    return pd.DataFrame(
        {
            "app": table["app"] + np.where(table["pilot"], " (pilot)", ""),
            "legacy/day": table["legacy_per_day"],
            "Omen/day": table["omen_per_day"],
            "non-actionable cut": table["nonactionable_reduction"].map(_pct),
            "total cut": table["total_reduction"].map(_pct),
            "precision legacy": table["legacy_precision"].map(_pct),
            "precision Omen": table["omen_precision"].map(_pct),
            "false pages/day legacy": table["legacy_false_pages_per_day"],
            "false pages/day Omen": table["omen_false_pages_per_day"],
            "majors paged (Omen/legacy/total)": table["omen_majors_paged"].astype(str)
            + "/"
            + table["legacy_majors_paged"].astype(str)
            + "/"
            + table["majors"].astype(str),
            "extra missed": table["extra_missed_vs_legacy"],
            "minor recall Omen": table["omen_minor_recall"].map(_pct),
            "median page lead (Omen vs legacy)": table["omen_median_page_warning_min"].map("{:g}".format)
            + " vs "
            + table["legacy_median_page_warning_min"].map("{:g}".format),
            "median any-alert lead (Omen vs legacy)": table["omen_median_warning_min"].map("{:g}".format)
            + " vs "
            + table["legacy_median_warning_min"].map("{:g}".format),
        }
    )


def write_report(outputs: RunOutputs, checklist: list[CheckItem], path: Path) -> Path:
    cfg = outputs.cfg
    scorecard_view = outputs.scorecards[outputs.scorecards["app"].isin(outputs.selection.picks)][
        [
            "family",
            "alerts_per_day",
            "duplicate_share",
            "useful_share",
            "flapping_share",
            "transient_share",
            "majors_caught",
            "protected",
            "recommendation",
        ]
    ]
    accuracy_view = pd.DataFrame(
        [
            {
                "app": app,
                "4-class accuracy": _pct(acc.accuracy),
                "useful-vs-noise accuracy": _pct(acc.useful_side_accuracy),
                "useful precision": _pct(acc.useful_side_precision),
                "useful recall": _pct(acc.useful_side_recall),
            }
            for app, acc in outputs.accuracy.items()
        ]
    )
    first_pilot = outputs.selection.picks[0]
    resolution = outputs.accuracy[first_pilot].resolution_counts.rename_axis("resolution").reset_index(name="alerts")
    scenario_view = pd.DataFrame(
        [
            {
                "scenario": s.name,
                "result": "PASS" if s.passed else "FAIL",
                "expected": s.expectation,
                "observed": s.observed,
            }
            for s in outputs.scenarios
        ]
    )
    phase2_view = pd.DataFrame(
        [
            {
                "app": app,
                "rated alerts (train/test)": f"{r.train_ratings}/{r.test_ratings}",
                "AUC vs ratings": r.auc_vs_ratings,
                "AUC vs truth": r.auc_vs_truth,
            }
            for app, r in outputs.phase2.items()
        ]
    )
    proposals = outputs.feedback
    changes = proposals[proposals["decision"].str.startswith("propose")] if len(proposals) else proposals
    insights = outputs.insights.reset_index()
    sections = [
        f"# {PROJECT_NAME} results report",
        f"*{TAGLINE}*",
        "> All metric readings, alerts, incidents, records and operator ratings below are **simulated**, "
        "calibrated to the brief's summary table. Only the table itself is real input.",
        f"> **{REALISTIC_EXPECTATION}**",
        "## Checklist",
        "```\n" + format_checklist(checklist) + "\n```",
        "## 1. Data insights (from the table only)",
        markdown_table(
            insights[
                [
                    "app",
                    "alerts_per_day",
                    "actionable_per_day",
                    "noise_per_day",
                    "noise_share_pct",
                    "noise_per_incident",
                    "downtime_min_per_month",
                    "incidents_in_pilot",
                    "o1_noise_cut_per_day",
                ]
            ],
            1,
        ),
        "## 2. Pilot selection",
        markdown_table(
            outputs.selection.scores.reset_index(names="app")[
                ["app", "score", "rank", *[c for c in outputs.selection.scores.columns if c.startswith("raw_")]]
            ],
            1,
        ),
        f"Weights: {cfg.pilot.weights}. Sensitivity: pick unchanged in {_pct(outputs.selection.stable_share)} "
        f"of +/-{cfg.pilot.sensitivity_step:g} point shifts.",
        markdown_table(outputs.selection.sensitivity, 1),
        "## 3. Simulation calibration (simulated vs target)",
        markdown_table(outputs.calibration),
        "## 4. Alert classification (T2)",
        markdown_table(accuracy_view),
        f"Evidence resolution, app {first_pilot}:",
        markdown_table(resolution),
        "Pilot rule scorecards (months 1-10):",
        markdown_table(scorecard_view),
        "## 5. Tuning (months 1-10) and chosen setting",
        f"Chosen: `{outputs.chosen.label()}`. Feasible grid points: {_feasible_count(outputs.tuning_grid)}.",
        "Chosen setting first, then the other feasible settings (quietest first), then the rest.",
        markdown_table(tuning_view(outputs.tuning_grid).head(15)),
        "## 6. Shadow test: last 8 weeks, legacy vs Omen",
        markdown_table(_shadow_view(outputs)),
        "Placebo check: the same warning windows shifted one day earlier (no incident). "
        "Warnings found there are chance, not signal.",
        markdown_table(
            outputs.shadow.table[
                [
                    "app",
                    "majors",
                    "legacy_majors_warned_before_start",
                    "legacy_placebo_warned",
                    "omen_majors_warned_before_start",
                    "omen_placebo_warned",
                ]
            ],
            0,
        ),
        "Useful lead time: warning from rules or detectors that were quiet in the same window 1, 2 and 3 days "
        "earlier (no incident). A rule that fires there anyway gives no information; 0 = no useful warning.",
        markdown_table(useful_lead_view(outputs.shadow.table), 1),
        "Staged rollout on the test weeks: what each pilot phase adds (drives the prioritisation in PILOT_PLAN.md).",
        markdown_table(outputs.rollout),
        "## 7. Failure and missing-data behaviour (T6)",
        markdown_table(scenario_view),
        "## 8. Feedback loop and phase-2 model",
        f"Weekly reviews produced {len(proposals)} rule-week evaluations and {len(changes)} change proposals "
        "(all need human approval).",
        markdown_table(changes)
        if len(changes)
        else "_No rule met the demotion/promotion thresholds during the pilot weeks._",
        markdown_table(phase2_view, 3),
        "## 9. Charts",
        *[f"![{CAPTIONS[chart.name]}]({chart.name})\n\n*{CAPTIONS[chart.name]}*" for chart in outputs.charts],
    ]
    path.write_text("\n\n".join(sections) + "\n", encoding="utf-8")
    return path
