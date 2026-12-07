"""Engine safety rules (T3) and failure behaviour (T6) on small synthetic inputs."""

from __future__ import annotations

from dataclasses import replace

import numpy as np
import pandas as pd

from omen.config import EngineParams, EngineSettings, Severity
from omen.detectors import SeasonalBaseline, page_condition, persistent
from omen.engine import MULTI_METRIC, Telemetry

from helpers import LEVEL, NO_ALERTS, legacy_alerts, make_engine, make_policy, quiet_values, run

CPU, LATENCY, ERRORS = 0, 1, 2


def _signals(rows: list[tuple[int, int, int, int]]) -> pd.DataFrame:
    """(start, end, severity, metric) -> a signals frame."""
    frame = pd.DataFrame(rows, columns=["start", "end", "severity", "metric"])
    return frame.assign(detector="test", protected=False, origin="omen")


# ----------------------------------------------------------------- persistence
def test_persistence_ignores_blips_and_confirms_sustained_breaches() -> None:
    mask = np.zeros(40, dtype=bool)
    mask[5:8] = True  # 3-minute blip
    mask[20:30] = True  # 10-minute breach
    fired = persistent(mask, window=5, fraction=0.8)
    assert not fired[:20].any()
    assert fired[23]  # 4 of the last 5 minutes abnormal
    assert not fired[22]


def test_short_breach_does_not_ticket_but_sustained_one_does(baseline, settings, params) -> None:
    engine = make_engine(baseline, settings)
    values = quiet_values()
    values[100:103, CPU] = LEVEL + 8  # 3 minutes: transient
    values[300:330, CPU] = LEVEL + 5  # 30 minutes: real
    notes = run(engine, Telemetry(values), NO_ALERTS, params).notifications
    assert list(notes["minute"]) == [303]
    assert notes["severity"].tolist() == [Severity.P2]


# ---------------------------------------------------------------- corroboration
def test_page_needs_two_metrics_or_one_extreme(params) -> None:
    settings = EngineSettings()
    z = np.zeros((20, 3))
    missing = np.zeros_like(z, dtype=bool)
    z[:, CPU] = 7  # one metric at page level only
    assert not page_condition(z, missing, params, settings).any()
    z[:, LATENCY] = 7  # second metric agrees
    assert page_condition(z, missing, params, settings)[-1]
    z = np.zeros((20, 3))
    z[:, ERRORS] = 12  # one extreme metric
    assert page_condition(z, missing, params, settings)[-1]


def test_corroboration_fails_open_when_a_metric_is_missing(params) -> None:
    z = np.zeros((20, 3))
    z[:, CPU] = 7
    missing = np.zeros_like(z, dtype=bool)
    missing[:, LATENCY] = True
    assert page_condition(z, missing, params, EngineSettings())[-1]


# --------------------------------------------------------------------- grouping
def test_grouping_sends_one_notification_and_escalates_when_worse(baseline, settings) -> None:
    engine = make_engine(baseline, settings)
    signals = _signals(
        [
            (10, 15, Severity.P2, CPU),
            (20, 25, Severity.P2, CPU),  # same symptom, within the gap: grouped
            (30, 40, Severity.P1, MULTI_METRIC),  # worsens to a corroborated page: escalate
            (35, 45, Severity.P1, MULTI_METRIC),  # no further change: grouped
        ]
    )
    notes = engine.group(signals, start_minute=0)
    assert notes["kind"].tolist() == ["open", "escalation"]
    assert notes["severity"].tolist() == [Severity.P2, Severity.P1]


def test_one_incident_pages_once_with_at_most_one_escalation(baseline, settings) -> None:
    """App C regression: crit rules on two metrics, then corroboration, used to page three times."""
    engine = make_engine(baseline, settings)
    signals = _signals(
        [
            (100, 101, Severity.P1, ERRORS),  # error-rate crit rule
            (103, 104, Severity.P1, LATENCY),  # latency crit rule, different metric: same incident
            (110, 140, Severity.P1, MULTI_METRIC),  # corroborated page: worse, the one escalation
            (115, 116, Severity.P1, CPU),  # cpu crit rule: still the same incident
        ]
    )
    notes = engine.group(signals, start_minute=0)
    assert notes["kind"].tolist() == ["open", "escalation"]
    assert (notes["kind"] == "open").sum() == 1


