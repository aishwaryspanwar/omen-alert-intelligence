# Omen: detailed design document

*Omen: fewer alerts, earlier warnings, zero missed incidents.*

Omen is a vendor-neutral alerting approach, plus a working prototype. It stays quiet on noise and speaks up early, before real incidents. This document is the detailed design (the short overview is the [README](../README.md)): approach, assumptions, results, trade-offs and where every requirement is answered. The 8-week pilot is in [PILOT_PLAN.md](../PILOT_PLAN.md); full numbers are in [results/report.md](../results/report.md); an interactive one-page view is [results/dashboard.html](../results/dashboard.html).

> **Data honesty.** The only real input is the six-row table in the brief ([data/app_table.csv](../data/app_table.csv)). Every metric reading, alert, incident, ticket and operator rating is **simulated**, calibrated so each app reproduces its table row. Every chart and report says so. Simulated results show that the method works on a world with these properties; they do not predict exact real-world numbers.

> **Realistic expectation.** These simulated results are an upper bound: simulated noise is cleaner than real noise. **The target for the real pilot is a 40-70% reduction in non-actionable alerts.**

```
python -m pip install -r requirements.txt
python run_all.py        # about 3 min: every result, chart, the dashboard and the PASS/FAIL checklist
python -m pytest         # 38 tests, about 1 s
```

Open `results/dashboard.html` in any browser. It is a single file: no server, no internet.

## 1. Headline results (shadow test, last 8 weeks, simulated)

| | App A legacy | App A Omen | App C legacy | App C Omen |
|---|---|---|---|---|
| Alerts / notifications per day | 902 | **3.1** | 1,222 | **3.1** |
| Non-actionable per day (O1) | 862.8 | **1.46 (−99.8%)** | 1,196.6 | **2.18 (−99.8%)** |
| Precision (actionable %) | 4.4% | 52% | 2.1% | 29% |
| False pages per day | 1.39 | 0.23 | 0.79 | 0.14 |
| Majors paged within 10 min (O2) | 13/13 | **13/13 (0 extra missed)** | 7/7 | **7/7 (0 extra missed)** |
| Most pages for one incident | - | 2 (page + 1 escalation) | - | 2 (page + 1 escalation) |
| Minor-issue recall | 100% | **94.9% (37/39)** | 100% | 100% (18/18) |
| Median page lead before impact (O3) | 4 min | **7 min** | 1 min | 1 min |
| **Median useful lead** (see below) | 4 min | **10 min** | 1 min | **3 min** |
| Median raw first-alert lead | 20 min | 10 min | 11 min | 3 min |
| Placebo windows (no incident) that also "warned" | 12/13 | 0/13 | 7/7 | 0/7 |

**Checklist** (printed by `run_all.py`): O1-O4 PASS, T1-T6 PASS. One hard constraint FAILS on the test weeks: **minor-issue recall on A is 94.9% (37 of 39), against a floor of 95%.** It is reported, not hidden; section 7 explains why no setting fixes it without breaking app C. Training months: 98.7% on the worst pilot app.

### Useful lead time: warning that is not chance

Legacy's raw "first alert" lead (20 min on A) looks better than Omen's (10 min), but most of it is not signal. Take the same warning window 1, 2 and 3 days earlier, when nothing was wrong: on A, legacy "warns" in 12 of 13 of those placebo windows, and on C in 7 of 7. At 900 alerts a day, something always fires.

**Useful lead** counts only alerts from rules or detectors that stayed quiet in those placebo windows. A rule that fires there anyway tells you nothing about this incident.

| App | Majors | Legacy raw lead | **Legacy useful lead** | **Omen useful lead** | Majors with useful warning (legacy / Omen) |
|---|---|---|---|---|---|
| A | 13 | 20 min | **4 min** | **10 min** | 10 / 12 |
| C | 7 | 11 min | **1 min** | **3 min** | 4 / 6 |

Chart: `results/chart_useful_lead.png`. Measured this way, Omen warns earlier on both pilot apps, and its notifications fire in 0 placebo windows. C's precursors are short (a mean ramp of about 12 min), which limits what any trend can predict.

## 2. Problem understanding and key data insights

From [results/calculations.csv](../results/calculations.csv) (table only, no simulation):

