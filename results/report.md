# Omen results report

*Omen: fewer alerts, earlier warnings, zero missed incidents.*

> All metric readings, alerts, incidents, records and operator ratings below are **simulated**, calibrated to the brief's summary table. Only the table itself is real input.

> **Realistic expectation: these simulated results are an upper bound (simulated noise is cleaner than real noise); the target for the real pilot is a 40-70% reduction in non-actionable alerts.**

## Checklist

```
PASS  O1 non-actionable alerts down >= 40% (pilot apps, test weeks)                   | A 99.8%; C 99.8%
PASS  O2 no increase in missed critical incidents                                     | A paged 13/13 (legacy 13), extra missed 0; C paged 7/7 (legacy 7), extra missed 0
PASS  O3 useful warning before incidents (median page lead >= legacy)                 | A page lead 7 vs 4 min, any-alert lead 10 vs 20 min (placebo windows warned: Omen 0/13, legacy 12/13); C page lead 1 vs 1 min, any-alert lead 3 vs 11 min (placebo windows warned: Omen 0/7, legacy 7/7)
PASS  O4 at most two pilot apps for 8 weeks                                           | pilots A, C; test window 56 days
PASS  T1 pilot apps selected and explained                                            | A, C; pick unchanged in 100.0% of +/-10 point weight shifts
PASS  T2 alerts labelled useful / duplicate / noisy                                   | A 87.0%; B 81.1%; C 90.6%; D 86.7%; E 87.5%; F 82.4% label accuracy vs ground truth
PASS  T3 layered vendor-neutral engine active                                         | seasonal yes, corroborated yes, early-warning yes, rule yes
PASS  T4 balance: chosen setting meets hard constraints on months 1-10                | z_ticket=4 persist=5min z_page=5 ew_horizon=40min ew_window=5min z_joint=3; 78/324 grid points feasible
PASS  T4 hard constraint (test): 100% majors paged within 10 min                      | A 13; C 7
FAIL  Self-imposed target (test, stricter than the brief): minor-issue recall >= 95%  | A 94.9% of 39 (legacy 100.0%); C 100.0% of 18 (legacy 100.0%)
PASS  T4 hard constraint (test): false pages <= 0.5 per day                           | A 0.23/day; C 0.14/day
PASS  T5 pilot metrics defined (PILOT_PLAN.md)                                        | all metrics present
PASS  T6 failure and missing-data behaviour                                           | telemetry gap PASS; stale data PASS; cold start PASS; engine outage (watchdog) PASS
```

## 1. Data insights (from the table only)

| app | alerts_per_day | actionable_per_day | noise_per_day | noise_share_pct | noise_per_incident | downtime_min_per_month | incidents_in_pilot | o1_noise_cut_per_day |
|---|---|---|---|---|---|---|---|---|
| A | 900.0 | 36.0 | 864.0 | 25.9 | 3,702.9 | 259.2 | 13.1 | 345.6 |
| B | 350.0 | 42.0 | 308.0 | 9.2 | 4,620.0 | 64.8 | 3.7 | 123.2 |
| C | 1,200.0 | 24.0 | 1,176.0 | 35.2 | 7,056.0 | 172.8 | 9.3 | 470.4 |
| D | 180.0 | 45.0 | 135.0 | 4.0 | 4,050.0 | 43.2 | 1.9 | 54.0 |
| E | 650.0 | 39.0 | 611.0 | 18.3 | 4,582.5 | 216.0 | 7.5 | 244.4 |
| F | 300.0 | 54.0 | 246.0 | 7.4 | 2,460.0 | 129.6 | 5.6 | 98.4 |
| ALL | 3,580.0 | 240.0 | 3,340.0 | 100.0 | 4,554.5 | 885.6 | 41.1 | 1,336.0 |

## 2. Pilot selection

| app | score | rank | raw_noise_volume | raw_criticality | raw_downtime | raw_testability | raw_warning_gap |
|---|---|---|---|---|---|---|---|
| C | 89.0 | 1 | 1,176.0 | 1.0 | 172.8 | 9.3 | -10.0 |
| A | 86.8 | 2 | 864.0 | 1.0 | 259.2 | 13.1 | -22.0 |
| E | 53.6 | 3 | 611.0 | 0.5 | 216.0 | 7.5 | -30.0 |
| F | 44.2 | 4 | 246.0 | 1.0 | 129.6 | 5.6 | -35.0 |
| B | 25.6 | 5 | 308.0 | 0.5 | 64.8 | 3.7 | -40.0 |
| D | 0.0 | 6 | 135.0 | 0.0 | 43.2 | 1.9 | -55.0 |

