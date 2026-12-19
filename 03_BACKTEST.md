# Back-test

**One line (final engine):** as of 1 Nov, using only data known then, the score predicted **38.7%** of November's plan value built within the month; **50.3%** was actually built (11.5 points under; **40.0%, 10.3 points under, after the P19 rule below**). For "built by planned date" it predicted **28.3%** against an actual **28.6%**, and this held on 1 Dec (25.0% predicted vs 25.0% actual for lines dated 1-14 Dec; 25.2% before the P19 rule).

The back-test was run three times. **Run 1** compared two treatments of needs with no PO. Its confirmation failed, which led to a new parameter. **Run 2** was **one attempt** with that parameter, reported as it came out. **Run 3** tested one more rule (P19) on 1 Dec.

**Numbers here vs the app.** The tables below are each run as it came out, with the engine of that time (1.4 for runs 1 and 2). The "Can we trust this?" page re-runs runs 1 and 2 with the current engine (1.5, which includes P19), so its figures differ slightly: e.g. "0%" built in month 39.3% (cal. err. 0.110) instead of 38.2% (0.121), and 1 Dec by planned date 25.0% instead of 25.2%. Calibration errors can move even where the overall % does not, because P19 changes which band some lines fall in.

## How it was run

- **As of 1 November 2026, scoring the November final plan** (208 lines, Rs 17.62 cr), using only data known before 1 Nov:
  - POs raised and approvals given before 1 Nov;
  - receipts booked and quality checks done before 1 Nov;
  - builds before 1 Nov;
  - stock = the real **26 Oct snapshot** + quality passes - parts used, 26-31 Oct;
  - the execution factor learned from **October only**.
- Everything goes through one leakage gate (`known_at` in `asof.py`). A test corrupts every record dated on or after 1 Nov (receipts x100, checks zeroed, approvals moved, builds x7, later orders' prices x100 and marked cancelled, later months' plans x10, and the `qty_received` "current state" column zeroed) and requires every line's result to be identical. A second test switches the gate off and requires the first test to fail, so it cannot pass by accident.
- **Actual** = units built within November (and by the planned date), matched to plan lines oldest-first. Builds in November that paid off October backlog do not count for November.
- **What was chosen before running:** the treatment of needs with no PO at all ("zero" = cannot arrive; "raise today" = a PO raised on the as-of date, with real approval wait and supplier time) would be picked on 1 Nov by the lower **value-weighted calibration error** of "built within the month". Lines are grouped into 10 bands of predicted readiness, and the error is the average gap between predicted and actual per band, weighted by plan value. The pick would then be confirmed on **1 Dec without changing anything**.
- **December is not complete in the data** (builds stop on 14 Dec). On 1 Dec the only fully known outcome is "built by planned date" for lines dated 1-14 Dec (101 lines, Rs 9.82 cr). That is what the confirmation uses.

## Run 1: "no PO" counted as 0% vs. a PO raised on the as-of day

### 1 November, November plan

| No-PO option | Built within month: predicted | actual | error | calibration error | Likely range | By planned date: predicted | actual | error | calibration error |
|---|---|---|---|---|---|---|---|---|---|
| zero | 38.2% | 50.3% | **-12.1** | 0.121 | 30.7-46.0% (actual outside) | 28.1% | 28.6% | **-0.4** | **0.052** |
| raise today | 45.5% | 50.3% | **-4.8** | **0.087** | 36.7-54.1% (actual inside) | 31.6% | 28.6% | +3.1 | 0.070 |

**By the agreed rule, "raise today" is picked** (in-month calibration error 0.087 vs 0.121).

Reliability, built within month (value-weighted; predicted vs actual share built):

