"""Rule routing, the weekly feedback loop's guard rails, and the legacy rule set."""

from __future__ import annotations

import pandas as pd

from omen.classify import Recommendation
from omen.config import FeedbackConfig, OmenConfig, Severity
from omen.data import AppProfile
from omen.feedback import review_decision
from omen.policy import policy_from_scorecard, tier_for
from omen.simulate import CRIT, WARN, Knobs, legacy_rules

FEEDBACK = FeedbackConfig()


def test_superseded_rules_are_downgraded_never_deleted() -> None:
    assert tier_for(Recommendation.RETUNE, Severity.P2) == Severity.P3
    assert tier_for(Recommendation.DEMOTE, Severity.P1) == Severity.P2
    assert tier_for(Recommendation.KEEP_PROTECTED, Severity.P1) == Severity.P1


def test_policy_marks_protected_rules_from_the_scorecard() -> None:
    card = pd.DataFrame(
        [
            {
                "family": "A.cpu.crit",
                "legacy_severity": 1,
                "metric": 0,
                "protected": True,
                "recommendation": Recommendation.KEEP_PROTECTED.value,
            },
            {
                "family": "A.cpu.warn",
                "legacy_severity": 2,
                "metric": 0,
                "protected": False,
                "recommendation": Recommendation.RETUNE.value,
            },
        ]
    )
    policy = policy_from_scorecard(card)
    assert policy.protected == frozenset({"A.cpu.crit"})
    assert policy.tier == {"A.cpu.crit": Severity.P1, "A.cpu.warn": Severity.P3}


def test_feedback_never_demotes_a_protected_rule() -> None:
    decision, tier, _ = review_decision(Severity.P1, usefulness=0.0, protected=True, cfg=FEEDBACK)
    assert decision.startswith("keep") and tier == Severity.P1


def test_page_changes_always_need_two_human_approvers() -> None:
    decision, tier, approver = review_decision(Severity.P1, usefulness=0.02, protected=False, cfg=FEEDBACK)
    assert decision == "propose demotion" and tier == Severity.P2
    assert "app owner" in approver and "never automatic" in approver


def test_useful_dashboard_rule_is_proposed_for_promotion() -> None:
    decision, tier, approver = review_decision(Severity.P3, usefulness=0.7, protected=False, cfg=FEEDBACK)
    assert decision == "propose promotion" and tier == Severity.P2 and approver == "SRE owner"


def test_legacy_rules_have_warn_below_crit_and_intentional_copies() -> None:
    cfg = OmenConfig().simulation
    app = AppProfile("A", 900, 4, 7, 22, 99.4, "High")
    rules = legacy_rules(app, Knobs(warn_margin=0.5, spikes_per_day=1, minors_per_day=1, ramp_mean_min=20), cfg)
    assert len(rules) == 6  # 3 metrics x (warn, crit)
    by_metric = {(rule.metric, rule.level): rule for rule in rules}
    for metric in range(3):
        assert by_metric[(metric, WARN)].threshold < by_metric[(metric, CRIT)].threshold
        assert by_metric[(metric, CRIT)].severity == Severity.P1
    assert {rule.copies for rule in rules} == {cfg.copies_per_rule["A"]}
