"""Print a month's Plan Readiness score and its top chase items.

Usage:  python -m scripts.print_score --as-of 2026-12-15 --month 2026-12 [--top 10]
"""
from __future__ import annotations

import argparse
import os
import time

from app.engine.loader import load
from app.engine.score import add_what_if, rollup, score

DATA = os.environ.get("DATA_DIR", os.path.join(os.path.dirname(__file__), "..", "..", "data", "tables"))


def cr(v):
    return f"Rs {v / 1e7:,.2f} cr"


def lakh(v):
    return f"Rs {v / 1e5:,.1f} L"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--as-of", default="2026-12-15")
    ap.add_argument("--month", default="2026-12")
    ap.add_argument("--top", type=int, default=10)
    a = ap.parse_args()

    t0 = time.time()
    tables = load(DATA)
    res = score(tables, a.as_of, a.month)
    run, h, ex = res["run"], res["headline"], res["exec"]
    chase = add_what_if(run, h, res["chase"]).head(a.top)

    print(f"\nPLAN READINESS  {a.month} ({h['plan_status']} plan)  as of {a.as_of}   [{time.time() - t0:.1f}s]")
    print("=" * 96)
    print(f"Built within the month : {h['score_month']:.1%}   (likely range {h['score_month_p10']:.0%} - {h['score_month_p90']:.0%})"
          f"   by units {h['score_month_units']:.1%}")
    print(f"Built by planned date  : {h['score_date']:.1%}   by units {h['score_date_units']:.1%}")
    print(f"Plan                   : {h['planned_units']:,} units, {cr(h['planned_value'])}")
    print(f"Already built in month : {h['built_units_so_far_in_month']:,} units, {cr(h['built_value_so_far_in_month'])}")
    print(f"Expected in month      : {h['exp_units_month']:,.0f} units, {cr(h['exp_value_month'])}")
    print(f"Value at risk          : {cr(h['value_at_risk_month'])}  = parts not in stores {cr(h['value_at_risk_parts'])}"
          f" + usual execution slip {cr(h['value_at_risk_execution'])}")
    print(f"Execution factor       : {ex.in_month:.3f} in month / {ex.by_plan_date:.3f} by date  ({ex.note})")
    s = run.stock
    print(f"Stock                  : snapshot {s.snapshot_date.date() if s.snapshot_date is not None else 'none'} rolled to {a.as_of};"
          f" estimated (no records): {', '.join(sorted(s.estimated_parts)) or 'none'}")
    excl = run.scored_all[run.scored_all.excluded]
    if len(excl):
        g = excl.groupby(['so_id', 'fg_code', 'exclude_reason']).planned_qty.sum().reset_index()
        print(f"Left out of score      : {', '.join(f'{r.so_id} {r.fg_code} {r.planned_qty} units ({r.exclude_reason})' for r in g.itertuples())}")
    est = res["lines"][res["lines"].price_estimated]
    if len(est):
        print(f"Estimated price        : {len(est)} lines, {est.planned_qty.sum()} units ({', '.join(sorted(set(est.so_id + ' ' + est.fg_code)))})")
    print(f"Held back by stock taken by earlier lines or expected rejects (no action): {lakh(res['other_value'])}")

    print(f"\nTOP {a.top} THINGS TO CHASE  (ranked by how much fixing it raises this month's score)")
    print("-" * 96)
    for r in chase.itertuples(index=False):
        gain = "n/a" if r.gain_pts != r.gain_pts else f"+{r.gain_pts:.1f} pts ({lakh(r.gain_value)})"
        print(f"{r.rank:>2}. {r.action}")
        print(f"    Owner: {r.owner:<15} Score gain {r.what_if}: {gain}")
        print(f"    Holds back: {lakh(r.value)}   Chance it arrives in time now: {r.p_in_time:.0%}   Why: {r.why}.")
        print(f"    How sure: {r.confidence}")

    print("\nBY DAY (remaining days)")
    d = rollup(res["lines"], ["build_date"])
    d = d[d.build_date >= a.as_of]
    for r in d.itertuples(index=False):
        print(f"  {r.build_date.date()}  plan {r.planned_units:>5,}u  {cr(r.planned_value):>14}   in month {r.score_month:6.1%}   by date {r.score_date:6.1%}")


if __name__ == "__main__":
    main()