| Predicted band | Lines (zero) | Predicted | Actual | Lines (raise today) | Predicted | Actual |
|---|---|---|---|---|---|---|
| 0-10% | 65 | 0.9% | 15.8% | 35 | 1.7% | 6.7% |
| 10-20% | 12 | 14.3% | 29.9% | 14 | 15.3% | 16.0% |
| 20-30% | 17 | 26.3% | 29.1% | 23 | 25.7% | 24.2% |
| 30-40% | 24 | 33.2% | 61.2% | 28 | 34.6% | 49.8% |
| 40-50% | 12 | 44.3% | 80.0% | 21 | 44.7% | 78.1% |
| 50-60% | 10 | 55.3% | 58.9% | 8 | 55.9% | 61.7% |
| 60-70% | 16 | 64.1% | 64.4% | 20 | 63.8% | 50.7% |
| 70-80% | 7 | 78.0% | 98.5% | 11 | 77.6% | 82.5% |
| 80-90% | 4 | 82.9% | 86.8% | 5 | 85.5% | 67.2% |
| 90-100% | 41 | 99.8% | 99.8% | 43 | 99.7% | 99.0% |

### 1 December confirmation (lines dated 1-14 Dec, built by planned date)

| No-PO option | Predicted | Actual | Error | Calibration error |
|---|---|---|---|---|
| zero | 25.2% | 25.0% | +0.2 | **0.054** |
| raise today | 28.2% | 25.0% | +3.3 | 0.063 |

**The confirmation did not hold:** on 1 Dec "zero" has the lower calibration error. Nothing was changed between the two runs.

## Run 2: the decided change, one attempt

**What changed and why.** Run 1 showed that missing POs do get raised, but not on the day we score. So a new parameter was added: **the time from "the plan needs the part" to "a PO is raised"** (setting `learned_delay`, P18 in 01_PARAMETERS.md).

- **Learned only from data before the as-of date:** POs raised before 1 Nov (for the 1 Nov run) against the plans for October and November (assumption A5).
- **How it is matched:** each order-and-part's POs, in creation order, are matched to its plan lines, in build-date order, by running totals. Plan lines still not covered on the as-of date count as "not raised yet".
- **How a missing PO is then timed:** raise day from that history, given it has not been raised by today; then the real approval wait, supplier time and quality-check time.
- **Nothing else changed between run 1 and run 2.** Run 2 also re-ran "0%" and "raise today" for comparison. Their numbers moved by up to 0.2 points (calibration error up to 0.007) only because the extra random draws shift the simulation; that is noise.

**What the history says before any scoring:** the first PO for a part is raised a median **68 days** before the build date, and only **0.3%** of POs were raised after the build date. A need still uncovered close to its build date almost never got a PO in time: at most 13-22% within 10-30 days, and then the supplier time comes on top.

| As of | Measure | 0% | Raise today | **Learned delay (in use)** | Actual |
|---|---|---|---|---|---|
| 1 Nov | Built within month | 38.2% (cal. err. 0.121) | 45.3% (0.093) | **38.7% (0.116)** | 50.3% |
| 1 Nov | Built by planned date | 28.1% (0.052) | 31.7% (0.063) | **28.3% (0.051)** | 28.6% |
| 1 Nov | Likely range, in month | 30.7-46.0% | 37.2-54.0% | **31.1-46.9%** (actual outside) | |
| 1 Dec (lines dated 1-14 Dec) | Built by planned date | 25.2% (0.054) | 28.0% (0.056) | **25.2% (0.054)** | 25.0% |

**Result:** the learned delay is the best or tied-best treatment of "by planned date" on both dates (errors -0.3 and +0.2 points), and it confirms on 1 Dec. **It does not fix the in-month gap**: still 11.5 points under, with the actual outside the likely range. The history is clear that missing POs are rarely raised in time, so the in-month gap must come from somewhere else (next section).

**Where the in-month gap comes from** (diagnosis only, using November outcomes; nothing in the model was changed because of it). Of the value the 1 Nov run blamed on each source, the share that was actually delivered during November:

