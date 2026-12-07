"""Static, self-contained HTML dashboard built only from files in results/.

No server and no CDN: CSS, JavaScript and data are all inlined into one file, so it
opens from disk and can be attached to an email. Every number shown is computed here,
from results/ files, so the page holds no arithmetic of its own beyond formatting.
"""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pandas as pd

from omen.config import METRICS, PILOT_DAYS, PROJECT_NAME, REALISTIC_EXPECTATION, TAGLINE
from omen.report import json_ready

TEMPLATE_PATH = Path(__file__).with_name("dashboard_template.html")
DATA_PLACEHOLDER = "/*__OMEN_DATA__*/null"
DASHBOARD_NAME = "dashboard.html"
REQUIRED_FILES = ("metrics.json", "warning_times.csv", "timeline_metrics.csv", "timeline_events.csv")
USEFUL_KIND = "useful first notification"
APP_COLUMNS = [
    "app",
    "pilot",
    "legacy_per_day",
    "omen_per_day",
    "nonactionable_reduction",
    "legacy_false_pages_per_day",
    "omen_false_pages_per_day",
    "majors",
    "omen_majors_paged",
    "omen_minor_recall",
    "minors",
]


def _read_inputs(results_dir: Path) -> tuple[dict, pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    missing = [name for name in REQUIRED_FILES if not (results_dir / name).is_file()]
    if missing:
        raise FileNotFoundError(f"dashboard needs {missing} in {results_dir}; run `python run_all.py` first")
    metrics = json.loads((results_dir / "metrics.json").read_text(encoding="utf-8"))
    return (
        metrics,
        pd.read_csv(results_dir / "warning_times.csv"),
        pd.read_csv(results_dir / "timeline_metrics.csv"),
        pd.read_csv(results_dir / "timeline_events.csv"),
    )


def _pooled_median(leads: pd.DataFrame, system: str) -> float:
    values = leads[(leads["system"] == system) & (leads["kind"] == USEFUL_KIND)]["lead_min"].dropna()
    return float(np.median(values)) if len(values) else float("nan")


def _change(before: float, after: float) -> str:
    return f"{100 * (after / before - 1):+.1f}%" if before else "n/a"


def _kpis(apps: pd.DataFrame, leads: pd.DataFrame) -> list[dict]:
    """Headline numbers over the pilot apps: Omen, current alerting, and the difference."""
    pilots = apps[apps["pilot"]]
    alerts_now, alerts_omen = pilots["legacy_per_day"].sum(), pilots["omen_per_day"].sum()
    false_now, false_omen = pilots["legacy_false_pages_per_day"].sum(), pilots["omen_false_pages_per_day"].sum()
    lead_now, lead_omen = _pooled_median(leads, "legacy"), _pooled_median(leads, "Omen")
    majors, paged = int(pilots["majors"].sum()), int(pilots["omen_majors_paged"].sum())
    return [
        {
            "label": "Alerts per day",
            "omen": f"{alerts_omen:.1f}",
            "current": f"{alerts_now:,.1f}",
            "delta": _change(alerts_now, alerts_omen),
            "good": bool(alerts_omen <= alerts_now),
        },
        {
            "label": "Critical incidents paged in 10 min",
            "omen": f"{paged}/{majors}",
            "current": f"{int(pilots['legacy_majors_paged'].sum())}/{majors}",
            "delta": f"{int(pilots['extra_missed_vs_legacy'].sum())} extra missed",
            "good": bool(pilots["extra_missed_vs_legacy"].sum() == 0),
        },
        {
            "label": "False pages per day",
            "omen": f"{false_omen:.2f}",
            "current": f"{false_now:.2f}",
            "delta": _change(false_now, false_omen),
            "good": bool(false_omen <= false_now),
        },
        {
            "label": "Useful warning before impact (median)",
            "omen": f"{lead_omen:g} min",
            "current": f"{lead_now:g} min",
            "delta": f"{lead_omen - lead_now:+g} min",
            "good": bool(lead_omen >= lead_now),
        },
    ]


def dashboard_data(results_dir: Path) -> dict:
    metrics, leads, timeline_metrics, timeline_events = _read_inputs(results_dir)
    apps = pd.DataFrame(metrics["shadow_test"])
    pilots = metrics["pilot_apps"]
    return {
        "title": PROJECT_NAME,
        "tagline": TAGLINE,
        "expectation": REALISTIC_EXPECTATION,
        "facts": [
            ("Pilot apps", " + ".join(pilots)),
            ("Test window", f"last {PILOT_DAYS} days, shadow mode"),
            ("Data", "simulated, calibrated to the brief's table"),
        ],
        "kpis": _kpis(apps, leads[leads["app"].isin(pilots)]),
        "apps": apps.reindex(columns=[*APP_COLUMNS, "extra_missed_vs_legacy"]).to_dict(orient="records"),
        "timeline": {
            "app": pilots[0],
            "metrics": list(METRICS),
            "series": timeline_metrics.to_dict(orient="list"),
            "events": timeline_events.to_dict(orient="records"),
        },
        "checklist": metrics["checklist"],
    }


def write_dashboard(results_dir: Path) -> Path:
    """Render results/dashboard.html from the files a run left in results/."""
    template = TEMPLATE_PATH.read_text(encoding="utf-8")
    if DATA_PLACEHOLDER not in template:
        raise ValueError(f"{TEMPLATE_PATH.name} has no data placeholder {DATA_PLACEHOLDER!r}")
    # NaN -> null via json_ready; "</" escaped so data can never close the <script> tag
    payload = json.dumps(json_ready(dashboard_data(results_dir)), allow_nan=False).replace("</", "<\\/")
    path = results_dir / DASHBOARD_NAME
    path.write_text(template.replace(DATA_PLACEHOLDER, payload), encoding="utf-8")
    return path
