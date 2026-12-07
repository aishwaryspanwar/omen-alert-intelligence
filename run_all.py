"""Run the whole Omen pipeline: `python run_all.py`.

Table insights -> pilot choice -> calibrated simulation -> alert labelling ->
tuning on months 1-10 -> 8-week shadow test -> failure scenarios -> feedback loop ->
charts, metrics.json, report.md and a PASS/FAIL checklist.
"""

from __future__ import annotations

import sys
import time

import pandas as pd

from omen import plotting
from omen.classify import Label, classify_alerts, label_accuracy, rule_scorecard
from omen.config import RESULTS_DIR, TEST_PERIOD, TRAIN_PERIOD, OmenConfig
from omen.dashboard import write_dashboard
from omen.data import app_profiles, load_app_table
from omen.evaluate import AppContext, StreamScore, build_context, rollout_stages, shadow_test, tune
from omen.feedback import phase2_prototype, weekly_review
from omen.insights import compute_insights, log_insights
from omen.logs import configure_logging, get_logger
from omen.pilot_selection import select_pilots
from omen.policy import policy_from_scorecard
from omen.report import RunOutputs, build_checklist, format_checklist, write_metrics, write_report
from omen.resilience import run_scenarios
from omen.simulate import simulate_portfolio

log = get_logger("omen.run_all")


def _leads_frame(
    scores: dict[str, StreamScore], contexts: dict[str, AppContext], pilots: tuple[str, ...]
) -> pd.DataFrame:
    """Per-major warning times for the pilot apps, tidy for plotting and CSV."""
    frames = []
    for app in pilots:
        for system, score in (("legacy", contexts[app].legacy_test), ("Omen", scores[app])):
            for kind, values in score.leads().items():
                frames.append(pd.DataFrame({"app": app, "system": system, "kind": kind, "lead_min": values}))
    return pd.concat(frames, ignore_index=True)