- **3,580 alerts/day, of which 3,340 (93.3%) are noise.** Only 240/day are actionable.
- **Noise is concentrated:** C 35.2%, A 25.9%, E 18.3% of all noise. A and C together hold 61%.
- **Noise per major incident** ranges from 3,703 (A) to 7,056 (C) noise alerts per incident. On-call learns to ignore alerts.
- **Downtime** ((100 − availability) × 43,200 / 100): A 259 min/month, E 216, C 173. A loses 37 min per incident.
- **Warning is shortest on the noisiest apps:** C 10 min, A 22 min. Noise and weak warning go together.
- **O1 in numbers:** cutting 40% of non-actionable alerts means 1,336 fewer alerts/day portfolio-wide: 345.6/day on A and 470.4/day on C.
- **Incidents in 8 weeks** (rate × 56/30): A 13.1, C 9.3. That is enough to test "no missed incidents" in the pilot.

From the simulation, calibrated to the table and therefore simulated:

- **Duplicates dominate.** 81% (A) and 85% (C) of legacy alerts are a second copy of an alert that already fired. Merging copies alone cuts non-actionable alerts by 81-86%.
- **Warn-level static rules are the noise.** About 300-400 alerts/day each, 93-94% flapping, 1-3% useful. Crit-level rules fire about 1-3 times a day and are 65-80% useful by operator rating.

## 3. Approach

```
data/app_table.csv ─► insights ─► pilot selection ─► calibrated simulator ─► classifier ─► Omen engine ─► evaluation
     (real)            (T1,O4)                         (12 months, 1-min)      (T2)          (T3,T6)       (T4,O1-O3)
```

| Module | Role |
|---|---|
| [omen/insights.py](../omen/insights.py) | Table-only calculations → `calculations.csv` |
| [omen/pilot_selection.py](../omen/pilot_selection.py) | Weighted scoring, ±10-point sensitivity (T1) |
| [omen/simulate.py](../omen/simulate.py) | 12-month world per app; calibrated to alerts/day, actionable %, incidents/month, avg warning |
| [omen/classify.py](../omen/classify.py) | Labels useful / duplicate / flapping / transient; rule scorecards (T2) |
| [omen/detectors.py](../omen/detectors.py), [omen/engine.py](../omen/engine.py), [omen/policy.py](../omen/policy.py) | Layered engine, safety rules, failure handling (T3, T6) |
| [omen/evaluate.py](../omen/evaluate.py) | One scoring function for legacy and Omen; tuning; shadow test; staged rollout (T4) |
| [omen/resilience.py](../omen/resilience.py) | Fault-injection scenarios (T6) |
| [omen/feedback.py](../omen/feedback.py) | Weekly feedback proposals; phase-2 model prototype |
| [omen/report.py](../omen/report.py), [omen/plotting.py](../omen/plotting.py) | `metrics.json`, `report.md`, charts, checklist |
| [omen/dashboard.py](../omen/dashboard.py), [omen/dashboard_template.html](../omen/dashboard_template.html) | Self-contained `results/dashboard.html`, built only from `results/` files |

### 3.1 Pilot selection (T1, O4)

Five criteria are min-max normalised and weighted to 100 points:

| Criterion | Weight | Why this weight |
|---|---|---|
| Noise volume (non-actionable/day) | 35 | O1 is a noise target; piloting where the noise is gives the most measurable reduction |
| Criticality | 25 | The safety rules (protected pages, predictive pages) must be tested where they matter |
| Downtime (from availability) | 15 | Customer impact; earlier warning pays off most here |
| Testability (incidents expected in 8 weeks) | 15 | O2 cannot be shown on an app with one incident a month |
| Warning gap (shorter warning = higher) | 10 | O3: room to improve warning |

Result: **C 89.0, A 86.8**; next is E at 53.6. The pick is unchanged in **10/10** ±10-point weight shifts, and the margin to third place is never below 28.9 points ([results/pilot_sensitivity.csv](../results/pilot_sensitivity.csv)).

### 3.2 Which alerts are useful, noisy or duplicated (T2)

Each alert gets one label, in this precedence:

1. **Useful**: inside an incident or ticket window (records: impact start − 90 min to end + 15 min for majors; −5 min for minors), and no other rule or copy alerted on the same issue in the previous 5 min.
2. **Duplicate**: another rule or copy already alerted on the same issue (or, for noise, the same metric) within 5 min. Intentional copies are labelled duplicates but **kept as redundant detectors**.
3. **Noisy-flapping**: the same rule and source fires again within 30 min, with no issue.
4. **Noisy-transient**: a one-off breach with no issue.