| Source the 1 Nov run blamed | Value blamed | Delivered in November |
|---|---|---|
| PO with supplier, judged on the supplier's own history | Rs 1.28 cr | 93% |
| **PO with supplier, older than its supplier's history, so judged on the Domestic/Import lane** | **Rs 5.24 cr** | **68%** |
| PO with supplier, older than anything on record ("not arriving") | Rs 0.78 cr | 13% |
| Need with no PO (learned delay) | Rs 2.98 cr | 21% got a new PO that delivered |
| PO awaiting approval | Rs 0.52 cr | 7-42% |

The biggest miss is **old open POs judged on the lane average**: the model gave them a low chance, but two-thirds arrived. The likely cause is that the lane curve, conditioned on age, is too pessimistic: censored partial lines and slow suppliers pull it down. **This is the next thing to fix.** (Superseded: the October check below did not support this, so the engine was not changed for it.) It was found by looking at November's outcome, so fixing it needs a month I have not looked at to test honestly.


## October check of the old-PO finding (done before any engine change)

The run 2 diagnosis was found by looking at November. Agreed rule: change the engine only if **October**, a month not used to find it, shows the same thing. Same diagnosis, as of 5 Oct (`python -m scripts.diagnose_sources 2026-10-05 2026-10`). "Chance we gave" is the value-weighted chance of arriving in the month; "arrived" is the share whose PO line had a delivery in the month. These are the sources that were blamed, so both columns lean low; compare them side by side, not as absolute rates.

| Source | Oct: chance we gave | Oct: arrived | Nov: chance we gave | Nov: arrived |
|---|---|---|---|---|
| PO judged on the supplier's own history | 59% | 100% | 69% | 93% |
| **PO judged on the Domestic/Import lane** | **57%** | **49%** | **57%** | **70%** |
| PO judged on all suppliers | 60% | 59% | 61% | 53% |
| PO older than anything on record (counted 0%) | 0% | 54% | 0% | 13% |
| PO awaiting approval | 9% | 73% | 24% | 22% |

**Result: October does not support the lane fix.** In October the lane-judged POs arrived slightly *less* often than we said (49% vs 57%), so the November gap there is not a stable bias. **The engine was not changed.**

Two things point the same way in both months, and are the honest next candidates (not changed, both months have now been looked at, so a fix needs a new month to test):
- **POs older than anything on record are counted as never arriving, but 54% (Oct) and 13% (Nov) did arrive.** A rule learned only from history before the as-of date (of POs that were already past every recorded lead time, how many delivered later) would replace the flat 0%.
- **POs judged on the supplier's own history arrived more often than we said** (100% and 93%). Small in value (Rs 0.6-1.3 cr).


## Run 3: the learned rule for POs older than every recorded lead time (tested on 1 Dec)

**Why:** in both October and November, POs older than anything on record were counted as never arriving, but 54% (Oct) and 13% (Nov) arrived in the month. So a rule was added: of waits that were already past every recorded lead time on earlier dates (history before the as-of date only), how long until they actually delivered (P19 in 01_PARAMETERS.md).

**Agreed before running.** November had already been looked at, so the test is the 1 Dec run. December is not over, and "built by planned date" on 1-14 Dec barely depends on very old POs, so it can't show whether the rule helps. So:
1. **Decides:** for every PO line the old rule counted as never arriving on 1 Dec, the chance given of being in stores by 14 Dec vs. whether a delivery was booked 1-14 Dec.
2. **Guard:** "built by planned date" on lines dated 1-14 Dec must not get worse by more than 0.5 points of calibration error.
Keep only if (1) is closer and (2) holds. One run, no tuning. Script: `python -m scripts.stale_check`.

**What it learned (before 1 Dec):** 57 first deliveries and 39 balances had been past every recorded lead time; 47 and 33 of them delivered later. Of first deliveries, 46% came within 14 days and 92% within 60.