def main() -> int:
    configure_logging()
    started = time.perf_counter()
    cfg = OmenConfig()
    RESULTS_DIR.mkdir(parents=True, exist_ok=True)

    table = load_app_table()
    insights = compute_insights(table)
    insights.to_csv(RESULTS_DIR / "calculations.csv", float_format="%.3f")
    log_insights(insights)

    selection = select_pilots(insights, cfg.pilot)
    selection.scores.to_csv(RESULTS_DIR / "pilot_scores.csv", float_format="%.3f")
    selection.sensitivity.to_csv(RESULTS_DIR / "pilot_sensitivity.csv", index=False, float_format="%.3f")
    pilots = selection.picks

    sims, calibration = simulate_portfolio(app_profiles(table), cfg)
    calibration.to_csv(RESULTS_DIR / "calibration.csv", index=False)

    accuracy, scorecards, contexts, label_shares = {}, [], {}, {}
    for name, sim in sims.items():
        labeled = classify_alerts(sim, cfg.classifier, cfg.evaluation)
        accuracy[name] = label_accuracy(labeled)
        label_shares[name] = labeled["label"].value_counts(normalize=True)
        card = rule_scorecard(labeled, sim.records, TRAIN_PERIOD, cfg.classifier, cfg.evaluation)
        scorecards.append(card.assign(app=name))
        contexts[name] = build_context(sim, policy_from_scorecard(card), cfg)
        log.info(
            "app %s: label accuracy %.1f%%, %d protected rules",
            name,
            100 * accuracy[name].accuracy,
            int(card["protected"].sum()),
        )
    scorecard_table = pd.concat(scorecards, ignore_index=True)
    scorecard_table.to_csv(RESULTS_DIR / "rule_scorecard.csv", index=False, float_format="%.4f")
    shares = pd.DataFrame(label_shares).T.reindex(columns=[label.value for label in Label]).fillna(0.0)
    shares.to_csv(RESULTS_DIR / "alert_classification.csv", float_format="%.4f")
    for name, acc in accuracy.items():
        acc.confusion.to_csv(RESULTS_DIR / f"label_confusion_{name}.csv")

    grid, chosen = tune({name: contexts[name] for name in pilots}, cfg)
    grid.to_csv(RESULTS_DIR / "tuning_grid.csv", index=False, float_format="%.4f")

    shadow = shadow_test(contexts, chosen, pilots, cfg)
    shadow.table.to_csv(RESULTS_DIR / "shadow_test.csv", index=False, float_format="%.4f")
    leads = _leads_frame(shadow.scores, contexts, pilots)
    leads.to_csv(RESULTS_DIR / "warning_times.csv", index=False)
    rollout = pd.concat([rollout_stages(contexts[name], chosen, cfg) for name in pilots], ignore_index=True)
    rollout.to_csv(RESULTS_DIR / "rollout_stages.csv", index=False, float_format="%.4f")

    scenarios = run_scenarios(contexts[pilots[0]], chosen, shadow.scores[pilots[0]], cfg)
    feedback = pd.concat(
        [weekly_review(name, sims[name].alerts, contexts[name].engine.policy, cfg.feedback) for name in pilots],
        ignore_index=True,
    )
    feedback.to_csv(RESULTS_DIR / "feedback_weekly_review.csv", index=False)
    phase2 = {name: phase2_prototype(sims[name].alerts, sims[name].maintenance, cfg.feedback) for name in pilots}
    phase2[pilots[0]].model.coefficients().to_csv(
        RESULTS_DIR / "phase2_coefficients.csv", index=False, float_format="%.4f"
    )

    lead_app = pilots[0]
    test_majors = sims[lead_app].issues[
        (sims[lead_app].issues["kind"] == "major") & TEST_PERIOD.contains(sims[lead_app].issues["start"])
    ]
    timeline = plotting.timeline_data(
        sims[lead_app], shadow.results[lead_app], test_majors.iloc[0], contexts[lead_app].prepared.z
    )
    timeline.metrics.to_csv(RESULTS_DIR / "timeline_metrics.csv", index=False)
    timeline.events.to_csv(RESULTS_DIR / "timeline_events.csv", index=False)
    pilot_table = shadow.table[shadow.table["pilot"]]
    charts = [
        plotting.pilot_scores(selection.scores, pilots, RESULTS_DIR / plotting.PILOT_SCORES),
        plotting.alerts_before_after(shadow.table, RESULTS_DIR / plotting.ALERTS_BEFORE_AFTER),
        plotting.tuning_tradeoff(grid, cfg.evaluation.min_minor_recall, RESULTS_DIR / plotting.TUNING_TRADEOFF),
        plotting.alert_classification(shares, RESULTS_DIR / plotting.ALERT_CLASSIFICATION),
        plotting.incident_timeline(timeline, RESULTS_DIR / plotting.INCIDENT_TIMELINE),
        plotting.warning_distribution(leads, RESULTS_DIR / plotting.WARNING_DISTRIBUTION),
        plotting.useful_lead(pilot_table, RESULTS_DIR / plotting.USEFUL_LEAD),
    ]

    outputs = RunOutputs(
        cfg=cfg,
        insights=insights,
        selection=selection,
        calibration=calibration,
        accuracy=accuracy,
        scorecards=scorecard_table,
        tuning_grid=grid,
        chosen=chosen,
        shadow=shadow,
        rollout=rollout,
        scenarios=scenarios,
        feedback=feedback,
        phase2=phase2,
        charts=charts,
    )
    checklist = build_checklist(outputs)
    write_metrics(outputs, checklist, RESULTS_DIR / "metrics.json")
    write_report(outputs, checklist, RESULTS_DIR / "report.md")
    dashboard = write_dashboard(RESULTS_DIR)

    print("\nOmen checklist (simulated data)\n" + format_checklist(checklist))
    log.info("dashboard: %s", dashboard)
    log.info("finished in %.0f s; outputs in %s", time.perf_counter() - started, RESULTS_DIR)
    return 0


if __name__ == "__main__":
    sys.exit(main())