def test_ticket_then_page_escalates_once_and_never_again(baseline, settings) -> None:
    engine = make_engine(baseline, settings)
    signals = _signals(
        [
            (10, 30, Severity.P2, LATENCY),
            (12, 13, Severity.P1, ERRORS),  # first page: escalates the open ticket
            (20, 40, Severity.P1, MULTI_METRIC),  # worse again, but the escalation is spent
        ]
    )
    notes = engine.group(signals, start_minute=0)
    assert notes["kind"].tolist() == ["open", "escalation"]
    assert notes["severity"].tolist() == [Severity.P2, Severity.P1]


def test_unrelated_symptom_is_not_masked_by_an_open_problem(baseline, settings) -> None:
    engine = make_engine(baseline, settings)
    notes = engine.group(_signals([(10, 15, Severity.P2, CPU), (12, 20, Severity.P2, ERRORS)]), start_minute=0)
    assert notes["kind"].tolist() == ["open", "open"]


def test_intentional_duplicate_copies_merge_into_one_notification(baseline, settings, params) -> None:
    engine = make_engine(baseline, settings)
    alerts = legacy_alerts([(200, "X.cpu.crit", 0), (201, "X.cpu.crit", 1), (202, "X.cpu.crit", 2)])
    result = run(engine, Telemetry(quiet_values()), alerts, params)
    assert len(result.notifications) == 1
    assert (result.signals["detector"] == "rule:X.cpu.crit").sum() == 3  # every copy still detects


def test_superseded_rule_goes_to_dashboard_not_to_a_human(baseline, settings, params) -> None:
    engine = make_engine(baseline, settings)
    result = run(engine, Telemetry(quiet_values()), legacy_alerts([(200, "X.cpu.warn", 0)]), params)
    assert result.notifications.empty
    assert result.dashboard["detector"].tolist() == ["rule:X.cpu.warn"]


# --------------------------------------------------- protection and maintenance
def test_protected_rule_is_never_suppressed_by_maintenance(baseline, settings, params) -> None:
    policy = make_policy(protected=frozenset({"X.cpu.crit", "X.latency.warn"}))
    engine = make_engine(baseline, settings, policy)
    calendar = np.ones(600, dtype=bool)
    alerts = legacy_alerts([(200, "X.latency.warn", 0)])
    notes = run(engine, Telemetry(quiet_values(), maintenance=calendar), alerts, params).notifications
    assert notes["minute"].tolist() == [200]


def test_maintenance_holds_tickets_but_never_pages(baseline, settings) -> None:
    engine = make_engine(baseline, settings)
    calendar = np.zeros(600, dtype=bool)
    calendar[100:400] = True
    signals = _signals([(150, 160, Severity.P2, CPU), (200, 210, Severity.P1, MULTI_METRIC)])
    telemetry = Telemetry(quiet_values(), maintenance=calendar)
    prepared = engine.prepare(telemetry, NO_ALERTS)
    held = engine.apply_maintenance(signals, prepared)
    assert held["severity"].tolist() == [Severity.P3, Severity.P1]


def test_maintenance_releases_a_ticket_that_outlasts_the_hold(baseline, settings) -> None:
    engine = make_engine(baseline, settings)
    calendar = np.zeros(600, dtype=bool)
    calendar[100:400] = True
    prepared = engine.prepare(Telemetry(quiet_values(), maintenance=calendar), NO_ALERTS)
    released = engine.apply_maintenance(_signals([(150, 300, Severity.P2, CPU)]), prepared)
    assert released["severity"].tolist() == [Severity.P2]
    assert released["start"].tolist() == [150 + settings.maintenance_max_hold_min]