| 1 Dec run | Old rule (never) | Learned rule | What happened |
|---|---|---|---|
| 25 PO lines counted as never arriving: average chance of being in stores by 14 Dec | 0.0% | 19.4% | 32.0% had a delivery 1-14 Dec |
| Gap to what happened | 32.0 pts | **12.6 pts** | |
| Brier score (lower is better) | 0.320 | **0.232** | |
| Built by planned date, lines 1-14 Dec | 25.2% (cal. err. 0.054) | 25.0% (0.057) | 25.0% |

**Result: kept.** The rule is much closer to what happened for the POs it affects, and the on-time measure moved by 0.2 points of calibration error (inside the 0.5 guard, about the size of simulation noise). It is still cautious for those POs (19% vs 32%).

**A check on a surprise:** with the rule, December's in-month forecast as of 1 Dec first came out 0.5 points *lower*, which should not happen when POs gain a chance of arriving. Re-run with other seeds: +0.25, +0.29 and +0.25 points. The first seed was simulation noise (the extra draws shift the random stream); the real effect is a small rise.

**Before / after (engine 1.4 → 1.5).** November and October were looked at before, so these are reported, not used as evidence:

| | Before | After |
|---|---|---|
| November as of 1 Nov, built in month (actual 50.3%) | 38.7% (11.5 pts under, range 31.1-46.9%) | 40.0% (10.3 pts under, range 32.1-48.6%; actual still outside) |
| November as of 1 Nov, built by planned date (actual 28.6%) | 28.3% | 28.3% |
| October as of 5 Oct, built in month (actual 39.8%) | 36.7% | 37.5% |
| December as of 15 Dec, built in month | 37.7% (32.2-42.7%) | 38.2% (32.6-43.9%) |

**Not covered:** POs waiting longer than any approval on record (e.g. PO-4785, 73 days) are still counted as never approved. The same idea could apply to approvals; it has not been tested, so it was not added.

## The in-month underprediction: diagnosis (October first, engine not changed)

**Question.** In November, lines predicted 30-50% built in the month were 50-80% built. Is that stock moving between orders, the remaining caution on old POs, POs awaiting approval counted as never approved, or something else? Diagnosis only, about an hour, no engine change. Script: `python -m scripts.diagnose_midband 2026-10-05 2026-10` (October first, so the finding is not tuned on November).

**How.** For every scored line, the script re-plays the engine's own month pass and records which part limited the line. For that (order, part) it compares what we expected to be usable by month end with what really happened in the month:
- quality-passed deliveries on the order's own POs, split by the kind of source that delivered them;
- parts the order's builds actually used.

Builds that used more than the order's own stock plus deliveries would mean stock came from another order.

| Check | October (as of 5 Oct) | November (as of 1 Nov, reported only) |
|---|---|---|
| Lines predicted 30-50%: predicted vs built | 36.5% vs **18.5%** (8 lines, Rs 1.05 cr): *over*-predicted | 37.9% vs **61.2%** (35 lines, Rs 2.74 cr): under-predicted |
| What drove the November 30-50% gap | | **3 POs** (SO-144 cartons, SO-134 touch panels, SO-128 glass) = 98% of it; each fed 2-7 lines. Most were judged on the lane average (83%) |
| Lines predicted 0-10%: predicted vs built | 0.3% vs **22.5%** (Rs 6.03 cr, 63 lines) | 3.3% vs **20.6%** (Rs 4.75 cr, 58 lines) |
| ...of that gap: no PO on the as-of date, new PO raised and delivered in the month | **Rs 0.77 cr (57%)** | **Rs 0.62 cr (67%)** |
| ...POs awaiting approval counted as never approved | Rs 0.51 cr (38%); 10 of 22 approvals were counted as never (waits 45-70 days) | 0 (8 counted as never; none delivered in time) |
| ...old POs (older than any record) | Rs 0.08 cr (6%) | 0 |
| ...PO judged on the lane average | 0 | Rs 0.27 cr (30%) |
| Stock moving between orders: (order, part) pairs whose builds used more than their own stock + deliveries | **0** | **0** |

