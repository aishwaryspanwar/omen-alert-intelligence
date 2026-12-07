"""T2: label every historical alert as useful, duplicate, noisy-flapping or noisy-transient.

Evidence available to operations (never the simulator's ground truth):
  * incident / ticket records with start and end timestamps (most, not all, issues);
  * partial, imperfect operator ratings ("was this alert useful?").
The ground truth is used only afterwards, to score the labels.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum

import numpy as np
import pandas as pd

from omen.config import (
    N_METRICS,
    SIM_MINUTES,
    ClassifierConfig,
    EvaluationConfig,
    Period,
    Severity,
)
from omen.intervals import TIE_BREAK, count_in_windows, count_next_within, count_prior_within, interval_ids
from omen.simulate import AppSimulation, Cause


class Label(str, Enum):
    USEFUL = "useful"
    DUPLICATE = "duplicate"
    FLAPPING = "noisy-flapping"
    TRANSIENT = "noisy-transient"


class Resolution(str, Enum):
    """How record and operator evidence were combined for one alert."""

    AGREE = "records and operator agree"
    RECORDS_ONLY = "unrated: records decide"
    RECORDS_WIN = "record window, operator said not useful: records win"
    OPERATOR_CORROBORATED = "no record, >=2 operator votes nearby: unrecorded issue"
    OPERATOR_OVERRULED = "no record, lone operator vote: treated as noise"


class Recommendation(str, Enum):
    KEEP_PROTECTED = "keep: protected backstop (merge copies)"
    KEEP = "keep (merge copies)"
    RETUNE = "re-tune to seasonal threshold + persistence"
    ADD_PERSISTENCE = "add persistence"
    DEMOTE = "demote one tier"
    RETIRE = "retire to dashboard (P3)"


@dataclass(frozen=True)
class LabelAccuracy:
    accuracy: float  # four-class agreement with ground truth
    useful_side_accuracy: float  # actionable-vs-noise agreement
    useful_side_precision: float
    useful_side_recall: float
    confusion: pd.DataFrame
    resolution_counts: pd.Series


# ------------------------------------------------------------------- evidence
def recorded_issue_ids(records: pd.DataFrame, cls: ClassifierConfig, ev: EvaluationConfig) -> np.ndarray:
    """Per-minute id of the recorded issue whose window covers it (-1 if none)."""
    lookback = np.where(records["kind"] == "major", cls.major_lookback_min, cls.minor_lookback_min)
    ordered = records.assign(lookback=lookback).sort_values("kind", key=lambda kind: kind.eq("major"), kind="stable")
    return interval_ids(
        SIM_MINUTES,
        (ordered["start"] - ordered["lookback"]).to_numpy(),
        (ordered["end"] + ev.actionable_grace_min).to_numpy(),
        ordered["issue_id"].to_numpy(),
    )


def resolve_evidence(
    minutes: np.ndarray, record_issue: np.ndarray, rating: np.ndarray, cls: ClassifierConfig
) -> tuple[np.ndarray, np.ndarray]:
    """Decide which alerts relate to a real issue, and record why.

    Records are objective, so they win when present. A positive operator rating with no
    record counts only if corroborated by other positive ratings nearby: one vote can be
    a mistake, several suggest an issue nobody ticketed.
    """
    in_record = record_issue >= 0
    rated = ~np.isnan(rating)
    positive = rating == 1
    positive_minutes = np.sort(minutes[positive])
    window = cls.operator_corroboration_window_min
    votes = count_in_windows(positive_minutes, minutes - window, minutes + window + 1)
    corroborated = positive & ~in_record & (votes >= cls.operator_min_votes)
    useful_side = in_record | corroborated

    resolution = np.full(len(minutes), Resolution.RECORDS_ONLY.value, dtype=object)
    resolution[rated & (positive == in_record)] = Resolution.AGREE.value
    resolution[rated & in_record & ~positive] = Resolution.RECORDS_WIN.value
    resolution[corroborated] = Resolution.OPERATOR_CORROBORATED.value
    resolution[positive & ~in_record & ~corroborated] = Resolution.OPERATOR_OVERRULED.value
    return useful_side, resolution


def assign_labels(
    minutes: np.ndarray,
    source: np.ndarray,
    metric: np.ndarray,
    issue_key: np.ndarray,
    useful_side: np.ndarray,
    cls: ClassifierConfig,
) -> np.ndarray:
    """Turn evidence into labels with a fixed precedence: useful > duplicate > flapping > transient.

    Duplicate: another source (rule or copy) already alerted on the same issue, or for
    noise on the same metric, within the duplicate window. Flapping: the same source
    fires again within the flapping window, before or after.
    """
    keys = minutes + TIE_BREAK * source
    group = np.where(useful_side & (issue_key >= 0), issue_key + N_METRICS, metric).astype(np.int64)
    group_source = group * (int(source.max()) + 1) + source
    prior_any = count_prior_within(group, keys, cls.duplicate_window_min)
    prior_same_source = count_prior_within(group_source, keys, cls.duplicate_window_min)
    duplicate = prior_any > prior_same_source
    refires = count_prior_within(source, keys, cls.flapping_window_min) + count_next_within(
        source, keys, cls.flapping_window_min
    )
    return np.select(
        [useful_side & ~duplicate, duplicate, refires > 0],
        [Label.USEFUL.value, Label.DUPLICATE.value, Label.FLAPPING.value],
        default=Label.TRANSIENT.value,
    )


def _source_codes(alerts: pd.DataFrame) -> np.ndarray:
    copies = int(alerts["copy"].max()) + 1
    return alerts["family"].cat.codes.to_numpy().astype(np.int64) * copies + alerts["copy"].to_numpy()


# ------------------------------------------------------------------- labelling
def classify_alerts(sim: AppSimulation, cls: ClassifierConfig, ev: EvaluationConfig) -> pd.DataFrame:
    """Operational labels (records + ratings) next to ground-truth labels for scoring."""
    alerts = sim.alerts
    minutes = alerts["minute"].to_numpy()
    source = _source_codes(alerts)
    metric = alerts["metric"].to_numpy().astype(np.int64)

    record_issue = recorded_issue_ids(sim.records, cls, ev)[minutes]
    useful_side, resolution = resolve_evidence(minutes, record_issue, alerts["operator_rating"].to_numpy(), cls)
    label = assign_labels(minutes, source, metric, record_issue, useful_side, cls)

    truth_issue = alerts["issue_id"].to_numpy()
    truth_useful = alerts["actionable"].to_numpy()
    truth_label = assign_labels(minutes, source, metric, truth_issue, truth_useful, cls)
    spike_marked_flapping = (truth_label == Label.FLAPPING.value) & (alerts["cause"].to_numpy() == Cause.SPIKE)
    truth_label[spike_marked_flapping] = Label.TRANSIENT.value

    return alerts.assign(
        record_issue=record_issue,
        useful_side=useful_side,
        resolution=resolution,
        label=label,
        truth_label=truth_label,
    )


def label_accuracy(labeled: pd.DataFrame) -> LabelAccuracy:
    predicted = labeled["useful_side"].to_numpy()
    truth = labeled["actionable"].to_numpy()
    true_positive = float((predicted & truth).sum())
    order = [label.value for label in Label]
    confusion = pd.crosstab(labeled["truth_label"], labeled["label"]).reindex(index=order, columns=order, fill_value=0)
    return LabelAccuracy(
        accuracy=float((labeled["label"] == labeled["truth_label"]).mean()),
        useful_side_accuracy=float((predicted == truth).mean()),
        useful_side_precision=true_positive / max(predicted.sum(), 1),
        useful_side_recall=true_positive / max(truth.sum(), 1),
        confusion=confusion,
        resolution_counts=labeled["resolution"].value_counts(),
    )


# ------------------------------------------------------------------ scorecard
def majors_caught(
    alerts: pd.DataFrame, records: pd.DataFrame, cls: ClassifierConfig, ev: EvaluationConfig
) -> pd.Series:
    """Recorded majors each page-level family fired for, in time to page (protection test)."""
    majors = records[records["kind"] == "major"]
    starts = (majors["start"] - cls.major_lookback_min).to_numpy()
    ends = (majors["start"] + ev.page_deadline_min).to_numpy()
    pages = alerts[alerts["severity"] == Severity.P1]
    caught = {
        family: int((count_in_windows(np.sort(group["minute"].to_numpy()), starts, ends) > 0).sum())
        for family, group in pages.groupby("family", observed=True)
    }
    return pd.Series(caught, dtype=int).reindex(alerts["family"].cat.categories, fill_value=0)


def _recommend(row: pd.Series, cls: ClassifierConfig) -> Recommendation:
    if row["protected"]:
        return Recommendation.KEEP_PROTECTED
    if row["useful_share"] >= cls.keep_min_useful_share:
        return Recommendation.KEEP
    if row["flapping_share"] >= cls.dominant_share:
        return Recommendation.RETUNE
    if row["transient_share"] >= cls.dominant_share:
        return Recommendation.ADD_PERSISTENCE
    if row["useful_share"] > 0:
        return Recommendation.DEMOTE
    return Recommendation.RETIRE


def rule_scorecard(
    labeled: pd.DataFrame, records: pd.DataFrame, period: Period, cls: ClassifierConfig, ev: EvaluationConfig
) -> pd.DataFrame:
    """Per logical rule (all copies together): label mix, catches and a recommendation."""
    window = labeled[period.contains(labeled["minute"])]
    in_period = records[period.contains(records["start"])]
    counts = pd.crosstab(window["family"], window["label"]).reindex(columns=[lbl.value for lbl in Label], fill_value=0)
    card = pd.DataFrame(index=counts.index)
    card["metric"] = window.groupby("family", observed=True)["metric"].first()
    card["level"] = window.groupby("family", observed=True)["level"].first().astype(str)
    card["legacy_severity"] = window.groupby("family", observed=True)["severity"].first().astype(int)
    card["copies"] = window.groupby("family", observed=True)["copy"].nunique()
    card["alerts_per_day"] = counts.sum(axis=1) / period.days
    non_duplicate = (counts.sum(axis=1) - counts[Label.DUPLICATE.value]).clip(lower=1)
    card["duplicate_share"] = counts[Label.DUPLICATE.value] / counts.sum(axis=1).clip(lower=1)
    card["useful_share"] = counts[Label.USEFUL.value] / non_duplicate
    card["flapping_share"] = counts[Label.FLAPPING.value] / non_duplicate
    card["transient_share"] = counts[Label.TRANSIENT.value] / non_duplicate
    card["operator_useful_rate"] = window.groupby("family", observed=True)["operator_rating"].mean()
    card["majors_caught"] = majors_caught(window, in_period, cls, ev).reindex(card.index, fill_value=0)
    card["protected"] = (card["legacy_severity"] == Severity.P1) & (card["majors_caught"] > 0)
    card["recommendation"] = [_recommend(row, cls).value for _, row in card.iterrows()]
    return card.reset_index(names="family")