# -------------------------------------------------------------- T6: data faults
def test_telemetry_gap_raises_data_missing_never_silence(baseline, settings, params) -> None:
    engine = make_engine(baseline, settings)
    values = quiet_values()
    values[100:200, LATENCY] = np.nan
    notes = run(engine, Telemetry(values), NO_ALERTS, params).notifications
    gap = notes[notes["detector"] == "data-missing:latency"]
    assert gap["minute"].tolist() == [100 + settings.gap_minutes - 1]


def test_data_missing_is_not_grouped_into_an_open_problem(baseline, settings, params) -> None:
    engine = make_engine(baseline, settings)
    values = quiet_values()
    values[90:200, LATENCY] = LEVEL + 5  # open latency problem first
    values[110:200, LATENCY] = np.nan  # then the metric goes dark
    notes = run(engine, Telemetry(values), NO_ALERTS, params).notifications
    assert "data-missing:latency" in set(notes["detector"])


def test_stale_readings_are_treated_as_missing(baseline, settings, params) -> None:
    engine = make_engine(baseline, settings)
    lag = np.zeros((600, 3))
    lag[100:200, ERRORS] = settings.stale_after_min + 5
    notes = run(engine, Telemetry(quiet_values(), lag_minutes=lag), NO_ALERTS, params).notifications
    assert "data-missing:error_rate" in set(notes["detector"])


def test_cold_start_falls_back_to_legacy_static_thresholds(history, settings, params) -> None:
    one_day = np.arange(24 * 60)
    cold = SeasonalBaseline.fit(history[one_day], one_day, replace(settings, baseline_min_samples=240))
    assert not cold.ready.any()
    engine = make_engine(cold, settings)
    alerts = legacy_alerts([(200, "X.cpu.warn", 0)])  # routed to P3 when warm
    notes = run(engine, Telemetry(quiet_values()), alerts, params).notifications
    assert notes["severity"].tolist() == [Severity.P2]


def test_watchdog_switches_to_legacy_and_catches_a_major_in_the_outage(baseline, settings, params) -> None:
    engine = make_engine(baseline, settings)
    heartbeat = np.ones(600, dtype=bool)
    heartbeat[100:300] = False
    values = quiet_values()
    values[150:250, [LATENCY, ERRORS]] = LEVEL + 20  # major incident while Omen is down
    alerts = legacy_alerts([(150, "X.cpu.crit", 0), (151, "X.cpu.crit", 1), (160, "X.cpu.warn", 0)])
    notes = run(engine, Telemetry(values, heartbeat=heartbeat), alerts, params).notifications
    degraded = notes[notes["kind"] == "degraded"]
    assert degraded["minute"].tolist() == [100 + settings.watchdog_timeout_min]
    pages = notes[(notes["severity"] == Severity.P1) & (notes["kind"] != "degraded")]
    assert pages["minute"].min() == 150  # buffered legacy page replayed, nothing lost
    assert "corroborated" not in set(notes["detector"])  # Omen's own logic was down


def test_engine_is_deterministic(baseline, settings, params: EngineParams) -> None:
    engine = make_engine(baseline, settings)
    values = quiet_values()
    values[300:330, CPU] = LEVEL + 5
    first = run(engine, Telemetry(values), NO_ALERTS, params).notifications
    second = run(engine, Telemetry(values), NO_ALERTS, params).notifications
    pd.testing.assert_frame_equal(first, second)


def test_first_page_is_never_blocked_by_a_spent_ticket_escalation(baseline, settings) -> None:
    """Ticket, then spreads to several metrics (escalation spent), then a real page arrives."""
    engine = make_engine(baseline, settings)
    signals = _signals(
        [
            (10, 40, Severity.P2, CPU),
            (15, 40, Severity.P2, MULTI_METRIC),  # spreading: uses the ticket-level escalation
            (20, 40, Severity.P1, MULTI_METRIC),  # first page: must still go out
            (25, 40, Severity.P1, LATENCY),  # same incident: no second page
        ]
    )
    notes = engine.group(signals, start_minute=0)
    assert (notes["severity"] == Severity.P1).sum() == 1
    assert notes["minute"].tolist() == [10, 15, 20]