Two kinds of evidence are combined, with explicit conflict rules:

- **Records win when present.** A record window plus an operator saying "not useful" is resolved for the records; such alerts usually end up as duplicates anyway (1,746 cases on A).
- **No record plus an operator vote of "useful"** counts only if at least 2 positive votes fall within ±30 min: an unrecorded issue (1,900 alerts on A). A lone vote is treated as noise (2,114).

Accuracy against the simulation's ground truth: useful-vs-noise **97-98%** on every app; four-class **81-91%**. Most four-class errors are transient spikes labelled flapping. From timestamps alone, a spike near a flapping rule looks like flapping, and both labels lead to the same action.

Each rule gets a scorecard ([results/rule_scorecard.csv](../results/rule_scorecard.csv)) and a recommendation, decided in this order:

1. **Protected backstop:** a page rule that fired in time for a recorded major.
2. **Keep:** useful share ≥ 50%.
3. **Re-tune:** flapping share ≥ 50%.
4. **Add persistence:** transient share ≥ 50%.
5. **Demote one tier:** some useful alerts.
6. **Retire to P3:** no useful alerts.

Result: every crit rule is a protected backstop (all caught majors), and every warn rule is "re-tune to seasonal threshold + persistence".

### 3.3 Omen engine (T3): layered, explainable, no vendor product

| Layer | Rule | Why |
|---|---|---|
| Seasonal baseline | Median + MAD per (weekday/weekend, hour); interpolated between hours; learned on months 1-10 **excluding planned-maintenance minutes**. Thin hour buckets are filled from the neighbouring hours | "Normal at 3 pm" differs from "normal at 3 am"; median and MAD ignore past incidents; planned batch load must not define "normal" |
| Persistence | Ticket (P2) only if z ≥ z_ticket in 80% of the last N min | Spikes and flapping are short; real issues persist |
| Corroboration | Page (P1) if ≥ 2 metrics at z ≥ z_page, or 1 metric at z ≥ 10 | One metric at page level is often noise; two agreeing rarely are |
| Early warning | Median-of-halves trend rising for 3 consecutive half-windows (5 or 10 min each) on ≥ 2 metrics, projected to reach page level within the horizon. **P1 only on High-criticality apps** (A, C, F), P2 elsewhere | Precursor ramps rise steadily; deploys step once and sit flat |
| Joint early notice | P2 ticket when ≥ 2 metrics sit at z ≥ z_joint (2.5 or 3) together for 5 min: a lower bar than a single-metric ticket | Real precursors move several metrics at once; noise rarely does. A ticket, never a page, so it cannot add false pages |
| Severity tiers | P1 page, P2 ticket, P3 dashboard only | Downgrade before delete: superseded rules move to P3 and stay visible |
| Grouping | Within 30 min, **pages group app-wide** (an incident that trips several page rules is one problem), and **tickets group by symptom** (same metric, or multi-metric). One notification per problem, plus **at most one escalation** when it worsens (ticket → multi-metric ticket → page → corroborated page). Safety exception: the first page in a problem is always delivered. Problems last at most 120 min | One incident gives one page plus at most one escalation (previously app C saw 3 pages for one incident), and an open noisy ticket cannot mask an unrelated real issue |
| Intentional duplicates | All copies still detect; they merge into one notification | Redundancy kept for the case where one source dies |
| Maintenance | Holds **tickets** (declared metrics, or multi-metric) during planned windows, for at most 20 min; released if the same detector is still firing then (judged per detector, not per fragment). **Never pages**, never protected rules, never data-quality alerts | Planned work explains a blip, not a sustained deviation |
| Protected rules | Page rules that caught a major can never be suppressed, only grouped | O2 backstop: the alert that mobilised on-call last time still does |
| Feedback loop | Weekly job proposes promotions and demotions from operator ratings (< 10% or ≥ 50% usefulness, ≥ 20 ratings over 4 weeks); **a human approves, and P1 changes always need the SRE owner + app owner** | Learning without automation risk |

**Chosen setting** (tuned on months 1-10): z_ticket = 4, persistence = 5 min, z_page = 5, early-warning horizon = 40 min, half-window = 5 min, joint early notice at z = 3.