Weights: {'noise_volume': 35.0, 'criticality': 25.0, 'downtime': 15.0, 'testability': 15.0, 'warning_gap': 10.0}. Sensitivity: pick unchanged in 100.0% of +/-10 point shifts.

| criterion | shift_points | pick | same_as_base | third_place | margin_to_third |
|---|---|---|---|---|---|
| noise_volume | -10.0 | A+C | True | E | 32.5 |
| noise_volume | 10.0 | A+C | True | E | 31.9 |
| criticality | -10.0 | A+C | True | E | 31.1 |
| criticality | 10.0 | A+C | True | E | 35.5 |
| downtime | -10.0 | A+C | True | E | 34.8 |
| downtime | 10.0 | A+C | True | E | 28.9 |
| testability | -10.0 | A+C | True | E | 31.3 |
| testability | 10.0 | A+C | True | E | 33.2 |
| warning_gap | -10.0 | A+C | True | E | 34.4 |
| warning_gap | 10.0 | A+C | True | E | 31.6 |

## 3. Simulation calibration (simulated vs target)

| app | measure | target | simulated | error_pct |
|---|---|---|---|---|
| A | alerts_per_day | 900.00 | 907.55 | 0.80 |
| A | actionable_pct | 4.00 | 3.96 | -0.90 |
| A | incidents_per_month | 7.00 | 7.00 | 0.00 |
| A | avg_warning_min | 22.00 | 22.12 | 0.50 |
| B | alerts_per_day | 350.00 | 350.77 | 0.20 |
| B | actionable_pct | 12.00 | 11.98 | -0.20 |
| B | incidents_per_month | 2.00 | 2.00 | 0.00 |
| B | avg_warning_min | 40.00 | 41.12 | 2.80 |
| C | alerts_per_day | 1,200.00 | 1,209.29 | 0.80 |
| C | actionable_pct | 2.00 | 1.95 | -2.70 |
| C | incidents_per_month | 5.00 | 5.00 | 0.00 |
| C | avg_warning_min | 10.00 | 10.03 | 0.30 |
| D | alerts_per_day | 180.00 | 180.32 | 0.20 |
| D | actionable_pct | 25.00 | 25.25 | 1.00 |
| D | incidents_per_month | 1.00 | 1.00 | 0.00 |
| D | avg_warning_min | 55.00 | 55.67 | 1.20 |
| E | alerts_per_day | 650.00 | 651.03 | 0.20 |
| E | actionable_pct | 6.00 | 6.16 | 2.70 |
| E | incidents_per_month | 4.00 | 4.00 | 0.00 |
| E | avg_warning_min | 30.00 | 29.25 | -2.50 |
| F | alerts_per_day | 300.00 | 299.48 | -0.20 |
| F | actionable_pct | 18.00 | 17.71 | -1.60 |
| F | incidents_per_month | 3.00 | 3.00 | 0.00 |
| F | avg_warning_min | 35.00 | 34.78 | -0.60 |

## 4. Alert classification (T2)

| app | 4-class accuracy | useful-vs-noise accuracy | useful precision | useful recall |
|---|---|---|---|---|
| A | 87.0% | 98.0% | 67.4% | 95.4% |
| B | 81.1% | 98.0% | 90.8% | 92.5% |
| C | 90.6% | 98.3% | 53.4% | 90.4% |
| D | 86.7% | 97.2% | 95.1% | 93.9% |
| E | 87.5% | 98.3% | 81.9% | 92.9% |
| F | 82.4% | 97.3% | 91.2% | 93.7% |

Evidence resolution, app C:

| resolution | alerts |
|---|---|
| unrated: records decide | 304649 |
| records and operator agree | 123825 |
| no record, >=2 operator votes nearby: unrecorded issue | 2967 |
| no record, lone operator vote: treated as noise | 2426 |
| record window, operator said not useful: records win | 1476 |

Pilot rule scorecards (months 1-10):