**What it shows.**
- **Stock moving between orders is ruled out.** In neither month did any order build with more of a part than its own stock and its own deliveries.
- **The 30-50% band is not a stable bias.** October goes the other way (over-predicted). November's gap is three POs that each feed several lines, so 35 lines are really about 3 independent events. This is the same "lane-judged POs arrived" effect that the October check above already failed to confirm.
- **Old-PO caution is now minor.** It explains Rs 0.08 cr in October and nothing in November.
- **Approvals counted as never: a real but one-month effect.** It explains 38% of October's low-band gap and nothing in November.
- **The stable pattern is in the 0-10% band, in both months.** Needs with no PO on the as-of date got a PO and a delivery within the month: Rs 0.77 cr (October) and Rs 0.62 cr (November). New POs raised during each month reached stores in a median of 10-11 days (range 2-26). So the slow part is not supplier time. It is our learned "time until a PO is raised" (P18), which says a need still uncovered close to its build date is rarely raised in time. In reality these needs were raised fast and delivered.

**Most likely cause.** The month total is mainly pulled down by **P18 being too slow for urgent needs**: the gap needs with no PO on the as-of date. The 30-50% band in November is mostly a few lumpy POs, not a model bias. Second: **approvals past every record are counted as never** (October).

**What we would change, with another month to test on** (both October and November have now been looked at, so neither can test a fix honestly):
1. **P18, urgent needs:** learn the raise delay separately for needs that are already uncovered within ~30 days of their build date, from history before the as-of date only. Those needs appear to be expedited, and the current single delay curve mixes them with routine POs raised about 68 days ahead.
2. **Approvals past every record:** apply the P19 idea to approvals. Of approval waits that were already longer than any recorded approval, how long until they were approved? Learned before the as-of date, instead of "never".
3. **Read calibration bands with the number of distinct POs behind them.** A band driven by 3 POs should not be read as a 35-line result.

Decide all three and their pass/fail rule before the run. Then test once on the first complete month not yet looked at (January 2027, once its builds are in), with the same guard as run 3: the on-time measure must not get worse by more than 0.5 points of calibration error.

## What it taught me

1. **Both dates agree on one thing:** "zero" is the better model of **built by planned date** (1 Nov error -0.4 points, 1 Dec +0.2). "Raise today" overpredicts the planned-date measure by about 3 points on both dates.
2. **"Zero" clearly underpredicts built within the month** (-12 points, and the actual falls outside its own likely range). Lines it rated 0-10% ready were actually 16% built. The needs with no PO on 1 Nov did get POs during November, and some arrived before month end.
3. **Read together:** missing POs do get raised, but **not on the day we score**. "Raise today" is right that they eventually help the month total, and wrong about their timing, so it is too optimistic for early planned dates. The missing parameter is **how long a missing PO takes to be raised**, which is in the data: PO creation dates vs. when the plan needed the part.
4. **Execution and capacity (assumption A2):** no option overpredicts the month total, so there is no sign that production capacity limits are being missed. The month end is slightly overpredicted (27-28 Nov: 33% / 22% predicted vs 21% / 11% actual). That is small and in the direction capacity would cause, so I am keeping an eye on it, not modelling it.
5. **The middle bands are underpredicted** in November (lines predicted 30-50% ready were 50-80% built) under every option. Investigated afterwards (section above): not stock moving between orders. It is mostly three POs and does not repeat in October. The stable cause of the in-month gap is needs with no PO that were raised and delivered faster than P18 allows.

## What changed because of it

