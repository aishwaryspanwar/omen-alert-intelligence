# Omen

**Omen: fewer alerts, earlier warnings, zero missed incidents.**

![Python 3.10](https://img.shields.io/badge/python-3.10-3776AB?logo=python&logoColor=white)
![tests: 38 passing](https://img.shields.io/badge/tests-38%20passing-2ea44f)
![ruff: clean](https://img.shields.io/badge/ruff-clean-2ea44f)
![typed](https://img.shields.io/badge/typing-annotated-blue)
![data: simulated](https://img.shields.io/badge/data-simulated-orange)

Omen is a vendor-neutral alerting engine that stays quiet on noise and pages early on real incidents. It is a working prototype built with Python, NumPy and pandas, and replayed in shadow mode against the current alerting.

## Results at a glance

Pilot apps A and C, last 8 weeks, shadow mode (simulated data).

|                                                 | Current alerting | Omen                              |
| ----------------------------------------------- | ---------------- | --------------------------------- |
| Alerts per day (A / C)                          | 902.1 / 1,221.9  | **3.1 / 3.1**                     |
| Non-actionable alerts cut (A / C)               | -                | **99.8% / 99.8%**                 |
| Critical incidents caught (paged within 10 min) | 20/20            | **20/20, zero extra missed**      |
| False pages per day (A / C)                     | 1.39 / 0.79      | **0.23 / 0.14**                   |
| Useful warning before impact, median (A / C)    | 4 / 1 min        | **10 / 3 min**                    |
| Most pages for one incident                     | -                | **2** (one page + one escalation) |

> **Simulated upper bound; real pilot target 40-70% reduction.**

**One incident: 203 current alerts in under 3 hours vs 2 Omen pages, the first 7 minutes before impact.**

![Incident timeline: current alerts vs Omen pages (simulated data)](results/chart_incident_timeline.png)
_Simulated data. App C, one major incident. Yellow: precursor; red: impact._

## The problem in numbers

From the brief's table ([results/calculations.csv](results/calculations.csv)):

- **3,580 alerts a day** across six apps; only 240 need a human.
- **93.3% is noise**: 3,340 non-actionable alerts a day.
- **Apps A and C produce 61.1% of all noise** (25.9% + 35.2%), so the pilot goes where the noise is.
- **Up to 7,056 noise alerts per critical incident** (app C), so on-call learns to ignore alerts.
- Meeting the 40% goal means **1,336 fewer non-actionable alerts a day** across the portfolio.

## How Omen works

- **Seasonal baseline:** what "normal" is per weekday or weekend hour (median and MAD), learned without planned-maintenance minutes.
- **Persistence:** a ticket only if a metric stays abnormal for several minutes; blips and flapping are filtered.
- **Corroborated pages:** page only when 2+ metrics agree, or one metric is extreme.
- **Early warning:** a steady multi-metric rise projected to reach page level pages ahead of impact; a joint early notice tickets when 2+ metrics are mildly raised together.
- **Grouping:** one notification per problem, plus at most one escalation; duplicate rule copies merge into one.
- **Maintenance windows:** hold tickets for at most 20 min; **never suppress pages**.
- **Protected rules:** page rules that caught past major incidents can be grouped, never suppressed.
- **Feedback loop:** weekly operator ratings _propose_ rule changes; a human approves, and page changes need two approvers.

```mermaid
flowchart LR
    M[Metrics: cpu, latency, error rate] --> B[Seasonal baseline: z-scores]
    B --> D[Detectors: persistence, corroboration, early warning]
    L[Current alert rules] --> D
    D --> G[Grouping and severity]
    G --> P1[P1 page]
    G --> P2[P2 ticket]
    G --> P3[P3 dashboard only]
    W{Omen heartbeat lost?} -->|yes, after 2 min| F[Fallback: deduplicated current rules + degraded notice]
    F --> P1
    F --> P2
```

## Brief coverage

| Requirement                                   | Result                                                                      | Where                                            |
| --------------------------------------------- | --------------------------------------------------------------------------- | ------------------------------------------------ |
| O1 Cut non-actionable alerts ≥ 40%            | **PASS**: A 99.8%, C 99.8%                                                  | [shadow_test.csv](results/shadow_test.csv)       |
| O2 No extra missed critical incidents         | **PASS**: 20/20 paged, 0 extra missed                                       | [shadow_test.csv](results/shadow_test.csv)       |
| O3 Useful warning before incidents            | **PASS**: page lead A 7 vs 4 min, C 1 vs 1; useful lead A 10 vs 4, C 3 vs 1 | [warning_times.csv](results/warning_times.csv)   |
| O4 ≤ 2 apps, 8 weeks                          | **PASS**: A + C, 56 days                                                    | [PILOT_PLAN.md](PILOT_PLAN.md)                   |
| T1 Pilot selection                            | **PASS**: C 89.0, A 86.8; stable in 10/10 weight shifts                     | [pilot_scores.csv](results/pilot_scores.csv)     |
| T2 Useful / noisy / duplicate alerts          | **PASS**: 97.2-98.3% useful-vs-noise accuracy                               | [rule_scorecard.csv](results/rule_scorecard.csv) |
| T3 Improved, vendor-neutral approach          | **PASS**: layered engine, NumPy + pandas only                               | [omen/engine.py](omen/engine.py)                 |
| T4 Balance noise vs missed incidents          | **PASS**: 78/324 settings meet every hard constraint                        | [tuning_grid.csv](results/tuning_grid.csv)       |
| T5 Pilot metrics                              | **PASS**: 14 weekly metrics with targets                                    | [PILOT_PLAN.md](PILOT_PLAN.md)                   |
| T6 Missing data and engine failure            | **PASS**: 4/4 failure scenarios                                             | [metrics.json](results/metrics.json)             |
| Self-imposed target: minor-issue recall ≥ 95% | **A 94.9% (37/39)**, C 100% (18/18)                                         | [Limitations](#assumptions-and-limitations)      |

The 95% minor-issue target is stricter than the brief, which only requires no extra missed **critical** incidents (O2: PASS).

## Evidence

### Noise cut

**Omen sends about 3 notifications a day per pilot app where current alerting sends 900-1,200.**

![Alerts per day, current vs Omen (simulated data)](results/chart_alerts_before_after.png)
_Simulated data. Log scale; all six apps._

- Non-actionable alerts: 862.8 → 1.46/day on A, 1,196.6 → 2.18/day on C.
- The single biggest step is merging intentional duplicate rule copies: 81-86% of the cut on its own ([rollout_stages.csv](results/rollout_stages.csv)).

### Early warning

**Counting only warning that is not chance, Omen warns earlier than current alerting on both pilot apps.**

![Useful lead time (simulated data)](results/chart_useful_lead.png)
_Simulated data._

![Warning time per incident (simulated data)](results/chart_warning_distribution.png)
_Simulated data. Each dot is one critical incident._

- **Useful lead** counts only alerts from rules that stay quiet in **placebo windows**: the same time window 1-3 days earlier, when nothing was wrong.
- Current alerting's raw 20-min lead on A is mostly chance: it also "warned" in 12 of 13 placebo windows. Omen: 0 of 13.
- Page lead: A 7 vs 4 min, C 1 vs 1 min. C's incidents build up over only about 12 min, which limits any prediction.

### Balancing noise vs missed incidents

**Hard constraints come first; only then is noise minimised.**

![Tuning trade-off (simulated data)](results/chart_tuning_tradeoff.png)
_Simulated data. Each dot is one setting tried on months 1-10._

- Hard constraints: every critical incident paged within 10 min, ≤ 0.5 false pages/day (the page budget), minor-issue recall ≥ 95% plus a 2-point guard band.
- The quietest setting (0.225 non-actionable/day) misses 16% of minor issues, so it is rejected.
- Chosen: 1.82 non-actionable/day on training, 98.7% minor recall, 0.26 false pages/day. Ties go to the most useful warning.

### Alert classification

**Most current alerts are duplicate copies or flapping; under 1% are useful on the pilot apps.**

![Alert classification (simulated data)](results/chart_alert_classification.png)
_Simulated data._

- Duplicates: 80.6% (A) and 85.5% (C). Flapping: 18.1% and 13.6%. Useful: 0.5% and 0.3%.
- Evidence combines incident records with operator ratings; records win conflicts, and a lone operator vote is not enough.
- Labels match the simulated ground truth on useful-vs-noise 97.2-98.3% of the time.

### Pilot selection

**A and C win clearly, and the choice never changes under ±10-point weight shifts.**

![Pilot selection score (not simulated)](results/chart_pilot_scores.png)
_From the brief's table, not simulated._

- Criteria: noise volume 35, criticality 25, downtime 15, incidents in 8 weeks 15, warning gap 10.
- C 89.0, A 86.8; the next app, E, scores 53.6.

## Resilience

Principle: **fail open (more alerts), never silent.**

| Failure                        | Behaviour                                                                              | Result (app C, test weeks, simulated)                  |
| ------------------------------ | -------------------------------------------------------------------------------------- | ------------------------------------------------------ |
| Telemetry gap (3 h, latency)   | "Data missing" alert, never grouped away or held; pages need only 1 metric while blind | Alert after 2 min                                      |
| Stale data (10 min late)       | Late readings treated as missing                                                       | Alert after 2 min                                      |
| Cold start (3 days of history) | Fall back to current static rules, deduplicated                                        | 7/7 incidents paged; 42.1 alerts/day vs 3.1 warm       |
| Omen engine outage             | Watchdog switches to deduplicated current rules and sends a "degraded" notice          | Notice after 2 min; incident paged 7 min before impact |

## Pilot plan

| Weeks | What goes live                                                   |
| ----- | ---------------------------------------------------------------- |
| 1-2   | Baseline, alert labelling, shadow mode (nobody is paged by Omen) |
| 3-4   | Quick win: merge duplicate rule copies                           |
| 5-6   | Seasonal thresholds, persistence and grouping                    |
| 7-8   | Early warning, review, go / no-go                                |

Rollback trigger: any missed critical incident caused by the new logic is reverted within 24 h. Full plan, metrics and roles: [PILOT_PLAN.md](PILOT_PLAN.md).

## Engineering quality

- **38 tests** passing in about 1 s; `ruff check` and `ruff format` clean; type hints on all public functions.
- Deterministic (fixed seeds); one config file ([omen/config.py](omen/config.py)) holds every constant.
- One command rebuilds every result, chart, report and the dashboard in about 3 minutes.

| Module                                                                                          | Responsibility                                                     |
| ----------------------------------------------------------------------------------------------- | ------------------------------------------------------------------ |
| [insights.py](omen/insights.py)                                                                 | Calculations from the brief's table                                |
| [pilot_selection.py](omen/pilot_selection.py)                                                   | Weighted pilot scoring and sensitivity check                       |
| [simulate.py](omen/simulate.py)                                                                 | 12-month simulated world, calibrated to the table (max error 2.8%) |
| [classify.py](omen/classify.py)                                                                 | Alert labels and per-rule scorecards                               |
| [detectors.py](omen/detectors.py)                                                               | Baseline, persistence, corroboration, trends                       |
| [engine.py](omen/engine.py)                                                                     | Routing, maintenance, watchdog, grouping                           |
| [policy.py](omen/policy.py)                                                                     | How each current rule is routed                                    |
| [evaluate.py](omen/evaluate.py)                                                                 | Scoring, tuning, shadow test, useful lead                          |
| [resilience.py](omen/resilience.py)                                                             | Failure scenarios                                                  |
| [feedback.py](omen/feedback.py)                                                                 | Weekly rule-change proposals, phase-2 model                        |
| [plotting.py](omen/plotting.py), [report.py](omen/report.py), [dashboard.py](omen/dashboard.py) | Charts, report, checklist, dashboard                               |

## Quickstart

```bash
python -m pip install -r requirements.txt
python run_all.py      # every result, chart, report and the PASS/FAIL checklist
python -m pytest       # 38 tests
```

Then open `results/dashboard.html` in a browser: one self-contained file, no server or internet needed. The full report is [results/report.md](results/report.md).

## Assumptions and limitations

- **Simulated data.** Only the six-row table is real. Metrics, alerts, incidents and ratings are simulated and calibrated to it within 2.8%. Simulated noise is cleaner than real noise, so treat the results as an upper bound: **real pilot target 40-70% reduction.**
- **Minor-issue recall on A is 94.9% (37/39), below the self-imposed 95% target.** Both misses are mild CPU issues inside the 2 am batch window, barely above normal batch load. Lowering the threshold fixes A but drops C to 94.4% and multiplies ticket noise about 5×. The fix is batch-job telemetry (job runtime, queue depth), planned for pilot weeks 5-6.
- **Precision is 52% (A) and 29% (C)**, against 4.4% and 2.1% today. In volume terms: 1.46 and 2.18 non-actionable notifications a day, instead of 862.8 and 1,196.6.
- **Short build-ups limit early warning on C** (about 12 min); its page lead is unchanged at 1 min.
- **Not measured:** time to acknowledge and resolve; these need the real pilot.
- Full assumptions, risks and the design rationale are in [docs/DESIGN.md](docs/DESIGN.md).