| family | alerts_per_day | duplicate_share | useful_share | flapping_share | transient_share | majors_caught | protected | recommendation |
|---|---|---|---|---|---|---|---|---|
| A.cpu.crit | 2.76 | 0.85 | 0.36 | 0.45 | 0.18 | 37 | True | keep: protected backstop (merge copies) |
| A.cpu.warn | 303.60 | 0.81 | 0.03 | 0.93 | 0.04 | 0 | False | re-tune to seasonal threshold + persistence |
| A.error_rate.crit | 2.88 | 0.90 | 0.77 | 0.11 | 0.12 | 71 | True | keep: protected backstop (merge copies) |
| A.error_rate.warn | 300.59 | 0.80 | 0.02 | 0.94 | 0.04 | 0 | False | re-tune to seasonal threshold + persistence |
| A.latency.crit | 2.74 | 0.92 | 0.72 | 0.15 | 0.12 | 71 | True | keep: protected backstop (merge copies) |
| A.latency.warn | 295.97 | 0.81 | 0.02 | 0.93 | 0.04 | 0 | False | re-tune to seasonal threshold + persistence |
| C.cpu.crit | 2.51 | 0.86 | 0.17 | 0.49 | 0.34 | 17 | True | keep: protected backstop (merge copies) |
| C.cpu.warn | 408.81 | 0.86 | 0.02 | 0.94 | 0.04 | 0 | False | re-tune to seasonal threshold + persistence |
| C.error_rate.crit | 1.69 | 0.92 | 0.40 | 0.45 | 0.14 | 53 | True | keep: protected backstop (merge copies) |
| C.error_rate.warn | 394.22 | 0.85 | 0.01 | 0.94 | 0.05 | 0 | False | re-tune to seasonal threshold + persistence |
| C.latency.crit | 1.39 | 0.94 | 0.69 | 0.12 | 0.19 | 53 | True | keep: protected backstop (merge copies) |
| C.latency.warn | 398.31 | 0.85 | 0.01 | 0.94 | 0.05 | 0 | False | re-tune to seasonal threshold + persistence |

## 5. Tuning (months 1-10) and chosen setting

Chosen: `z_ticket=4 persist=5min z_page=5 ew_horizon=40min ew_window=5min z_joint=3`. Feasible grid points: 78/324.

Chosen setting first, then the other feasible settings (quietest first), then the rest.

| z_ticket | persist_minutes | z_page | ew_horizon_min | ew_half_window_min | z_joint | nonactionable_per_day | min_minor_recall | max_false_pages_per_day | median_useful_lead_min | median_page_lead_min | feasible | chosen |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 4.00 | 5 | 5.00 | 40 | 5 | 3.00 | 1.82 | 0.99 | 0.26 | 6.00 | 2.00 | True | True |
| 4.00 | 5 | 8.00 | 0 | 5 | 0.00 | 1.72 | 0.99 | 0.20 | 5.00 | 0.00 | True | False |
| 4.00 | 5 | 8.00 | 0 | 10 | 0.00 | 1.72 | 0.99 | 0.20 | 5.00 | 0.00 | True | False |
| 4.00 | 5 | 6.00 | 0 | 5 | 0.00 | 1.72 | 0.99 | 0.20 | 5.00 | 0.00 | True | False |
| 4.00 | 5 | 6.00 | 0 | 10 | 0.00 | 1.72 | 0.99 | 0.20 | 5.00 | 0.00 | True | False |
| 4.00 | 5 | 6.00 | 40 | 10 | 0.00 | 1.72 | 0.99 | 0.21 | 5.00 | 1.00 | True | False |
| 4.00 | 5 | 8.00 | 40 | 10 | 0.00 | 1.72 | 0.99 | 0.21 | 5.00 | 0.00 | True | False |
| 4.00 | 5 | 5.00 | 0 | 5 | 0.00 | 1.72 | 0.99 | 0.22 | 5.00 | 1.00 | True | False |
| 4.00 | 5 | 5.00 | 0 | 10 | 0.00 | 1.72 | 0.99 | 0.22 | 5.00 | 1.00 | True | False |
| 4.00 | 5 | 5.00 | 40 | 10 | 0.00 | 1.73 | 0.99 | 0.23 | 5.00 | 1.00 | True | False |
| 4.00 | 5 | 8.00 | 40 | 5 | 0.00 | 1.73 | 0.99 | 0.24 | 5.00 | 1.50 | True | False |
| 4.00 | 5 | 6.00 | 40 | 5 | 0.00 | 1.75 | 0.99 | 0.25 | 5.00 | 1.00 | True | False |
| 4.00 | 5 | 5.00 | 40 | 5 | 0.00 | 1.75 | 0.99 | 0.26 | 5.00 | 2.00 | True | False |
| 4.00 | 5 | 6.00 | 40 | 10 | 3.00 | 1.78 | 0.99 | 0.21 | 5.00 | 1.00 | True | False |
| 4.00 | 5 | 8.00 | 40 | 10 | 3.00 | 1.78 | 0.99 | 0.21 | 5.00 | 0.00 | True | False |