1. **New parameter: time from need to PO raised** (`learned_delay`, P18), learned only from data before the as-of date. It replaced "0%" as the treatment of missing POs. **Why:** run 1 showed that neither "never" nor "raised today" matched both dates. The learned delay matches "built by planned date" on both dates, and it is grounded in history rather than an assumption. December as of 15 Dec moved from 37.6% to **37.7%** (now 38.2% with P19) in month and 25.7% to **25.8%** on time, which is within noise. It barely moves the score because history says late POs rarely arrive in time.
2. **Not changed:** the in-month underprediction (-11.5 points). The run 2 diagnosis pointed at old POs judged on the lane average, but the October check (above) did not support that, so the lane curve was left as it is.
3. **New parameter: POs older than every recorded lead time** (P19), tested once on the 1 Dec run (run 3) and **kept**: for the PO lines it affects, the gap to what actually arrived went from 32 to 12.6 points, and the on-time measure stayed inside the agreed guard.

Changes made **before** the back-test (from the engine self-review, not tuned on the result):
- lead time redefined as first delivery + balance (dropped "fully received");
- expected quality rejects no longer create fake "raise a PO" items.

## Limits of this back-test (be careful with it)

- **Not fully blind (my design choices).** Before running it I had looked at all four months while designing the engine: the start-of-day snapshot rule, the 15/5 minimum-history thresholds, dropping "same truck", and the execution-factor design. None was tuned to the November result, but the person who built the model has seen November. A truly blind test needs a month I have not looked at.
- **The plan's publish date is unknown** (assumption A5). If "2026-11 final" was revised during November, the back-test saw a better-informed plan than a planner had on 1 Nov.
- **Two runs on the same month.** Run 2 exists because run 1's confirmation failed, so November has been looked at twice. The new parameter was learned only from data before each as-of date, and it was run once.
- **One complete month.** November is the only month that can be checked on the headline measure. December can only be checked on its first half and on the planned-date measure.
- **Order status and BOM status are 15 Dec values** with no dates. Checked: they do not touch November's lines.
- **Simulation noise:** about 0.2 points standard deviation between seeds. Differences under ~0.5 points are noise. The differences above (5-12 points) are not.

## Should recent POs count more? (supplier drift check, no engine change)

An outside review measured some suppliers as slower lately (median lead time of POs raised Jul-Sep vs Oct-Nov: Shree Ram Glass 7.5 → 13.5 days, Patel 9 → 13, Pearl River 5.5 → 8) and suggested weighting recent POs more in the supplier curves.

**The fair comparison.** A median of *delivered* lines drops the lines still open, and recent open lines are the slow ones. So the check uses the share of PO lines delivered within 10 days of approval, counting only lines approved at least 10 days before the as-of date: recent = approved in the 60 days before that, older = earlier. Data known on each date only.

| As of | Slower by 15+ points | Faster by 15+ points |
|---|---|---|
| 1 Nov | Sunrise Glass (54% → 21%), Patel (59% → 38%), Jyoti Burners (60% → 33%) | Kiran, Neelkanth, Eastline Glass, Shenzhen Brightway |
| 1 Dec | Sunrise Glass (44% → 26%), Shree Ram Glass (62% → 44%) | Kiran, Neelkanth, Trimurti, Eastline Glass, Shenzhen Brightway |
| 15 Dec | Hind Coil (85% → 38%), Shree Ram Glass (67% → 27%), Kaveri Gas Valves (62% → 47%) | Vardhan, Kiran, Neelkanth, Trimurti |

**What it shows.** There is no general slowdown: on every date about as many suppliers got faster as slower, and the slow list changes from date to date (Patel is slower on 1 Nov, not on 1 Dec or 15 Dec). Weighting recent POs would help for a few suppliers and hurt for as many. It would also push the wrong way on the known gap: the forecast is already **cautious** in-month (November 10.3 points under), and weighting towards the suppliers that slowed makes it more cautious.

**Decision.** The engine is not changed (same rule as before: change it only if a month not used to find the pattern shows it too, and this does not hold steadily even in the months that were looked at). Instead the Month page shows a **"Getting slower"** alert for suppliers with a 15+ point drop that hold back ₹10 L+ this month, saying the forecast still uses all their history. Code: `backend/app/signals.py`, tested to use only data known on the as-of date (`tests/test_signals.py`).
