"""Static, self-contained HTML dashboard built only from files in results/.

No server and no CDN: CSS, JavaScript and data are all inlined into one file, so it
opens from disk and can be attached to an email.
"""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pandas as pd

from omen.config import METRICS, PROJECT_NAME, REALISTIC_EXPECTATION, TAGLINE
from omen.report import json_ready

TEMPLATE_PATH = Path(__file__).with_name("dashboard_template.html")
DATA_PLACEHOLDER = "/*__OMEN_DATA__*/null"
DASHBOARD_NAME = "dashboard.html"
REQUIRED_FILES = ("metrics.json", "warning_times.csv", "timeline_metrics.csv", "timeline_events.csv")
USEFUL_KIND = "useful first notification"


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


def _kpis(apps: pd.DataFrame, leads: pd.DataFrame) -> list[dict]:
    """Headline numbers over the pilot apps, legacy next to Omen."""
    pilots = apps[apps["pilot"]]
    return [
        {
            "label": "Alerts per day",
            "legacy": round(float(pilots["legacy_per_day"].sum()), 1),
            "omen": round(float(pilots["omen_per_day"].sum()), 1),
            "unit": "",
            "better": "lower",
        },
        {
            "label": "Major incidents paged in 10 min",
            "legacy": f"{int(pilots['legacy_majors_paged'].sum())}/{int(pilots['majors'].sum())}",
            "omen": f"{int(pilots['omen_majors_paged'].sum())}/{int(pilots['majors'].sum())}",
            "unit": "",
            "better": "equal",
        },
        {
            "label": "False pages per day",
            "legacy": round(float(pilots["legacy_false_pages_per_day"].sum()), 2),
            "omen": round(float(pilots["omen_false_pages_per_day"].sum()), 2),
            "unit": "",
            "better": "lower",
        },
        {
            "label": "Median useful warning",
            "legacy": _pooled_median(leads, "legacy"),
            "omen": _pooled_median(leads, "Omen"),
            "unit": "min",
            "better": "higher",
        },
    ]


def dashboard_data(results_dir: Path) -> dict:
    metrics, leads, timeline_metrics, timeline_events = _read_inputs(results_dir)
    apps = pd.DataFrame(metrics["shadow_test"])
    pilot_leads = leads[leads["app"].isin(metrics["pilot_apps"])]
    return {
        "title": f"{PROJECT_NAME}: pilot shadow test",
        "tagline": TAGLINE,
        "expectation": REALISTIC_EXPECTATION,
        "pilots": metrics["pilot_apps"],
        "chosen": metrics["chosen_params"],
        "kpis": _kpis(apps, pilot_leads),
        "apps": apps[
            [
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
            ]
        ].to_dict(orient="records"),
        "timeline": {
            "app": metrics["pilot_apps"][0],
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
