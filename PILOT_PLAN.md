# Omen pilot plan: apps A and C, 8 weeks

*Omen: fewer alerts, earlier warnings, zero missed incidents.*

This plan covers T5 (metrics), O4 (two apps, 8 weeks) and the operating model. **Realistic expectation:** simulated results are an upper bound; the target for the real pilot is a 40-70% reduction in non-actionable alerts. The weekly metric pack can be viewed in `results/dashboard.html`. The numbers in it come from `results/` and are **simulated**: the shadow test replays the last 8 weeks of a simulated year that was calibrated to the brief's table. Pilot data will replace them.

## 1. Scope and why

| | App A | App C |
|---|---|---|
| Why chosen | High criticality, 864 noise alerts/day, worst availability (259 downtime min/month), most incidents (13.1 expected in 8 weeks) | High criticality, most noise of all apps (1,176/day, 35% of portfolio noise), shortest warning (10 min) |
| Pilot score (0-100) | 86.8 | 89.0 |
| Expected majors in 8 weeks | 13.1 | 9.3 |

Together A and C hold 61% of all non-actionable alerts, so the pilot is where the noise is. They have enough incidents (about 22 in 8 weeks) to test "no missed incidents", and they are High criticality, so the strictest safety rules get exercised. The pick holds under every ±10-point weight change (`results/pilot_sensitivity.csv`). F is the next High-criticality app, but it has a fifth of C's noise, so it is the first candidate for the roll-out after the pilot.

## 2. Timeline

Shadow mode first: in weeks 1-2 Omen runs beside the legacy alerts and notifies nobody. From week 3 each layer goes live only after it has passed its gate in shadow mode.

| Week | What goes live | Gate to move on |
|---|---|---|
| 1-2 | **Baseline, labelling, shadow mode.** Freeze a copy of the legacy rules. Label 10 months of history (useful / duplicate / flapping / transient). Agree the protected-rule list (page rules that caught a major). Omen runs in shadow on both apps. | Labels reviewed by app on-call. Every shadow major paged within 10 min. |
| 3-4 | **Quick win: merge the intentional duplicate copies.** Each logical rule notifies once; every copy keeps detecting (redundancy kept). | No missed major. Non-actionable alerts down ≥ 40% (O1). |
| 5-6 | **Seasonal thresholds + persistence, with grouping.** Warn-level static rules drop to the dashboard (P3, nothing deleted) and are replaced by the seasonal detectors. Corroborated pages, maintenance holds and grouping go live (pages app-wide, tickets by symptom: one incident, one page). | Minor-issue recall ≥ 95%, false pages ≤ 0.5/day, no missed major. |
| 7-8 | **Early warning live** (trend projection → predictive page on A and C). Review, then go / no-go. | O1-O3 met for the full 8 weeks; rollback criteria never triggered. |

**One deliberate change from the brief's suggested order:** grouping moves from weeks 3-4 to weeks 5-6. The staged replay shows why. Grouping legacy alerts *without* the seasonal detectors masks real issues inside noisy problems: minor-issue recall falls to 90% on A and 89% on C (stage 2 below). Grouping is safe only together with detectors that do not flap.

## 3. Prioritisation: noise removed, effort and risk

Measured by replaying the 8 test weeks one layer at a time (`results/rollout_stages.csv`, simulated):

| Stage | A: non-actionable/day | A: reduction | C: reduction | Minor recall A / C | Effort | Risk | Priority |
|---|---|---|---|---|---|---|---|
| 0 Legacy as-is | 862.8 | - | - | 100% / 100% | - | - | - |
| 1 Merge duplicate copies | 167.0 | 80.6% | 85.6% | 100% / 100% | Low (config only) | Low (copies still detect) | **1st: quick win, meets O1 by itself** |
| 2 + Group into problems (legacy only) | 40.0 | 95.4% | 96.6% | 89.7% / 88.9% | Low | **High: masks minors** | Only together with stage 3 |
| 3 + Seasonal thresholds + persistence | 1.45 | 99.8% | 99.8% | 94.9% / 100% | Medium | Medium | 2nd: useful lead A 4 → 10 min, C 1 → 3 |
| 4 + Early warning and joint notice | 1.46 | 99.8% | 99.8% | 94.9% / 100% | Medium | Low (pages on High-criticality apps only) | 3rd: little extra on these apps; keep for longer precursors |

Ranking rule: (noise removed per day) ÷ (effort × risk), and quick wins first. Stage 1 alone removes about 700 alerts/day on A and about 1,020/day on C for a configuration change.

## 4. Metrics, measured weekly

Each metric is compared with the frozen legacy baseline for the same week. Shadow-mode weeks score both streams side by side.

