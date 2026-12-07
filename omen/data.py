"""Loading and validating the only real input: the per-application summary table."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import pandas as pd

from omen.config import APP_TABLE_PATH, CRITICALITY_SCORE

REQUIRED_COLUMNS = {
    "app": str,
    "alerts_per_day": float,
    "actionable_pct": float,
    "major_incidents_per_month": float,
    "avg_warning_min": float,
    "availability_pct": float,
    "criticality": str,
}


@dataclass(frozen=True)
class AppProfile:
    """One row of the brief's table."""

    name: str
    alerts_per_day: float
    actionable_pct: float
    major_incidents_per_month: float
    avg_warning_min: float
    availability_pct: float
    criticality: str

    @property
    def actionable_share(self) -> float:
        return self.actionable_pct / 100.0

    @property
    def is_high_criticality(self) -> bool:
        return self.criticality == "High"


class AppTableError(ValueError):
    """The application table is missing or malformed."""


def load_app_table(path: Path = APP_TABLE_PATH) -> pd.DataFrame:
    """Read and validate the table; fail loudly on anything unexpected."""
    if not path.is_file():
        raise AppTableError(f"application table not found: {path}")
    frame = pd.read_csv(path)
    missing = set(REQUIRED_COLUMNS) - set(frame.columns)
    if missing:
        raise AppTableError(f"{path.name} is missing columns: {sorted(missing)}")
    frame = frame[list(REQUIRED_COLUMNS)].astype(REQUIRED_COLUMNS)
    _validate(frame, path)
    return frame.set_index("app", drop=False)


def _validate(frame: pd.DataFrame, path: Path) -> None:
    problems: list[str] = []
    if frame["app"].duplicated().any():
        problems.append("duplicate app names")
    if (frame["alerts_per_day"] <= 0).any():
        problems.append("alerts_per_day must be positive")
    for column in ("actionable_pct", "availability_pct"):
        if not frame[column].between(0, 100).all():
            problems.append(f"{column} must be within 0-100")
    if (frame[["major_incidents_per_month", "avg_warning_min"]] < 0).any().any():
        problems.append("incidents and warning minutes cannot be negative")
    unknown = set(frame["criticality"]) - set(CRITICALITY_SCORE)
    if unknown:
        problems.append(f"unknown criticality values {sorted(unknown)}")
    if problems:
        raise AppTableError(f"{path.name}: " + "; ".join(problems))


def app_profiles(frame: pd.DataFrame) -> list[AppProfile]:
    return [
        AppProfile(
            name=row.app,
            alerts_per_day=row.alerts_per_day,
            actionable_pct=row.actionable_pct,
            major_incidents_per_month=row.major_incidents_per_month,
            avg_warning_min=row.avg_warning_min,
            availability_pct=row.availability_pct,
            criticality=row.criticality,
        )
        for row in frame.itertuples(index=False)
    ]
