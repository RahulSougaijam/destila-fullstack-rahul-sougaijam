# Score parameters

## What the score means

**Plan Readiness = the expected share of this month's final plan, by value, that will be built within the month.**
"By value" uses the sales order price of the finished product. Shown alongside it, everywhere:

- the same score **by units**, and
- **built by the planned date**, which is always less than or equal to "built within the month", line by line.

The denominator is the month's final plan as frozen, minus lines on cancelled orders. Units built for older plan lines (backlog) never count toward the month, so moving a hard build out of the month or carrying backlog cannot inflate the score.

The score is the **average over 500 simulated futures**. In each future every open PO, unapproved PO and pending quality check gets an arrival day drawn from real history. The app also shows the 10th-90th percentile range across those futures (e.g. "38.2%, likely 32.6-43.9%").

It is calculated per month, day, order and product from the same line-level numbers, so totals always add up (tested). It can be calculated **as of any date**: everything goes through one leakage gate, `known_at(as_of)` in `asof.py`.

## Formula, per plan line

```
expected built in month = already built in month + execution factor x (units the parts allow by month end)
expected built on time  = already built by plan date + execution factor (on time) x (units the parts allow by the planned date)
line score              = expected built x price / (planned qty x price)
```
"Units the parts allow" = min over the line's parts of (usable by the deadline - already taken by earlier lines) / qty per unit. Partial builds are allowed.

## Parameters

Each one: what it is, why it is there, how it is calculated, and which data it uses.