| Metric | Definition | Target | Simulated test result (A / C) |
|---|---|---|---|
| Alert volume | Notifications (P1+P2) per day | Report, no target | 3.1 / 3.1 (legacy 902 / 1,222) |
| **Non-actionable reduction** (O1) | 1 − Omen non-actionable/day ÷ legacy non-actionable/day | ≥ 40% (realistic pilot range 40-70%) | 99.8% / 99.8% (simulated upper bound) |
| **Actionable %** (precision) | Notifications inside an incident or ticket window | Up week on week | 52% / 29% (legacy 4.4% / 2.1%) |
| **Missed critical incidents** (O2) | Majors with no page within 10 min of impact, vs legacy | 0 extra vs legacy; 100% paged | 0 extra; 13/13 and 7/7 paged |
| **Warning lead time** (O3) | Impact start − first page (and − first notification); median and distribution | Median page lead ≥ legacy | 7 vs 4 min / 1 vs 1 min |
| **Useful lead time** (O3) | Lead from rules/detectors that were quiet in the same window 1-3 days earlier (placebo check); none = 0 | ≥ legacy useful lead | 10 vs 4 min / 3 vs 1 min |
| Pages per incident | Pages from first page to incident end | ≤ 2 (one page + one escalation) | max 2 / 2 |
| **False pages** per day | Pages outside any issue window | ≤ 0.5 | 0.23 / 0.14 |
| Minor-issue recall | Minor issues with any notification | ≥ 95% | 94.9% (37/39) / 100% (18/18) |
| **Duplicate rate** | Share of alerts labelled duplicate (legacy) → copies merged per notification (Omen) | Down | 81% / 85% of legacy alerts are duplicates |
| **Operator usefulness** score | Mean "was this useful?" rating per rule and per Omen detector | Up; any rule < 10% reviewed | Warn rules 5-8%, crit rules 65-80% |
| **MTTA / MTTR** | Time to acknowledge / resolve, from the incident tool | Not worse than baseline | Not simulated: needs real paging data |
| **Telemetry-gap** alerts | "Data missing" notifications (gaps, stale data) | Every gap ≥ 3 min alerts; trend down | Gap and stale tests both alert in 2 min |
| **Fallback** activations | Watchdog degraded notices, cold-start fallbacks | 0 unplanned; each one reviewed | Outage drill: notice in 2 min, major still paged |

A note on reading these: 8 weeks hold only about 40 minor issues on A, so one miss moves recall by 2.6 points. The 94.9% on A is 2 misses, both mild CPU issues inside the 2 am batch window (README §7). In weeks 5-6, add batch-job telemetry (job runtime, queue depth) so Omen can separate "the batch is slow" from "the batch hides a problem". Report recall with its count and a 95% Wilson interval, and judge the go / no-go on the pooled 8 weeks, not on a single week.

## 5. Go / no-go and rollback

**Go (extend to more apps)**, all of these over the 8 weeks:
- O1: non-actionable alerts down ≥ 40% on both apps.
- O2: zero majors missed that legacy would have caught; 100% of majors paged within 10 min.
- O3: median page lead not worse than legacy.
- False pages ≤ 0.5/day; minor-issue recall ≥ 95% pooled, with every miss root-caused.

**Rollback triggers** (the owner can act on these alone; no committee):
- **Any missed critical incident attributable to the new logic → revert that change within 24 h**, and move the affected rule back to its legacy tier.
- False pages > 1/day for 3 consecutive days → revert the last change to the page layer.
- Minor-issue recall < 90% in any week → stop maintenance holds and grouping for that app until reviewed.
- Omen heartbeat lost > 2 min → automatic: the watchdog falls back to deduplicated legacy rules and sends a "degraded" notice.

Rollback is cheap by design: nothing is deleted, demoted rules sit at P3, and the legacy configuration is frozen in week 1.

## 6. Operating model

| Role | Who | Responsibilities |
|---|---|---|
| **SRE owner** (pilot lead) | 1 SRE, about 30% of their time | Runs Omen, owns the change log, chairs the weekly review, can roll back alone |
| **App on-call** (A and C) | Existing rotations | Rate alerts ("useful?" one click), flag misses, attend the weekly review |
| **Approver for rule changes** | App owner (service lead) | Approves every tier change; **P1 changes need SRE owner + app owner and are never automatic** |
| Data / analytics | Shared, a few hours a week | Weekly metric pack, label audit |

- **Weekly feedback review (30 min).** The job in `omen/feedback.py` proposes demotions (usefulness < 10% with ≥ 20 ratings over 4 weeks) and promotions (≥ 50%). Humans decide. Protected rules are never proposed for demotion. Week-by-week evidence is in `results/feedback_weekly_review.csv`.
- **Change log.** Every rule or threshold change gets: date, rule, old → new tier, evidence (ratings, scorecard row), approver, rollback note. No change is made without an entry.
- **Maintenance calendar.** Owned by the app teams. Each window declares its expected symptoms (default: CPU, latency). Tickets on those metrics are held for at most 20 minutes; pages are never held.
- **Escalation path.** P1 pages go to app on-call (as today). P2 tickets go to the team queue, worked in hours. P3 stays on the dashboard only. "Data missing" and "degraded" notices go to the SRE owner.
