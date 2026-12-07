"""Operator-feedback loop (weekly) and the optional phase-2 usefulness model.

The weekly job only *proposes* rule changes with their evidence; a human approves.
P1 (page) changes always need the SRE owner and the app owner, and protected rules
are never proposed for demotion. The phase-2 model is a logistic regression that
ranks tickets by predicted usefulness; it is never allowed to drop or downgrade a page.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

from omen.config import (
    DAYS_PER_WEEK,
    METRICS,
    MINUTES_PER_DAY,
    PILOT_WEEKS,
    TEST_PERIOD,
    TRAIN_PERIOD,
    FeedbackConfig,
    Severity,
)
from omen.intervals import count_prior_within
from omen.policy import RulePolicy
from omen.timebase import hour_of_day

WEEK_MINUTES = DAYS_PER_WEEK * MINUTES_PER_DAY


# ------------------------------------------------------------------ weekly review
def review_decision(
    tier: Severity, usefulness: float, protected: bool, cfg: FeedbackConfig
) -> tuple[str, Severity, str]:
    if protected:
        return "keep (protected: grouped only)", tier, "-"
    if usefulness < cfg.demote_below and tier < Severity.P3:
        approver = "SRE owner + app owner (P1: never automatic)" if tier == Severity.P1 else "SRE owner"
        return "propose demotion", Severity(tier + 1), approver
    if usefulness >= cfg.promote_above and tier > Severity.P1:
        approver = "SRE owner + app owner (P1: never automatic)" if tier == Severity.P2 else "SRE owner"
        return "propose promotion", Severity(tier - 1), approver
    return "keep", tier, "-"


def weekly_review(app: str, alerts: pd.DataFrame, policy: RulePolicy, cfg: FeedbackConfig) -> pd.DataFrame:
    """One row per (pilot week, rule): rating evidence and the proposed action."""
    rated = alerts[alerts["operator_rating"].notna()]
    rows = []
    for week in range(1, PILOT_WEEKS + 1):
        week_end = TEST_PERIOD.start + week * WEEK_MINUTES
        window = rated[(rated["minute"] >= week_end - cfg.lookback_weeks * WEEK_MINUTES) & (rated["minute"] < week_end)]
        stats = window.groupby("family", observed=True)["operator_rating"].agg(["size", "mean"])
        for family, (n_ratings, usefulness) in stats.iterrows():
            if n_ratings < cfg.min_ratings:
                continue
            tier = policy.tier[family]
            decision, proposed, approver = review_decision(tier, usefulness, family in policy.protected, cfg)
            rows.append(
                {
                    "app": app,
                    "week": week,
                    "family": family,
                    "current_tier": tier.name,
                    "ratings": int(n_ratings),
                    "usefulness": round(float(usefulness), 3),
                    "decision": decision,
                    "proposed_tier": proposed.name,
                    "approver": approver,
                }
            )
    return pd.DataFrame(rows)


# ----------------------------------------------------------- phase-2 prototype
@dataclass(frozen=True)
class UsefulnessModel:
    feature_names: tuple[str, ...]
    mean: np.ndarray
    scale: np.ndarray
    weights: np.ndarray  # last entry is the intercept

    def predict(self, features: np.ndarray) -> np.ndarray:
        standardised = (features - self.mean) / self.scale
        return _sigmoid(standardised @ self.weights[:-1] + self.weights[-1])

    def coefficients(self) -> pd.DataFrame:
        names = [*self.feature_names, "intercept"]
        return pd.DataFrame({"feature": names, "coefficient": self.weights}).sort_values(
            "coefficient", key=np.abs, ascending=False
        )


def _sigmoid(x: np.ndarray) -> np.ndarray:
    return 1 / (1 + np.exp(-np.clip(x, -30, 30)))


def alert_features(alerts: pd.DataFrame, maintenance: np.ndarray, cfg: FeedbackConfig) -> pd.DataFrame:
    """Features an operator could explain: severity, recent re-firing, time of day, metric."""
    minutes = alerts["minute"].to_numpy()
    source = alerts["family"].cat.codes.to_numpy().astype(np.int64) * 16 + alerts["copy"].to_numpy()
    hours = hour_of_day(minutes)
    features = {
        "is_page": (alerts["severity"].to_numpy() == Severity.P1).astype(float),
        "refires_last_hour": np.log1p(count_prior_within(source, minutes.astype(float), cfg.model_flap_lookback_min)),
        "in_maintenance": maintenance[minutes].astype(float),
        "hour_sin": np.sin(2 * np.pi * hours / 24),
        "hour_cos": np.cos(2 * np.pi * hours / 24),
    }
    for index, name in enumerate(METRICS[1:], start=1):
        features[f"metric_{name}"] = (alerts["metric"].to_numpy() == index).astype(float)
    return pd.DataFrame(features, index=alerts.index)


def fit_usefulness_model(features: pd.DataFrame, labels: np.ndarray, cfg: FeedbackConfig) -> UsefulnessModel:
    """L2-regularised logistic regression by gradient descent (no ML library needed)."""
    x = features.to_numpy(dtype=float)
    mean, scale = x.mean(axis=0), x.std(axis=0)
    scale[scale == 0] = 1.0
    design = np.column_stack([(x - mean) / scale, np.ones(len(x))])
    weights = np.zeros(design.shape[1])
    for _ in range(cfg.model_iterations):
        gradient = design.T @ (_sigmoid(design @ weights) - labels) / len(labels)
        gradient[:-1] += cfg.model_l2 * weights[:-1]
        weights -= cfg.model_learning_rate * gradient
    return UsefulnessModel(tuple(features.columns), mean, scale, weights)


def auc(scores: np.ndarray, labels: np.ndarray) -> float:
    """Probability a random useful alert outranks a random non-useful one (Mann-Whitney)."""
    positives = labels.astype(bool)
    n_pos, n_neg = positives.sum(), (~positives).sum()
    if n_pos == 0 or n_neg == 0:
        return float("nan")
    ranks = pd.Series(scores).rank().to_numpy()
    return float((ranks[positives].sum() - n_pos * (n_pos + 1) / 2) / (n_pos * n_neg))


@dataclass(frozen=True)
class Phase2Result:
    model: UsefulnessModel
    train_ratings: int
    test_ratings: int
    auc_vs_ratings: float
    auc_vs_truth: float


def phase2_prototype(alerts: pd.DataFrame, maintenance: np.ndarray, cfg: FeedbackConfig) -> Phase2Result:
    """Train on rated alerts from months 1-10, score on the pilot weeks."""
    features = alert_features(alerts, maintenance, cfg)
    rated = alerts["operator_rating"].notna()
    train = rated & TRAIN_PERIOD.contains(alerts["minute"])
    test = rated & TEST_PERIOD.contains(alerts["minute"])
    model = fit_usefulness_model(features[train], alerts.loc[train, "operator_rating"].to_numpy(), cfg)
    predicted = model.predict(features[test].to_numpy(dtype=float))
    return Phase2Result(
        model=model,
        train_ratings=int(train.sum()),
        test_ratings=int(test.sum()),
        auc_vs_ratings=auc(predicted, alerts.loc[test, "operator_rating"].to_numpy()),
        auc_vs_truth=auc(predicted, alerts.loc[test, "actionable"].to_numpy()),
    )