## 6. Shadow test: last 8 weeks, legacy vs Omen

| app | legacy/day | Omen/day | non-actionable cut | total cut | precision legacy | precision Omen | false pages/day legacy | false pages/day Omen | majors paged (Omen/legacy/total) | extra missed | minor recall Omen | median page lead (Omen vs legacy) | median any-alert lead (Omen vs legacy) |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| A (pilot) | 902.14 | 3.07 | 99.8% | 99.7% | 4.4% | 52.3% | 1.39 | 0.23 | 13/13/13 | 0 | 94.9% | 7 vs 4 | 10 vs 20 |
| B | 352.98 | 4.88 | 99.6% | 98.6% | 12.0% | 72.5% | 0.45 | 0.16 | 3/3/3 | 0 | 91.6% | 18 vs 4 | 30 vs 36 |
| C (pilot) | 1,221.91 | 3.07 | 99.8% | 99.7% | 2.1% | 29.1% | 0.79 | 0.14 | 7/7/7 | 0 | 100.0% | 1 vs 1 | 3 vs 11 |
| D | 184.48 | 5.75 | 99.5% | 96.9% | 23.9% | 87.3% | 0.18 | 0.05 | 1/1/1 | 0 | 90.9% | 10 vs 0 | 25 vs 46 |
| E | 653.70 | 3.32 | 99.8% | 99.5% | 6.0% | 55.4% | 0.20 | 0.09 | 4/4/4 | 0 | 100.0% | 1.5 vs 1 | 15 vs 33 |
| F | 300.27 | 5.39 | 99.7% | 98.2% | 18.2% | 87.1% | 0.18 | 0.14 | 5/5/5 | 0 | 87.8% | 23 vs 18 | 27 vs 35 |

Placebo check: the same warning windows shifted one day earlier (no incident). Warnings found there are chance, not signal.

| app | majors | legacy_majors_warned_before_start | legacy_placebo_warned | omen_majors_warned_before_start | omen_placebo_warned |
|---|---|---|---|---|---|
| A | 13 | 13 | 12 | 12 | 0 |
| B | 3 | 3 | 3 | 3 | 1 |
| C | 7 | 7 | 7 | 6 | 0 |
| D | 1 | 1 | 1 | 1 | 0 |
| E | 4 | 4 | 3 | 4 | 1 |
| F | 5 | 5 | 5 | 5 | 2 |

Useful lead time: warning from rules or detectors that were quiet in the same window 1, 2 and 3 days earlier (no incident). A rule that fires there anyway gives no information; 0 = no useful warning.

| app | majors | legacy raw lead (median min) | legacy useful lead (median min) | Omen useful lead (median min) | majors with useful warning (legacy / Omen) | Omen max pages per incident |
|---|---|---|---|---|---|---|
| A | 13 | 20.0 | 4.0 | 10.0 | 10 / 12 | 2 |
| B | 3 | 36.0 | 4.0 | 30.0 | 2 / 3 | 1 |
| C | 7 | 11.0 | 1.0 | 3.0 | 4 / 6 | 2 |
| D | 1 | 46.0 | 0.0 | 25.0 | 0 / 1 | 1 |
| E | 4 | 33.0 | 2.0 | 13.5 | 3 / 4 | 1 |
| F | 5 | 35.0 | 18.0 | 27.0 | 5 / 5 | 2 |

Staged rollout on the test weeks: what each pilot phase adds (drives the prioritisation in PILOT_PLAN.md).