**Phase 2 (prototype only): an explainable usefulness model.** A logistic regression on alert features (page or not, re-fires in the last hour, maintenance, time of day, metric) is trained on 10 months of ratings and scored on the pilot weeks. It reaches **AUC 0.57 (A) / 0.54 (C) against operator ratings, and 0.64 / 0.62 against ground truth**, which is weak. That is why it is phase 2:

1. Alert-log features alone add little beyond what the rules already capture; it needs the z-score at alert time and change events.
2. Ratings are partial and noisy, so a model trained on them inherits the noise.
3. A black box in the page path would break explainability and the O2 guarantee.

Even in phase 2 it may only **rank or downgrade tickets, never drop or downgrade a page**.

### 3.4 Balancing too many alerts against missed incidents (T4)

**Policy: constraints first, then noise, then warning.** This is lexicographic, not a weighted sum. There is no cost data to set a weight, and a weight would allow trading a missed major for fewer alerts. The asymmetry is explicit:

1. **Hard constraints, all must hold on the training months:** 100% of majors paged within 10 min of impact; minor-issue recall ≥ 95% **plus a 2-point guard band** (≥ 97% while tuning); ≤ 0.5 false pages/day. The guard band exists because 8 test weeks hold only 20-40 minor issues, so one miss moves recall by 2.5-5 points.
2. Among feasible settings, **least non-actionable notifications.** Settings within 0.5 notifications/day of the quietest count as tied: at 99%+ reduction, half a ticket a day matters less than minutes of real warning.
3. Tie-break on **most useful lead** (warning not explained by chance), then earliest page lead.

**What the data says** ([results/tuning_grid.csv](../results/tuning_grid.csv), chart `chart_tuning_tradeoff.png`):

- 78 of 324 grid points meet all constraints.
- The quietest setting overall (0.22 non-actionable/day) misses 16% of minor issues. The chosen setting (1.82/day on training) keeps recall at 98.7% and false pages at 0.26/day.
- **A missed major costs more than any number of extra alerts.** One missed major on A is about 37 downtime minutes. The cost of holding the line is less than one extra notification a day.
- **78 grid points miss a major, and all 78 use the lowest ticket threshold (z_ticket = 3).** The likely mechanism: frequent low-level tickets keep an earlier problem open, so a new incident's page is grouped into it. The constraints-first rule is what screens these settings out.
- **Early warning, honestly.** The trend detector and the joint notice add little on these pilot apps (useful lead 10 and 3 min with or without them on the test weeks). Most of the gain over legacy comes from the seasonal baseline seeing the precursor ramp at any hour. C's precursors are too short for any trend to help much.

**Safety mechanisms around the balance:**

- **Shadow mode before go-live:** weeks 1-2 notify nobody.
- **Downgrade before delete:** P3, not removal.
- **Protected rules.**
- **Rollback trigger:** any missed critical incident attributable to the new logic → revert that change within 24 h. See [PILOT_PLAN.md](../PILOT_PLAN.md) §5.

### 3.5 Pilot metrics and operating model (T5)

See [PILOT_PLAN.md](../PILOT_PLAN.md): the timeline, the prioritisation by measured noise removed ÷ (effort × risk), weekly metrics with targets, go / no-go, rollback, roles and the change log. The staged replay ([results/rollout_stages.csv](../results/rollout_stages.csv)) is why grouping ships together with the seasonal detectors (weeks 5-6) rather than alone (weeks 3-4): grouped legacy alerts on their own drop minor recall to about 89-90%.

### 3.6 When data is missing or Omen fails (T6): fail open, never silent

| Fault | Behaviour | Result (app C, test weeks) |
|---|---|---|
| Telemetry gap (3 h, latency) | "Data missing" alert after 3 min, delivered directly (never grouped away or held); corroboration then needs only 1 metric (fail open) | PASS: alert after 2 min |
| Stale data (error rate 10 min late) | Readings > 3 min late are treated as missing → same path | PASS: alert after 2 min |
| Cold start (3 days of history) | Baseline not ready → every legacy rule routed at its legacy tier, copies merged and grouped | PASS: 7/7 majors paged; 42 notifications/day vs 3.1 when warm (more alerts, not fewer) |
| Omen crash (heartbeat lost for 194 min, covering a major) | Watchdog detects in 2 min, sends a "degraded" notice, replays buffered legacy alerts at their legacy tiers (deduplicated) | PASS: notice after 2 min; major paged 7 min *before* impact |

