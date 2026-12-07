"""T1 / O4: rank applications for the pilot and check the pick is robust to the weights."""

from __future__ import annotations

from dataclasses import dataclass

import pandas as pd

from omen.config import CRITICALITY_SCORE, MAX_PILOT_APPS, PilotSelectionConfig
from omen.insights import PORTFOLIO
from omen.logs import get_logger

log = get_logger(__name__)


@dataclass(frozen=True)
class PilotSelection:
    scores: pd.DataFrame  # raw criteria, normalised criteria, weighted score, rank
    picks: tuple[str, ...]
    sensitivity: pd.DataFrame  # one row per weight shift
    stable_share: float


def criteria_frame(insights: pd.DataFrame) -> pd.DataFrame:
    """Raw criteria, oriented so that larger always means 'better pilot candidate'."""
    apps = insights.drop(index=PORTFOLIO, errors="ignore")
    return pd.DataFrame(
        {
            "noise_volume": apps["noise_per_day"].astype(float),
            "criticality": apps["criticality"].map(CRITICALITY_SCORE).astype(float),
            "downtime": apps["downtime_min_per_month"].astype(float),
            "testability": apps["incidents_in_pilot"].astype(float),
            "warning_gap": -apps["avg_warning_min"].astype(float),
        }
    )


def _normalise(criteria: pd.DataFrame) -> pd.DataFrame:
    span = (criteria.max() - criteria.min()).replace(0, 1.0)
    return (criteria - criteria.min()) / span


def _rank(normalised: pd.DataFrame, weights: dict[str, float]) -> pd.Series:
    weight_vector = pd.Series(weights)[normalised.columns]
    return (normalised * weight_vector).sum(axis=1).sort_values(ascending=False)


def _shifted_weights(weights: dict[str, float], name: str, delta: float) -> dict[str, float]:
    """Move one weight by `delta` points and rescale the rest so the total is unchanged."""
    total = sum(weights.values())
    target = min(max(weights[name] + delta, 0.0), total)
    others = total - weights[name]
    factor = (total - target) / others if others else 0.0
    return {key: (target if key == name else value * factor) for key, value in weights.items()}


def select_pilots(insights: pd.DataFrame, cfg: PilotSelectionConfig) -> PilotSelection:
    criteria = criteria_frame(insights)
    normalised = _normalise(criteria)
    score = _rank(normalised, cfg.weights)
    picks = tuple(score.index[:MAX_PILOT_APPS])

    scores = criteria.add_prefix("raw_").join(normalised.add_prefix("norm_"))
    scores["score"] = score
    scores["rank"] = score.rank(ascending=False, method="min").astype(int)
    scores = scores.sort_values("rank")

    rows = []
    for name in cfg.weights:
        for delta in (-cfg.sensitivity_step, cfg.sensitivity_step):
            shifted = _shifted_weights(cfg.weights, name, delta)
            ranking = _rank(normalised, shifted)
            pick = tuple(ranking.index[:MAX_PILOT_APPS])
            rows.append(
                {
                    "criterion": name,
                    "shift_points": delta,
                    "pick": "+".join(sorted(pick)),
                    "same_as_base": set(pick) == set(picks),
                    "third_place": ranking.index[MAX_PILOT_APPS],
                    "margin_to_third": ranking.iloc[MAX_PILOT_APPS - 1] - ranking.iloc[MAX_PILOT_APPS],
                }
            )
    sensitivity = pd.DataFrame(rows)
    stable_share = float(sensitivity["same_as_base"].mean())
    log.info(
        "pilot pick %s (scores %s); stable in %.0f%% of +/-%g point weight shifts",
        "+".join(picks),
        ", ".join(f"{app}={score[app]:.1f}" for app in picks),
        100 * stable_share,
        cfg.sensitivity_step,
    )
    return PilotSelection(scores=scores, picks=picks, sensitivity=sensitivity, stable_share=stable_share)
