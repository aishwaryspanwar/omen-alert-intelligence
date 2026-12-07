"""Table insights, pilot pick, labelling, scoring and the shared window helpers."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from omen.classify import Label, assign_labels, resolve_evidence
from omen.config import ClassifierConfig, EvaluationConfig, Period, PilotSelectionConfig, Severity
from omen.data import AppTableError, load_app_table
from omen.evaluate import score_stream
from omen.feedback import auc
from omen.insights import PORTFOLIO, compute_insights
from omen.intervals import count_prior_within, first_in_window, runs
from omen.pilot_selection import select_pilots


@pytest.fixture(scope="module")
def insights() -> pd.DataFrame:
    return compute_insights(load_app_table())


# ------------------------------------------------------------ insights / pilot
def test_insights_follow_the_brief_formulas(insights: pd.DataFrame) -> None:
    app_a = insights.loc["A"]
    assert app_a["noise_per_day"] == pytest.approx(864)
    assert app_a["downtime_min_per_month"] == pytest.approx(259.2)  # (100 - 99.4) * 43,200 / 100
    assert app_a["incidents_in_pilot"] == pytest.approx(7 * 56 / 30)
    assert insights.loc[PORTFOLIO, "noise_per_day"] == pytest.approx(3340)


def test_pilot_pick_is_a_and_c_and_robust(insights: pd.DataFrame) -> None:
    selection = select_pilots(insights, PilotSelectionConfig())
    assert set(selection.picks) == {"A", "C"}
    assert selection.stable_share == 1.0


def test_bad_table_fails_loudly(tmp_path) -> None:
    path = tmp_path / "apps.csv"
    path.write_text("app,alerts_per_day\nA,10\n")
    with pytest.raises(AppTableError, match="missing columns"):
        load_app_table(path)
    with pytest.raises(AppTableError, match="not found"):
        load_app_table(tmp_path / "absent.csv")


# -------------------------------------------------------------------- labelling
def test_labels_follow_precedence() -> None:
    cfg = ClassifierConfig()
    # minute, source (family*copies + copy), metric, recorded issue, useful side
    rows = np.array(
        [
            (100, 0, 0, -1, False),  # rule 0 copy 0: one-off -> transient
            (101, 1, 0, -1, False),  # rule 0 copy 1, 1 min later -> duplicate
            (500, 2, 1, -1, False),  # rule 1 fires ...
            (510, 2, 1, -1, False),  # ... and re-fires within 30 min -> flapping
            (900, 4, 2, 7, True),  # first alert of issue 7 -> useful
            (902, 6, 0, 7, True),  # another rule, same issue, soon after -> duplicate
        ]
    )
    labels = assign_labels(rows[:, 0], rows[:, 1], rows[:, 2], rows[:, 3], rows[:, 4].astype(bool), cfg)
    assert labels.tolist() == [
        Label.TRANSIENT.value,
        Label.DUPLICATE.value,
        Label.FLAPPING.value,
        Label.FLAPPING.value,
        Label.USEFUL.value,
        Label.DUPLICATE.value,
    ]


def test_evidence_resolution_records_win_and_lone_votes_are_overruled() -> None:
    cfg = ClassifierConfig()
    minutes = np.array([10, 500, 1000, 1005])
    record_issue = np.array([3, -1, -1, -1])
    rating = np.array([0.0, 1.0, 1.0, 1.0])
    useful, resolution = resolve_evidence(minutes, record_issue, rating, cfg)
    assert useful.tolist() == [True, False, True, True]  # 1000/1005 corroborate each other
    assert "records win" in resolution[0]
    assert "lone operator vote" in resolution[1]


# ---------------------------------------------------------------------- scoring
def test_score_stream_counts_pages_warning_and_noise() -> None:
    issues = pd.DataFrame(
        [
            {"kind": "major", "precursor_start": 100, "start": 130, "end": 200},
            {"kind": "minor", "precursor_start": 400, "start": 400, "end": 420},
        ]
    )
    minutes = np.array([50, 110, 125, 405, 800])
    severity = np.array([Severity.P2, Severity.P2, Severity.P1, Severity.P2, Severity.P1])
    sources = np.array(["a", "b", "c", "d", "e"])
    score = score_stream(minutes, severity, sources, issues, Period("t", 0, 1440), EvaluationConfig())
    assert score.majors_paged == 1
    assert score.page_lead_min.tolist() == [5]
    assert score.lead_min.tolist() == [20]
    assert score.minor_recall == 1.0
    assert score.non_actionable == 2  # minutes 50 and 800
    assert score.false_pages == 1
    assert score.pages_per_major.tolist() == [1]


def test_useful_lead_ignores_rules_that_also_fire_when_nothing_is_wrong() -> None:
    day = 1440
    major_start = 5 * day
    issues = pd.DataFrame(
        [{"kind": "major", "precursor_start": major_start - 30, "start": major_start, "end": major_start + 60}]
    )
    # "chatty" fires 25 min before impact, but also at the same time of day the day before
    minutes = np.array([major_start - 25 - day, major_start - 25, major_start - 8])
    severity = np.array([Severity.P2, Severity.P2, Severity.P1])
    sources = np.array(["chatty", "chatty", "quiet"])
    score = score_stream(minutes, severity, sources, issues, Period("t", 0, 10 * day), EvaluationConfig())
    assert score.lead_min.tolist() == [25]  # raw lead credits the chatty rule
    assert score.useful_lead_min.tolist() == [8]  # useful lead only trusts the quiet one
    assert score.placebo_warned == 1


# ---------------------------------------------------------------------- helpers
def test_runs_and_windows() -> None:
    starts, ends = runs(np.array([0, 1, 1, 0, 1], dtype=bool))
    assert starts.tolist() == [1, 4] and ends.tolist() == [3, 5]
    first = first_in_window(np.array([5, 20, 40]), np.array([0, 21, 50]), np.array([10, 45, 60]))
    assert first[:2].tolist() == [5, 40] and np.isnan(first[2])


def test_count_prior_within_respects_groups_and_window() -> None:
    groups = np.array([0, 0, 0, 1])
    keys = np.array([0.0, 3.0, 20.0, 1.0])
    assert count_prior_within(groups, keys, window=5).tolist() == [0, 1, 0, 0]


def test_auc_is_one_for_a_perfect_ranking() -> None:
    assert auc(np.array([0.1, 0.4, 0.8, 0.9]), np.array([0, 0, 1, 1])) == 1.0