All four are also covered by unit tests ([tests/test_engine.py](../tests/test_engine.py)).

## 4. Assumptions

**Data and time**

| # | Assumption | Where |
|---|---|---|
| A1 | 30-day months (the brief's 43,200 min/month), a 360-day simulated year; day 0 is a Monday | `config.py` |
| A2 | Train on months 1-10 (days 0-299); test on the last 8 weeks (days 304-359) in shadow mode | `config.py` |
| A3 | "Actionable" = fired inside an issue window: precursor start to end + 15 min. The same rule is applied to legacy alerts and Omen notifications, and for calibration | `simulate.issue_windows` |
| A4 | A major is "paged" if a P1 lands between precursor start and impact + 10 min. A minor is "notified" if any P1/P2 lands between its start and end + 5 min, or it overlaps a paged major | `evaluate.py` |
| A5 | "Avg warning" in the table = impact start − first legacy alert in the major's window; the simulation is calibrated to it | `simulate.legacy_lead_times` |

**Simulated world**

| # | Assumption | Where |
|---|---|---|
| A6 | 3 metrics (CPU, latency, error rate); daily seasonality peaking at 15:00, weekends at 80% amplitude; AR(1) noise | `SimulationConfig` |
| A7 | Legacy rules per metric: warn (P2) placed just above the seasonal peak but below the typical observed daily maximum, so it flaps; crit (P1) at peak + 9.5σ | `SimulationConfig` |
| A8 | Intentional duplicate copies per rule: A 3, B 2, C 4, D 2, E 3, F 2; each copy lags 0-2 min with its own small noise | `copies_per_rule` |
| A9 | Majors hit latency + error rate (CPU 50%) at 16-24σ, after a linear precursor ramp whose mean length is calibrated per app | `SimulationConfig` |
| A10 | Minor issues: 1-2 metrics at 5-9σ for 15-90 min. Spikes: 1-3 min at 3-5.5σ, non-additive. Benign deploys / batch jobs: 1.5/day at 2.5-4.5σ, 60% inside the maintenance calendar (daily 02:00-03:00; Tue/Thu 10:00-11:30) | `SimulationConfig` |
| A11 | 45% of noise comes from flapping (sets the warn threshold); spike and minor-issue rates are then solved so each app matches its table row within ±3% (achieved: max error 2.8%) | `calibration.csv` |

**Operations data**

| # | Assumption | Where |
|---|---|---|
| A12 | Records: every major, 90% of minor issues, ±2 min timestamp jitter | `SimulationConfig` |
| A13 | Operators rate 30% of alerts; they say "useful" for 85% of actionable alerts and 4% of noise | `SimulationConfig` |
| A14 | Maintenance windows declare their expected symptoms (CPU, latency) | `maintenance_metrics` |
| A15 | Legacy: every alert notifies someone (crit pages, warn tickets). Omen: P1 + P2 notify, P3 does not | `evaluate.py` |
| A16 | Unknown and not simulated: MTTA / MTTR, paging cost, team size. These are pilot metrics, not prototype results | `PILOT_PLAN.md` |

## 5. Risks and trade-offs

| Risk | Impact | Mitigation |
|---|---|---|
| Missed major due to new logic | Customer outage, lost trust (O2) | Protected page rules; constraints-first tuning; shadow mode; 24 h rollback trigger; watchdog fallback |
| Grouping masks a real issue inside a noisy problem | Late or missed minor issue | Tickets group by symptom; spreading to more metrics escalates; grouping ships only with seasonal detectors (staged replay: legacy-only grouping drops recall to about 90%) |
| One-escalation cap swallows a page | Missed major | The first page in a problem is always delivered (found and fixed during tuning; regression test `test_first_page_is_never_blocked_by_a_spent_ticket_escalation`) |
| Maintenance hold hides a real issue during planned work | Missed minor issue (both A test misses) | Holds only tickets on declared metrics, at most 20 min; pages never held; maintenance windows declare their symptoms |
| Seasonal baseline learns recurring maintenance load as normal | Lower sensitivity at those hours | Done: maintenance minutes are excluded from the baseline fit. Together with per-detector release of held tickets, non-actionable notifications on A rose from 0.86 to 1.46/day (long deploys now release a ticket); false pages fell from 0.30 to 0.23/day |
| Early-warning false pages | Pager fatigue, masked incidents | Requires 2+ metrics, 3 rising half-windows; High-criticality apps only; the joint notice is a ticket, never a page |
| Simulation favours Omen (i.i.d. spikes, clean seasonality) | Real reduction will be lower than 99.8% | Treat simulated results as an upper bound; **real pilot target 40-70%**. O1 needs 40%; merging copies alone gave 81-86% here |
| Small samples (7-13 majors, 18-39 minors in 8 weeks) | One event moves a rate by 3-14 points | Report counts and intervals; pool 8 weeks for go / no-go |
| Bad operator ratings drive bad rule changes | Noise returns, or useful rules get demoted | Ratings only propose; records override ratings; lone votes ignored; humans approve; P1 needs two approvers |
| Omen itself fails | Silent monitoring | Watchdog 2-min fallback to deduplicated legacy; "degraded" notice; telemetry-gap alerts; cold-start fallback |

## 6. Known limitations

- **The data is simulated.** Real alert streams have correlated noise, topology, deploy events and seasonality that changes over the year. The method transfers; the exact numbers do not.
- **The simulation is built so legacy crit rules are precise.** Noise lives in warn rules. If real crit rules are noisy, protected pages would breach the false-page budget, and the feedback loop would need to propose (human-approved) persistence on them.
- **App-level time windows.** Labelling and "actionable" use whole-app windows, not per-metric root cause, so some noise inside an incident window counts as actionable for both systems.
- **Short precursors (C).** Early warning cannot help much when the ramp is about 12 min. C's page lead is unchanged (1 min); useful lead is 3 vs 1 min.
- **Mild issues during the nightly batch window (A).** Two CPU issues barely above batch load were missed (section 7). Separating them needs batch-job telemetry (job runtime, queue depth), not a lower threshold.
- **Phase-2 model is weak** (AUC 0.54-0.57 vs ratings). It stays a prototype.
- **MTTA / MTTR are not simulated.** They must be measured in the pilot.
- **Tuned once.** One shared parameter set for both pilot apps, tuned on months 1-10; no re-tuning during the pilot.

## 7. PASS/FAIL against the brief

`python run_all.py` prints this checklist and saves it in `results/metrics.json`:

| Item | Result | Evidence |
|---|---|---|
| O1 non-actionable −40% | PASS | A 99.8%, C 99.8% (simulated upper bound; real pilot target 40-70%) |
| O2 no extra missed critical incidents | PASS | 13/13 and 7/7 paged; 0 extra vs legacy |
| O3 useful warning | PASS | Median page lead A 7 vs 4 min, C 1 vs 1; useful lead A 10 vs 4 min, C 3 vs 1; placebo: Omen 0, legacy 12/13 and 7/7 |
| O4 ≤ 2 apps, 8 weeks | PASS | A, C; 56 days |
| T1-T3, T5, T6 | PASS | See checklist |
| T4 setting feasible on training | PASS | 78/324 feasible |
| Test: 100% majors paged ≤ 10 min | PASS | 13/13, 7/7 |
| Test: false pages ≤ 0.5/day | PASS | 0.23, 0.14 |
| **Test: minor recall ≥ 95%** | **FAIL (A)** | **A 94.9% (37/39), C 100% (18/18).** See below. |

**Why A's minor recall cannot reach 95% here without breaking something else.** Both misses are mild CPU issues (5.5σ and 6.3σ) inside the 2 am batch window. Their z-score hovers at 2.5-4.5, barely above batch load. Three fixes were tried and kept, because each was right on the training data:

1. Excluding maintenance minutes from the baseline raised their peak z from about 5 to 6.
2. Judging held tickets per detector, not per fragment.
3. The 2-point tuning guard band.

The two misses remain. Every one of the 78 training-feasible settings was then scored on the test weeks, for diagnosis only:

| Setting family | A recall | C recall | False pages/day (A / C) | Non-actionable/day (pilot mean) |
|---|---|---|---|---|
| z_ticket = 4 (chosen) | 94.9% (37/39) | 100% (18/18) | 0.23 / 0.14 | 1.8 |
| z_ticket = 3 | 97.4% (38/39) | 94.4% (17/18) | 0.21 / 0.09-0.11 | 8.4 |

No setting passes on both apps. Lowering the threshold fixes A, breaks C, and multiplies ticket noise by about 5. Picking a setting by its test result would also be overfitting. With 39 and 18 minor issues, one event decides the verdict: the 95% Wilson interval for 37/39 is about 83-99%. The real fix is batch-job telemetry (job runtime, queue depth), so the engine can tell "the batch is slow" from "the batch is hiding a problem". That is recommended for pilot weeks 5-6.

## 8. Requirements traceability

| Requirement | Answered in | Key numbers |
|---|---|---|
| O1 reduce non-actionable ≥ 40% | `evaluate.py`, [results/shadow_test.csv](../results/shadow_test.csv), `chart_alerts_before_after.png` | 862.8 → 1.46/day (A); 1,196.6 → 2.18/day (C) |
| O2 no more missed critical | `evaluate.comparison_row`, protected rules in `policy.py` | 0 extra missed; 13/13, 7/7 |
| O3 warning before incidents | `detectors.early_warning_condition`, `detectors.joint_condition`, useful lead in `evaluate.score_stream`, `chart_useful_lead.png` | Useful lead 10 vs 4 min (A), 3 vs 1 (C); page lead 7 vs 4 (A) |
| O4 ≤ 2 apps, 8 weeks | `pilot_selection.py`, `config.TEST_PERIOD`, PILOT_PLAN.md | A + C, 56 days |
| T1 pilot apps and why | §3.1, [results/pilot_scores.csv](../results/pilot_scores.csv), `chart_pilot_scores.png` | C 89.0, A 86.8; stable 10/10 |
| T2 useful / noisy / duplicate | §3.2, `classify.py`, [results/rule_scorecard.csv](../results/rule_scorecard.csv), `chart_alert_classification.png` | 97-98% useful-vs-noise accuracy |
| T3 improved approach, vendor-neutral | §3.3, `detectors.py`, `engine.py`, `policy.py`, `feedback.py` | numpy / pandas only |
| T4 balance | §3.4, `evaluate.tune`, `chart_tuning_tradeoff.png` | 78/324 feasible; lexicographic policy with guard band |
| T5 pilot metrics | PILOT_PLAN.md §4 | 12 metrics with targets |
| T6 missing data / failure | §3.6, `engine.py`, `resilience.py`, `tests/test_engine.py` | 4/4 scenarios PASS |
| Problem understanding, data insights | §2, [results/calculations.csv](../results/calculations.csv) | 93.3% noise; A + C hold 61% |
| Prioritisation | PILOT_PLAN.md §3, [results/rollout_stages.csv](../results/rollout_stages.csv) | Copy merge = 81-86% for config only |
| Implementation / operating model | PILOT_PLAN.md §2, §6 | Roles, weekly review, change log |
| Success measures | PILOT_PLAN.md §4-5 | Go / no-go + rollback |
| Risks and trade-offs | §5 | 10 risks with mitigations |
| Calculations behind every recommendation | `results/*.csv`, [results/report.md](../results/report.md) | Every number above is in a CSV |
| Assumptions where data is missing | §4 | A1-A16 |
| One-page view | [results/dashboard.html](../results/dashboard.html), `omen/dashboard.py` | KPIs, per-app comparison, incident timeline, checklist |
| Generative-AI usage note | §9 | |

## 9. Appendix: how generative AI was used

This prototype was built with an AI coding assistant (Claude Code, model Claude Opus 5.5), working from a written brief:

- **What the AI did:**
  - Proposed the design.
  - Wrote the Python package, tests and both documents.
  - Ran the pipeline.
  - Diagnosed failures from the outputs and iterated. Examples: legacy crit rules fired on stacked spikes; grouping masked real issues; the tuner's tie-break was too coarse at 99% reduction.
- **What was not AI-generated:** the input table and the brief's objectives.
- **Guards against AI error:**
  - Every number in the docs is computed by `run_all.py` from fixed seeds and saved to `results/`.
  - Results are scored against a simulated ground truth that the classifier and engine never see.
  - The PASS/FAIL checklist is computed, not written. The one failing constraint was left visible, not tuned away on the test data.
- **What a human reviewer should check:** the assumptions in §4, especially A7 (crit rules are precise) and A3 (definition of "actionable"). They shape the results most.