| # | Parameter | What and why | How | Data |
|---|---|---|---|---|
| P1 | **Usable stock now** | Only parts that passed incoming quality can be built with. | Latest snapshot on/before the as-of date (start of day) + quality passes - parts used by builds since then. Parts with no records are rebuilt from scratch (passed - used). | inventory_snapshots, quality_checks, receipts, production_actuals, bom |
| P2 | **Stock belongs to its order** | Stock received on an order's PO is held for that order (A1). | Stock and POs keyed by (order, part). | purchase_orders.so_id, inventory_snapshots.so_id |
| P3 | **Who gets parts first** | Lines compete for the same order's parts and the shared supply of open POs. | Build-date order, **backlog first** (A3). | production_plan |
| P4 | **First-delivery time** *(per supplier)* | Promised dates are fiction (0-14 days after the PO; first deliveries are a median 8/15 days late). Real history replaces them. | Survival curve of "days from PO approval to the line's first delivery". Lines still open count as "at least this long" (Kaplan-Meier), so open POs make suppliers look slower, not faster. Median: 10 days domestic, 15 import (as of 1 Nov). | purchase_orders.approved_at, receipts.grn_date |
| P5 | **Age of the PO** *(idea we added)* | Answers "a PO 20 days old: close, or stuck?". | Uses only the history of POs still open at the same age: P(arrives by D \| not arrived after a days). Old POs therefore get later, wider arrival estimates, and POs older than anything on record get "will not arrive". | same as P4 |
| P6 | **Minimum history** | A supplier with 5 POs should not get its own curve. | A supplier's own curve is used only if, at this PO's age, ≥15 of its PO lines were still open and ≥5 of those later delivered. Otherwise: Domestic/Import lane ("low" confidence), then all suppliers ("low"), then "none" = not arriving. At age 0, 22 of 24 suppliers have their own history; at age 20 days, 14-16 do. | |
| P7 | **Partial first delivery and balance** | 26% of lines arrive in two or more parts. | A line not yet delivered: 60% (the median first share) at the first delivery; the other 40% comes with it (74% of lines) or after a balance wait. A part-delivered line: the rest is timed from its last delivery using the history of balance deliveries (median 13 days; per lane, then all; there is no per-supplier level, so "low" confidence). | receipts |
| P8 | **Approval wait** *(for unapproved POs)* | 65 POs were never approved, some for 2-3 months. Supplier lead time cannot start before approval. | Survival curve of "days from PO raised to approved" per buyer, then all buyers, conditioned on how long it has waited. Median 1 day, with a long tail. Waiting longer than any approval on record gives "none" (not arriving this month). | purchase_orders.created_at, approved_at |
| P9 | **Quality-check wait** | Delivered is not usable. | Survival curve of "days from booking to check" (0-3 days, median 2). Parts become usable the day after the check (stock is start-of-day). | receipts, quality_checks |
| P10 | **Supplier pass rate** | Rejected parts are not replaced (A4). | Expected usable qty of an open PO = open qty x the supplier's historical pass rate (96.7%-100%; 98.5% overall). The "no PO" gap is measured on ordered qty, so expected rejects never create a fake "raise a PO" item (fix #26). | quality_checks |
| P11 | **No PO for the need** | Some need is not ordered at all (on 1 Nov, nearly all of it is a top-up: the order already has a PO, but for too little). The screens split the two: **"PO raised for too little"** (the order and part already have a PO known on the as-of date; the action is "Raise a top-up PO") and **"No PO raised"** (nothing ordered yet). Same timing and numbers for both; only the label differs. | Timed with P18: a PO raised after the usual delay seen in history, then approval wait, supplier time and quality check. **How it was decided:** back-test run 1 compared "0%" with "a PO raised today". The agreed rule picked "raised today" on 1 Nov (better in-month calibration), but 1 Dec favoured "0%". So P18 was added and run once: best or tied-best on "built by planned date" on both dates. See 03_BACKTEST.md. | all PO tables, production_plan |
| P12 | **Unapproved BOM** | New products cannot be bought for or built. | Lines score 0% until the BOM is approved; the chase list sends this to NPD. | bom.bom_status |
| P13 | **Execution factor** *(idea we added)* | Parts in stores do not guarantee a build. | Learned from complete months only, before the as-of date (1 Nov → October only): of lines whose parts were all in stores in time, the share actually built. Results: 1.000 in month and 0.979 on time on 1 Nov; 0.994 and 0.977 on 15 Dec. A second method (replay each month with the parts that actually arrived, partial builds allowed) gives 0.993-1.005. Switching to it moved December by only 0.16 points, so the simpler method stays. **Finding: in this factory, parts are the bottleneck, not the line.** | production_plan, production_actuals, quality_checks |
| P14 | **Value weighting** | A missed Rs 14,000 chimney matters more than a Rs 2,800 cooker. | Sales order unit price; SO-128 CH-60-BB uses an estimated price (data notes #4). | sales_order_lines |
| P15 | **Chase list ranking** *(idea we added)* | "What one thing should we chase first?" | **Ranked by score gain**: an exact re-run of the month with that action done, using the same simulated futures. What "done" means depends on the action. Supplier chase: in stores tomorrow. Quality check: checked today. **Approve PO: approved today, then that supplier's normal time. Raise PO: raised and approved today, then normal supplier time.** BOM: no gain shown (approval alone creates no parts). **"Holds back"** is shown as a second column: lost value in each future, blamed on the part(s) that limited the line and, within a part, on the sources that had not arrived. The two differ when a line is also short of another part, which shows when chasing one PO alone will not help. For speed, gains are computed for the 40 actions with the most value held back; the rest follow, ordered by holds back. One action per PO (one call or one approval), per pending check, or per missing (order, part). | all |
| P16 | **Owner per action** | Every action needs a name. | Taken from Destila's own Value Chain Inbox: supplier chase → the PO's buyer; approval or "raise PO" → purchase head (Manish Gupta); quality check → IQC inspector (Anjali Verma); BOM → NPD head (Tarun Joshi). Each part has exactly one supplier and each supplier one buyer in this data. | people, purchase_orders, value_chain_inbox |
| P17 | **Uncertainty range** | One number hides how sure we are. | 10th-90th percentile of the month score across the 500 futures. Fixed seed, so the same date always gives the same numbers on every screen. | |
| P18 | **Time to raise a missing PO** *(idea we added, from the back-test)* | Missing POs do get raised, but not on the day we score. | Learned only from POs raised before the as-of date against the plans known then (A5). Each order-and-part's POs, in creation order, are matched to its plan lines, in build-date order, by running totals. One observation per PO: raise date minus the build date of the first line it covers. Plan lines not yet covered count as "not raised yet" (survival curve, so they are not ignored). A missing need gets a raise day from this history, given that it has not been raised by the as-of date. History: first POs are raised a median 68 days before need, and only 0.3% after it. | purchase_orders, purchase_order_lines, production_plan, bom |
| P19 | **POs older than every recorded lead time** *(idea we added, from the back-test)* | Some open POs (and partly delivered lines) are older than anything the history can time. They used to count as never arriving, but 54% (Oct) and 13% (Nov) of them did arrive in the month. | Learned only from data before the as-of date: on each past week, the same "past every lead time" test the engine uses today is applied to the waits open then; for those, the days until they actually delivered are recorded (still-open ones count as not yet). A PO in that state today gets an arrival day from that history, given how long it has already been past. Separate for first deliveries and for balances. Confidence shown as "Rough: older than anything on record; timed from how such POs went before". Applies to supplier deliveries, not to approvals. **How it was decided:** one agreed test on the 1 Dec run (03_BACKTEST.md): kept because it moved those POs closer to what arrived without hurting on-time accuracy. | purchase_orders, purchase_order_lines, receipts |
| P20 | **Confidence in plain words** | A plant head should not need to know what "none" means. | "Good: this supplier's own history" / "Rough: based on similar suppliers" / "Rough: older than anything on record; timed from how such POs went before" (P19) / "Waiting longer than anything on record - counted as not arriving this month". | |

## Derived outputs (screens only; they do not change the score)

| Output | How it is worked out |
|---|---|
| **Decide-by date** (chase list) | Date the part is first needed for an order (first build it would be short for), minus the 80th percentile of the time from acting to the part being usable (that PO's supplier curve after approval, plus quality check). Approval/raise items use the "if approved today" curve. If that date has passed, the text says so and whether acting today still likely lands before the build. BOMs: next build of the product minus (80th percentile lead time over all suppliers + QC + 1 day). |
| **When can we ship it** (per order) | Per simulated future, the first day on which every part for all the order's remaining lines is in stores. Likely = 50% of futures, safe = 80%. Shown as-is and "if every PO is raised/approved today". No line capacity limit, so cautious. |
| **Single point of failure** | A supplier whose open or needed POs hold back parts for 25% or more of the month's orders. Done at supplier level because 0 of 1,558 POs serve more than one order. |
| **What waiting costs** (chase list) | For the 40 actions worked out exactly: the month's expected value if done today minus if done tomorrow (same random draws). Under Rs 50,000 is shown as "costs little yet". Per-person totals on "By person" are these single costs added up, so they can overlap. |
| **Did it work?** | The 1 Dec (and 1 Nov) chase list checked against later data: counted as done only if the data shows it (PO approved, delivery booked, quality check done, new PO raised for that order and part). BOM approvals have no dates, so they can't be checked. Order numbers then vs now; back on track = 50% or more. Shows what happened, not that the action caused it. |
| **Trend line** | The month's score on weekly dates plus yesterday and today, worked out in the background after startup (the app does not wait for them). |
| **Range bar** | Likely range (10th to 90th percentile of the simulated futures) on a 0-100% scale; the dotted line is November's back-test gap measured from today's number, for scale only (the score is not adjusted). |
| **What-if basket** | All ticked actions are applied in one re-run with the same random draws, never by adding single gains, because two actions that free the same line overlap. |
| **What holds it back** (waterfall) | Plan value, minus each cause in turn, ends at the value that will get built. The causes add up exactly to the value at risk, so the steps meet. "No PO raised" and "PO raised for too little" are split as in P11. |
| **Week column** (calendar) | For each calendar row (Mon-Sun): expected value built in the month / planned value, over that week's build days. Shows a back-loaded month at a glance. |
| **Watch-outs under the score** | From the same run: orders under 10% that carry 2%+ of the month's plan value ("will almost surely not be built"); the biggest customer's share of plan and value at risk (shown when 20%+); one approver owning half or more of the chase actions, with the value waiting on their approvals and POs waiting over 60 days. |
| **Getting slower** (alert) | Per supplier, the share of PO lines delivered within 10 days of approval: lines approved in the 60 days before (as-of - 10 days) vs earlier. Only lines that have had the full 10 days count, so open lines are not dropped (a plain median of delivered lines would make recent POs look faster). Flagged at 15+ points fewer, with 8+ recent and 10+ older lines. The score is not changed: it still uses all history (see 03_BACKTEST.md). |
| **How sure** (line under the score) | Value held back by parts, split by the evidence behind its timing (P6/P20): the supplier's or buyer's own history, similar suppliers, very old POs (P19), or counted as not arriving. |
| **Best 5 together** (chase list) | Greedy: picks from the actions whose points were worked out exactly and that add something on their own; the card says how many (37 on 15 Dec: points are worked out for the 40 actions holding back the most, and 3 of those add nothing alone). Only these are used because the rest have no exact points, so they could not be compared fairly. It adds the one that raises the month score most together with those already picked, re-running the month each time with the same futures; stop at 5 or when nothing adds 0.05 points. Picked one at a time, so it is a good set, not a proven best. Takes about 20 seconds. When the 5 picked are the list's top 5, the card says their gains simply add up, so the top 5 is already the best set; when the together gain differs from the single gains added up, it shows both. |
| **Same point last month** (trend) | The previous month's forecast on the same day of the month (last date worked out up to then), and what it ended at, shown only once this month has started. |


## Bonus: Inbox screen (Value Chain Inbox)

| Rule | What and why |
|---|---|
| **Money once per build** | The file repeats a build's value at risk on every part row. Totals count it once per (order, product, build date): Rs 34.8 cr, not the Rs 179.7 cr that adding rows gives. Per customer the money adds up; per owner, stage or supplier it is "builds touched" and overlaps, because one build can wait on several. Problem counts always add up to 518. |
| **Severity** | Taken from the file; it is exactly days to the build date as of 15 Dec (Critical 7 or less, Warning 8-21, Watch 22 or more), and the screen says so. |
| **Order of the tree** | Worst severity first, then build date, then value: the most urgent problem is always at the top. |
| **Call first (buyer)** | Suppliers on that buyer's problems, ranked by Critical problems, then value of builds touched, then the longest wait. Shows the PO numbers to quote. |
| **Our forecast badge** | On inbox rows whose order and part are in our engine (15 Dec runs for December and January): chance in stores by month end and the decide-by date, labelled "Our forecast" and linking to the order page. It never re-ranks the inbox. |

## Tried and dropped

| Idea | Why dropped |
|---|---|
| **Parts on one PO arrive on the same truck** (correlated arrival) | Tested: only **4.3%** of multi-line POs had all their lines' first deliveries on the same day. Each PO line is modelled as arriving on its own. |
| **Use the promised date, plus the supplier's average delay** | Promised dates are 0-14 days after creation for every supplier, so they carry almost no information. Plain averages also ignore open POs and make suppliers look faster. Replaced by P4 + P5. |
| **Lead time = until the line is fully received** | A partial line that is never completed then counted as "this supplier never delivers", inflating the chance of never arriving. Replaced by first delivery + balance (P4, P7). |
| **Shared pool parts as a limit** (screws, labels...) | The pool is topped up outside the data (no POs) and never runs low. Treating it as finite made screws the top blocker, which is false. |
| **PO prices for value at risk** | Random (up to 217x for the same part). Sales order price used instead. |
| **"No PO" = 0%, or "a PO raised today"** (back-test run 1) | 0% underestimates the month by 12 points; "raised today" overestimates on-time builds by 3 points on both dates. Replaced by the learned delay (P18). |
| **Single point of failure per PO** | No PO serves more than one order (0 of 1,558), so a PO can never hold up several orders. Moved to supplier level. |
| **Adding chase gains for the basket** | Gains overlap when actions free the same lines; adding them overstates. Basket is re-simulated as one change. |
| **Execution factor by readiness of the whole line** | Kept for now (see P13). The replay method is more consistent but moves the score by under 1 point. |

## Assumptions and known limits (written down, not modelled)

| # | Assumption | Why it matters | Status |
|---|---|---|---|
| A1 | **Stock and POs are held for one order.** Parts bought for order X cannot be used for order Y. | Matches the data: snapshot = passed - used per order for 1,689 of 1,697 pairs. If stores do lend parts between orders, the score is pessimistic. | Verified, not modelled further (#14). |
| A2 | **No production capacity limit.** Any line whose parts are usable by the start of a day can be built that day, including the last day of the month. | Could overpredict at month end. History supports it: lines with parts were built 98-100% of the time. | Not modelled. **Revisit only if the back-test overpredicts** (#27). |
| A3 | **Backlog goes first.** Unbuilt lines from earlier months, even for overdue orders, will still be built and get first claim on parts. | Lowers the current month's score when backlog competes for the same order's parts. | Kept by decision (#28). |
| A4 | **Rejected parts are not replaced** unless a new PO exists in the data. | Rejects reduce what can be built. | By decision (#29). |
| A5 | **The plan for month M is known, as it is now, from the first day of M.** The data has no publish dates for plan versions. If "2026-11 final" was revised during November, the 1 Nov back-test saw a later plan than a planner did. A month can also be viewed with an as-of date before it starts (e.g. January as of 15 Nov): the app then uses the plan as it stands now, which may still change, and says so on the Month page. | Cannot be tested with this data. | Written down (#7). |
| A6 | **Deliveries booked before PO approval count as 0 days lead time** (104 receipts), not negative. | Makes those suppliers look slightly faster. | Written down (#23). |
| A7 | **PO promised date and quantity never change after creation.** No change history exists. | A PO cut back later would look bigger in the past. | Written down (#8). |
| A8 | **A truck at the gate but not yet booked in is ignored.** | Slightly pessimistic for the next 1-2 days. | Written down (#9). |
| A9 | **Pass rate has no minimum sample size** (unlike lead time). The smallest supplier has 14 PO lines. | Pass rates range only 96.7%-100%, so the effect is small. | Written down (#24). |
| A10 | **Minimum history thresholds (15 open / 5 delivered) are judgement calls.** Lower values let more suppliers use their own curve with noisier estimates; higher values push more POs to the lane average. They were chosen before the back-test and not tuned on it. | **Measured** (`python -m scripts.sensitivity`): December as of 15 Dec is 38.2% in use, 38.3% at 10 / 3 and 38.5% at 25 / 8. Back-test: November said 40.0% / 39.7% / 39.9% vs 50.3% built; October 37.5% / 37.7% / 34.7% vs 39.8%. Only "stricter" moves anything (October 2.3 → 5.1 points cautious: more POs fall to the lane average). Futures: 250 gives 39.1%, 1,000 gives 38.3%, so 500 is within about 0.1 point of the larger run. | Written down (#34). Kept at 15 / 5 and 500. |
| A11 | **Order status (cancelled) and BOM status are "as of 15 Dec"** and have no dates. | Checked: they do not affect November (SO-113 is only in the December plan; the pending BOMs only in January). | Written down. |
| A12 | **The estimated price for SO-128 CH-60-BB uses all orders, including later ones.** | Affects only December's 4 lines, not the back-test. | Written down. |
| A13 | **When a delivery has waited for its quality check longer than any check on record**, it is assumed checked the next day. | Did not happen on any back-test or scoring date (all waits ≤ 3 days). | Written down. |
| A14 | **"Stock taken by earlier lines or expected rejects" is blamed only when everything else for that part has already arrived.** Competition from backlog therefore shows up mostly as the not-yet-arrived POs. | Chase list may under-show backlog competition. | Written down. |
| A15 | **Monte Carlo noise.** 500 futures. Measured over 8 seeds: standard deviation 0.16-0.19 points, widest spread 0.54 points (1 Nov) and 0.44 (15 Dec). Differences under ~0.5 points between two runs are noise. The 10-90% range is the real uncertainty. | | Written down. |
| A16 | **Early dates.** Before the first stock snapshot (5 Oct) the shared parts are unknown, so scores before that date are not meaningful. | Not used. | Written down. |
