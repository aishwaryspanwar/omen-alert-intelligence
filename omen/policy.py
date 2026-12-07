"""How each legacy rule is routed by Omen, derived from the T2 scorecard.

Downgrade before delete: no rule is removed. Superseded rules drop to P3 (dashboard),
where they stay visible and can be promoted back by the weekly feedback review.
"""

from __future__ import annotations

from dataclasses import dataclass

import pandas as pd

from omen.classify import Recommendation
from omen.config import Severity

SUPERSEDED = {Recommendation.RETUNE, Recommendation.ADD_PERSISTENCE, Recommendation.RETIRE}


@dataclass(frozen=True)
class RulePolicy:
    tier: dict[str, Severity]  # family -> tier Omen routes it to
    legacy_severity: dict[str, Severity]
    metric: dict[str, int]
    protected: frozenset[str]  # caught a major historically: never suppressed, only grouped

    @classmethod
    def passthrough(cls, legacy_severity: dict[str, Severity], metric: dict[str, int]) -> RulePolicy:
        """Every rule keeps its legacy tier: used for cold start and watchdog fallback."""
        return cls(dict(legacy_severity), dict(legacy_severity), dict(metric), frozenset())


def tier_for(recommendation: Recommendation, legacy: Severity) -> Severity:
    if recommendation in SUPERSEDED:
        return Severity.P3
    if recommendation is Recommendation.DEMOTE:
        return Severity(min(legacy + 1, Severity.P3))
    return legacy


def policy_from_scorecard(scorecard: pd.DataFrame) -> RulePolicy:
    legacy = {row.family: Severity(row.legacy_severity) for row in scorecard.itertuples()}
    return RulePolicy(
        tier={
            row.family: tier_for(Recommendation(row.recommendation), legacy[row.family])
            for row in scorecard.itertuples()
        },
        legacy_severity=legacy,
        metric={row.family: int(row.metric) for row in scorecard.itertuples()},
        protected=frozenset(scorecard.loc[scorecard["protected"], "family"]),
    )
