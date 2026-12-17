"""Back-test: score a month as of a past date (only data known then) and compare with what was built.

Selection rule (agreed before running): the "no PO" option is chosen on 1 Nov by the lower
value-weighted calibration error of "built within the month" across plan lines. It is then
confirmed on 1 Dec WITHOUT changing anything. December is not finished in the data (builds to
14 Dec), so 1 Dec can only be checked on lines dated 1-14 Dec, "built by planned date" (fully known).

Usage: python -m scripts.backtest
"""
from __future__ import annotations

import json
import os

import numpy as np
import pandas as pd

from app.engine.backtest import compare
from app.engine.loader import load
from app.engine.score import rollup, score

DATA = os.environ.get("DATA_DIR", os.path.join(os.path.dirname(__file__), "..", "..", "data", "tables"))
def evaluate(tables, as_of, month, mode, line_filter=None):
    res = score(tables, as_of, month, uncovered_mode=mode)
    out = {"as_of": as_of, "scored_month": month, "mode": mode}
    c = compare(tables, res["lines"], month, line_filter)
    out.update(c)
    out["planned_value_cr"] = c["planned_value"] / 1e7
    out["p10_p90"] = [res["headline"]["score_month_p10"], res["headline"]["score_month_p90"]]
    out["exec"] = {"in_month": res["exec"].in_month, "by_date": res["exec"].by_plan_date, "months": res["exec"].months_used}
    return out


def show(r, kinds=("month", "date")):
    print(f"\n  as of {r['as_of']}  month {r['scored_month']}  no-PO option = {r['mode']}   "
          f"({r['lines']} lines, Rs {r['planned_value_cr']:.2f} cr)   exec factor {r['exec']}")
    for k in kinds:
        x = r[k]
        print(f"   {'built within month' if k == 'month' else 'built by plan date':20}  predicted {x['predicted']:6.1%}"
              f"   actual {x['actual']:6.1%}   error {x['predicted'] - x['actual']:+6.1%}"
              f"   calibration error {x['ece']:.3f}   line error {x['line_mae']:.3f}")
    if "month" in kinds:
        print(f"   likely range for in-month: {r['p10_p90'][0]:.1%} - {r['p10_p90'][1]:.1%}")


def main():
    t = load(DATA)
    print("=" * 100)
    print("STEP 1: choose the no-PO option on 1 Nov (November, complete month)")
    nov = {m: evaluate(t, "2026-11-01", "2026-11", m) for m in ("zero", "raise_today", "learned_delay")}
    for r in nov.values():
        show(r)
    pick = "learned_delay"      # decided before this run (option 3); the other two are shown for comparison
    print(f"\n  -> option in use: {pick} (decided before the run; one attempt)")
    for m, r in nov.items():
        print(f"\n  Reliability, 1 Nov, option {m} (built within month):")
        print(pd.DataFrame(r["month"]["table"]).to_string(index=False, float_format=lambda v: f"{v:.3f}"))

    print("\n" + "=" * 100)
    print("STEP 2: confirm on 1 Dec without changing anything (lines dated 1-14 Dec, built by planned date)")
    first_half = lambda L: L.build_date <= "2026-12-14"
    dec = {m: evaluate(t, "2026-12-01", "2026-12", m, first_half) for m in ("zero", "raise_today", "learned_delay")}
    for r in dec.values():
        show(r, kinds=("date",))
    pick_dec = min(dec, key=lambda m: dec[m]["date"]["ece"])
    print(f"\n  -> lowest calibration error on 1 Dec: {pick_dec}")

    # where does the chosen option miss? by customer and by day, November
    L = nov[pick]["_lines"]
    L = L.assign(act_value_month=L.act_built_in_month * L.unit_price)
    by_day = L.groupby("build_date").agg(planned=("planned_value", "sum"), pred=("exp_value_month", "sum"),
                                         act=("act_value_month", "sum"))
    by_day = by_day.assign(pred_pct=by_day.pred / by_day.planned, act_pct=by_day.act / by_day.planned)
    print("\nNovember by planned day (chosen option): predicted vs actual built within month")
    print(by_day[["pred_pct", "act_pct"]].to_string(float_format=lambda v: f"{v:.1%}"))

    out = {"nov": {m: {k: v for k, v in r.items() if k != "_lines"} for m, r in nov.items()},
           "dec": {m: {k: v for k, v in r.items() if k != "_lines"} for m, r in dec.items()},
           "pick": pick, "pick_dec": pick_dec}
    with open("/tmp/backtest.json", "w") as f:
        json.dump(out, f, default=str, indent=1)


if __name__ == "__main__":
    main()
