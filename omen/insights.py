"""Key data insights computed from the brief's table only (no simulation).

Every downstream number (pilot choice, calibration targets, O1 targets) traces back
to results/calculations.csv produced here.
"""

from __future__ import annotations

import pandas as pd

from omen.config import (
    DAYS_PER_MONTH,
    MINUTES_PER_MONTH,
    NON_ACTIONABLE_REDUCTION_TARGET,
    PILOT_DAYS,
)
from omen.logs import get_logger

log = get_logger(__name__)

PORTFOLIO = "ALL"


def compute_insights(table: pd.DataFrame) -> pd.DataFrame:
    """Per-app derived figures plus a portfolio total row."""
    out = pd.DataFrame(index=table.index)
    out["alerts_per_day"] = table["alerts_per_day"]
    out["actionable_per_day"] = table["alerts_per_day"] * table["actionable_pct"] / 100
    out["noise_per_day"] = out["alerts_per_day"] - out["actionable_per_day"]
    out["noise_share_pct"] = 100 * out["noise_per_day"] / out["noise_per_day"].sum()
    out["incidents_per_month"] = table["major_incidents_per_month"]
    out["noise_per_incident"] = out["noise_per_day"] * DAYS_PER_MONTH / out["incidents_per_month"]
    out["downtime_min_per_month"] = (100 - table["availability_pct"]) * MINUTES_PER_MONTH / 100
    out["downtime_min_per_incident"] = out["downtime_min_per_month"] / out["incidents_per_month"]
    out["incidents_in_pilot"] = out["incidents_per_month"] * PILOT_DAYS / DAYS_PER_MONTH
    out["avg_warning_min"] = table["avg_warning_min"]
    out["criticality"] = table["criticality"]
    out["o1_noise_cut_per_day"] = NON_ACTIONABLE_REDUCTION_TARGET * out["noise_per_day"]
    out["o1_max_noise_per_day"] = out["noise_per_day"] - out["o1_noise_cut_per_day"]
    combined = pd.concat([out, _portfolio_row(out).to_frame().T]).rename_axis("app")
    numeric = combined.columns.drop("criticality")
    return combined.astype(dict.fromkeys(numeric, float))


def _portfolio_row(per_app: pd.DataFrame) -> pd.Series:
    summed = [
        "alerts_per_day",
        "actionable_per_day",
        "noise_per_day",
        "noise_share_pct",
        "incidents_per_month",
        "downtime_min_per_month",
        "incidents_in_pilot",
        "o1_noise_cut_per_day",
        "o1_max_noise_per_day",
    ]
    row = per_app[summed].sum()
    row["noise_per_incident"] = row["noise_per_day"] * DAYS_PER_MONTH / row["incidents_per_month"]
    row["downtime_min_per_incident"] = row["downtime_min_per_month"] / row["incidents_per_month"]
    incident_weights = per_app["incidents_per_month"] / per_app["incidents_per_month"].sum()
    row["avg_warning_min"] = (per_app["avg_warning_min"] * incident_weights).sum()
    row["criticality"] = "-"
    return row.rename(PORTFOLIO)


def log_insights(insights: pd.DataFrame) -> None:
    total = insights.loc[PORTFOLIO]
    per_app = insights.drop(index=PORTFOLIO)
    log.info(
        "portfolio: %.0f alerts/day, %.0f actionable (%.1f%%), %.0f noise/day, %.0f noise alerts per major incident",
        total["alerts_per_day"],
        total["actionable_per_day"],
        100 * total["actionable_per_day"] / total["alerts_per_day"],
        total["noise_per_day"],
        total["noise_per_incident"],
    )
    top_noise = per_app["noise_share_pct"].sort_values(ascending=False)
    log.info(
        "noise concentration: %s",
        ", ".join(f"{app} {share:.1f}%" for app, share in top_noise.items()),
    )
    log.info(
        "O1 needs %.0f fewer non-actionable alerts/day portfolio-wide (40%% of %.0f)",
        total["o1_noise_cut_per_day"],
        total["noise_per_day"],
    )
