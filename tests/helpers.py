"""Shared test helpers: tiny synthetic telemetry so every engine rule is checkable by hand."""

from __future__ import annotations

import numpy as np
import pandas as pd

from omen.config import EngineParams, EngineSettings, Severity
from omen.detectors import SeasonalBaseline
from omen.engine import EngineResult, OmenEngine, Telemetry
from omen.policy import RulePolicy

LEVEL = 100.0

FAMILIES = {
    # family: (metric, legacy severity, tier Omen routes it to)
    "X.cpu.warn": (0, Severity.P2, Severity.P3),
    "X.cpu.crit": (0, Severity.P1, Severity.P1),
    "X.latency.warn": (1, Severity.P2, Severity.P2),
}


def make_policy(protected: frozenset[str] = frozenset({"X.cpu.crit"})) -> RulePolicy:
    return RulePolicy(
        tier={family: tier for family, (_, _, tier) in FAMILIES.items()},
        legacy_severity={family: legacy for family, (_, legacy, _) in FAMILIES.items()},
        metric={family: metric for family, (metric, _, _) in FAMILIES.items()},
        protected=protected,
    )


def make_engine(baseline: SeasonalBaseline, settings: EngineSettings, policy: RulePolicy | None = None) -> OmenEngine:
    return OmenEngine(baseline, policy or make_policy(), True, settings, ("cpu", "latency"))


def quiet_values(minutes: int = 600) -> np.ndarray:
    """Telemetry sitting exactly on the baseline: z = 0 everywhere."""
    return np.full((minutes, 3), LEVEL)


def legacy_alerts(rows: list[tuple[int, str, int]]) -> pd.DataFrame:
    """(minute, family, copy) -> an alert log shaped like the simulator's."""
    frame = pd.DataFrame(rows, columns=["minute", "family", "copy"])
    frame["metric"] = frame["family"].map(lambda f: FAMILIES[f][0])
    frame["severity"] = frame["family"].map(lambda f: int(FAMILIES[f][1]))
    frame["family"] = frame["family"].astype(pd.CategoricalDtype(list(FAMILIES)))
    return frame


def run(engine: OmenEngine, telemetry: Telemetry, alerts: pd.DataFrame, params: EngineParams) -> EngineResult:
    return engine.run(engine.prepare(telemetry, alerts), params)


NO_ALERTS = legacy_alerts([])
