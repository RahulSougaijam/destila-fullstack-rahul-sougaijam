"""Test of the learned rule for POs already older than every recorded lead time (STALE_MODE).

Agreed before running (see 03_BACKTEST.md): November was already looked at, so the test is the 1 Dec run.
  1. Direct check (decides): for every supplier PO the old rule counted as never arriving on 1 Dec, the
     chance given of it being in stores by 14 Dec, versus whether a delivery was booked 1-14 Dec.
  2. Guard: "built by planned date" on lines dated 1-14 Dec must not get worse by more than 0.5 points
     of calibration error (simulation noise is about 0.2 points).
Keep the rule only if (1) is closer to what happened AND (2) holds. One run, no tuning.

Usage: python -m scripts.stale_check
"""
from __future__ import annotations

import os

import numpy as np
import pandas as pd

from app.engine.backtest import compare
from app.engine.loader import load
from app.engine.run import Run

DATA = os.environ.get("DATA_DIR", os.path.join(os.path.dirname(__file__), "..", "..", "data", "tables"))
AS_OF, MONTH, CHECK_TO = "2026-12-01", "2026-12", "2026-12-15"     # deliveries booked before 15 Dec are in the data


def main():
    t = load(DATA)
    runs = {m: Run(t, AS_OF, MONTH, stale_mode=m) for m in ("never", "learned")}
    res = {m: r.simulate(attribute=False) for m, r in runs.items()}
    m = runs["learned"].models
    print(f"Learned from history before {AS_OF}: {m.stale_first_n} first deliveries and {m.stale_bal_n} balance deliveries "
          f"that were already past every recorded lead time")
    for name, km in (("first delivery", m.stale_first), ("balance", m.stale_bal)):
        if km is not None:
            done = 1 - km.S
            print(f"  {name}: delivered within 14 days {done[14]:.0%}, within 30 days {done[30]:.0%}, within 60 days {done[min(60, len(done) - 1)]:.0%}"
                  f"  ({int(km.events.sum())} of {km.n} delivered by {AS_OF})")

    # ---- 1. direct check ----
    old = {s.sid: s for s in runs["never"].sources if s.kind == "with_supplier" and s.confidence == "none"}
    new = {s.sid: s for s in runs["learned"].sources}
    rc = t.receipts.copy()
    rc["grn_date"] = pd.to_datetime(rc["grn_date"])
    got = set(rc[(rc.grn_date >= pd.Timestamp(AS_OF)) & (rc.grn_date < pd.Timestamp(CHECK_TO))].po_line_id)
    off = (pd.Timestamp(CHECK_TO) - pd.Timestamp(AS_OF)).days - 1          # in stores by 14 Dec
    rows = []
    for sid, s in old.items():
        line = sid.split(":")[0]
        p_new = float((new[sid].usable <= off).mean()) if sid in new else 0.0
        rows.append({"sid": sid, "qty": s.qty, "p_old": float((s.usable <= off).mean()), "p_new": p_new,
                     "arrived": float(line in got)})
    d = pd.DataFrame(rows)
    print(f"\n1. Direct check: {len(d)} PO lines counted as never arriving on {AS_OF}")
    if len(d):
        for col, label in (("p_old", "old rule (never)"), ("p_new", "learned rule")):
            brier = float(((d[col] - d.arrived) ** 2).mean())
            print(f"   {label:18} average chance given {d[col].mean():5.1%}   arrived {d.arrived.mean():5.1%}   "
                  f"gap {abs(d[col].mean() - d.arrived.mean()) * 100:4.1f} pts   Brier {brier:.3f}")

    # ---- 2. guard: built by planned date, lines dated 1-14 Dec ----
    first_half = lambda L: L.build_date <= "2026-12-14"
    print("\n2. Built by planned date, lines dated 1-14 Dec")
    for mode in ("never", "learned"):
        c = compare(t, res[mode]["lines"], MONTH, first_half)
        x = c["date"]
        print(f"   {mode:8} predicted {x['predicted']:6.1%}  actual {x['actual']:6.1%}  calibration error {x['ece']:.4f}")
    for mode in ("never", "learned"):
        h = res[mode]["headline"]
        print(f"   {mode:8} December in month (for reference, not checkable yet): {h['score_month']:.1%}")


if __name__ == "__main__":
    main()