| app | stage | notifications_per_day | nonactionable_per_day | nonactionable_reduction | false_pages_per_day | majors_paged | minor_recall | median_page_lead_min | median_useful_lead_min |
|---|---|---|---|---|---|---|---|---|---|
| C | 0 legacy as-is | 1,221.91 | 1,196.64 | 0.00 | 0.79 | 7/7 | 1.00 | 1.00 | 1.00 |
| C | 1 merge duplicate copies | 175.80 | 172.20 | 0.86 | 0.18 | 7/7 | 1.00 | 1.00 | 1.00 |
| C | 2 + group into problems | 41.91 | 40.75 | 0.97 | 0.09 | 7/7 | 0.89 | 1.00 | 1.00 |
| C | 3 + seasonal thresholds and persistence | 3.05 | 2.11 | 1.00 | 0.11 | 7/7 | 1.00 | 1.00 | 3.00 |
| C | 4 + early warning and joint notice (full Omen) | 3.07 | 2.18 | 1.00 | 0.14 | 7/7 | 1.00 | 1.00 | 3.00 |
| A | 0 legacy as-is | 902.14 | 862.77 | 0.00 | 1.39 | 13/13 | 1.00 | 4.00 | 4.00 |
| A | 1 merge duplicate copies | 174.70 | 167.04 | 0.81 | 0.43 | 13/13 | 1.00 | 4.00 | 4.00 |
| A | 2 + group into problems | 42.34 | 39.93 | 0.95 | 0.21 | 13/13 | 0.90 | 4.00 | 5.00 |
| A | 3 + seasonal thresholds and persistence | 3.43 | 1.45 | 1.00 | 0.23 | 13/13 | 0.95 | 7.00 | 10.00 |
| A | 4 + early warning and joint notice (full Omen) | 3.07 | 1.46 | 1.00 | 0.23 | 13/13 | 0.95 | 7.00 | 10.00 |

## 7. Failure and missing-data behaviour (T6)

| scenario | result | expected | observed |
|---|---|---|---|
| telemetry gap | PASS | 'data missing' alert within 3 min of a 3 h latency gap | alert after 2 min |
| stale data | PASS | readings 10 min late (> 3 min) treated as missing; alert within 3 min | alert after 2 min |
| cold start | PASS | baseline not ready -> legacy static thresholds (deduped); all majors still paged; more alerts, not fewer | baseline ready=False; majors paged 7/7; 42.1 notifications/day vs 3.1 when warm |
| engine outage (watchdog) | PASS | 'degraded' notice within 2 min; deduped legacy rules page the major inside the outage within 10 min of impact | notice after 2 min; major paged at -7 min vs impact start |

## 8. Feedback loop and phase-2 model

Weekly reviews produced 69 rule-week evaluations and 0 change proposals (all need human approval).

_No rule met the demotion/promotion thresholds during the pilot weeks._

| app | rated alerts (train/test) | AUC vs ratings | AUC vs truth |
|---|---|---|---|
| C | 108572/20675 | 0.543 | 0.623 |
| A | 81879/15242 | 0.569 | 0.643 |

## 9. Charts

![Weighted pilot score from the brief's table (not simulated): C and A lead every other app by more than 28 points.](chart_pilot_scores.png)

*Weighted pilot score from the brief's table (not simulated): C and A lead every other app by more than 28 points.*

![Notifications per day in the 8 test weeks, log scale: Omen sends a handful a day where legacy sends hundreds.](chart_alerts_before_after.png)

*Notifications per day in the 8 test weeks, log scale: Omen sends a handful a day where legacy sends hundreds.*

![Every setting tried on months 1-10: filled dots meet all hard constraints, the ring is the one chosen; the quietest settings miss minor issues.](chart_tuning_tradeoff.png)

*Every setting tried on months 1-10: filled dots meet all hard constraints, the ring is the one chosen; the quietest settings miss minor issues.*

![How legacy alerts were labelled: mostly duplicate copies or flapping, very few useful.](chart_alert_classification.png)

*How legacy alerts were labelled: mostly duplicate copies or flapping, very few useful.*

![One major incident: legacy fires all the time, before and during it; Omen pages once and escalates at most once.](chart_incident_timeline.png)

*One major incident: legacy fires all the time, before and during it; Omen pages once and escalates at most once.*

![Warning per incident by kind; 'useful' only counts rules that stay quiet when nothing is wrong (the same window 1-3 days earlier).](chart_warning_distribution.png)

*Warning per incident by kind; 'useful' only counts rules that stay quiet when nothing is wrong (the same window 1-3 days earlier).*

![Median warning that is not chance: legacy's raw lead shrinks once its always-firing rules are discounted.](chart_useful_lead.png)

*Median warning that is not chance: legacy's raw lead shrinks once its always-firing rules are discounted.*
