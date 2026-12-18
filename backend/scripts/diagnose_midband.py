"""Diagnosis only (the engine is not changed): why are lines predicted 30-50% built in the month
actually built much more?

For each scored line it re-plays the engine's own month pass and records which part limited it.
For each limiting (order, part) it compares, over the scoring window:
  expected  = stock on the as-of date + each source's quantity x its chance of being usable by month end
  own       = stock on the as-of date + quality-passed deliveries on THIS order's POs in the window
  used      = parts the order's actual builds consumed in the window (builds x BOM)
Extra parts used beyond what we expected are split into
  - own supply came in better than expected, by the kind of source that delivered
    (supplier history / lane / all suppliers / older than any record / awaiting approval / no PO yet)
  - built with more than the order's own supply: parts came from another order's or the shared stock.

Usage: python -m scripts.diagnose_midband 2026-10-05 2026-10
"""
from __future__ import annotations

import os
import sys

import numpy as np
import pandas as pd

from app.engine.backtest import compare
from app.engine.loader import load
from app.engine.run import _offset
from app.engine.score import score
from app.engine.stock import SHARED, consumption, passes_by_day

DATA = os.environ.get("DATA_DIR", os.path.join(os.path.dirname(__file__), "..", "..", "data", "tables"))


def source_group(s) -> str:
    if s.kind == "with_supplier":
        if s.confidence == "none":
            return "PO older than any record (never)"
        if s.confidence == "stale":
            return "PO older than any record (P19 rule)"
        return f"PO judged on {s.level}"
    if s.kind == "awaiting_approval":
        return "awaiting approval (never)" if s.confidence == "none" else "awaiting approval"
    return {"no_po": "no PO yet", "in_qc": "in quality check"}.get(s.kind, s.kind)


def main(as_of: str, month: str, lo: float = 0.3, hi: float = 0.5):
    t = load(DATA)
    res = score(t, as_of, month)
    run = res["run"]
    k = run.k
    c = compare(t, res["lines"], month)
    L = c["_lines"].copy()
    L["pred"] = L.exp_units_month / L.planned_qty
    L["act"] = L.act_built_in_month / L.planned_qty
    print(f"\n=== as of {as_of}, month {month}: built in month, predicted {c['month']['predicted']:.1%} vs actual {c['month']['actual']:.1%}")
    print(pd.DataFrame(c["month"]["table"]).to_string(index=False, float_format=lambda v: f"{v:.3f}"))

    # ---- replay the month pass, recording each scored line's limiting parts
    n, me_off = run.n, _offset(run.month_end, run.as_of)
    mats = {key: (np.vstack([run.sources[i].usable for i in idx]), np.array([run.sources[i].qty for i in idx]), idx)
            for key, idx in run.src_by_key.items()}
    used, limit = {}, {}

    def avail(key):
        base = run.stock.qty.get(key, 0.0)
        if key in mats:
            U, q, _ = mats[key]
            return base + q @ (U <= me_off)
        return np.full(n, base)

    for row in run.queue.itertuples(index=False):
        parts = run.parts_of.get(row.fg_code, [])
        if row.fg_code in run.pending_fg or not parts:
            continue
        r = float(row.remaining)
        fr = np.vstack([(avail((row.so_id, rm)) - used.get((row.so_id, rm), 0.0)) / q for rm, q in parts])
        b = np.clip(fr.min(axis=0), 0, r)
        for rm, q in parts:
            used[(row.so_id, rm)] = used.get((row.so_id, rm), 0.0) + b * q
        if row.is_scored:
            mn = fr.min(axis=0)
            binding = (fr <= mn + 1e-9) & (b < r - 1e-9)
            limit[row.plan_line_id] = {rm: float(binding[p].mean()) for p, (rm, _) in enumerate(parts) if binding[p].any()}

    mid = L[(L.pred >= lo) & (L.pred < hi)].copy()
    mid["gap_value"] = (mid.act - mid.pred) * mid.planned_value
    print(f"\nLines predicted {lo:.0%}-{hi:.0%}: {len(mid)} lines, Rs {mid.planned_value.sum() / 1e7:.2f} cr planned; "
          f"predicted {np.average(mid.pred, weights=mid.planned_value):.1%}, actual {np.average(mid.act, weights=mid.planned_value):.1%}; "
          f"value built above prediction Rs {mid.gap_value.sum() / 1e7:.2f} cr")

    # ---- what actually came in / was used per (order, part) in the window
    start, end = run.as_of, run.month_end
    ps = passes_by_day(t)          # outcomes: full tables, not the as-of view
    ps = ps[(ps.day >= start) & (ps.day <= end)]
    shared = run.stock.shared_parts
    cons = consumption(t)
    cons = cons[(cons.build_date >= start) & (cons.build_date <= end)]
    cons = cons.assign(key_so=cons.so_id.where(~cons.rm_code.isin(shared), SHARED))
    used_act = cons.groupby(["key_so", "rm_code"]).used.sum().to_dict()
    passed_by_line = ps.groupby("po_line_id").qty_passed.sum().to_dict()

    # sources: expected vs actually passed in the window (a line split in first delivery + balance counted once)
    src_rows = []
    for key, (U, q, idx) in mats.items():
        seen = set()
        for j, i in enumerate(idx):
            s = run.sources[i]
            pol = s.sid.split(":")[0]
            got = 0.0
            if s.kind in ("with_supplier", "awaiting_approval", "in_qc") and pol not in seen:
                seen.add(pol)
                got = passed_by_line.get(pol, 0.0)
            src_rows.append({"key": key, "group": source_group(s), "exp": float(q[j] * (U[j] <= me_off).mean()), "got": got})
    S = pd.DataFrame(src_rows)
    # "no PO yet": deliveries on POs raised after the as-of date for that order and part
    po = t.po.merge(t.pol[["po_line_id", "po_id", "rm_code"]], on="po_id")
    new_pol = set(po[po.created_at >= start].po_line_id)
    new_got = ps[ps.po_line_id.isin(new_pol)].groupby(["so_id", "rm_code"]).qty_passed.sum().to_dict()

    rows = []
    for pl, lim in limit.items():
        if pl not in mid.index:
            continue
        line = mid.loc[pl]
        top = max(lim, key=lim.get)
        key = (line.so_id, top) if top not in shared else (SHARED, top)
        stock0 = run.stock.qty.get(key, 0.0)
        s = S[S.key == key]
        expected = stock0 + s.exp.sum()
        own = stock0 + s.got.sum() + new_got.get(key, 0.0)
        use = used_act.get(key, 0.0)
        extra = max(use - expected, 0.0)
        moved = max(use - own, 0.0)
        by_src = (s.assign(surplus=(s.got - s.exp).clip(lower=0)).groupby("group").surplus.sum())
        if new_got.get(key, 0.0) > 0:
            by_src.loc["no PO yet (new PO delivered)"] = new_got[key]
        rows.append({"plan_line_id": pl, "so_id": line.so_id, "part": top, "pred": line.pred, "act": line.act,
                     "gap_value": line.gap_value, "expected": expected, "own": own, "used": use,
                     "extra": extra, "moved": min(moved, extra), "by_src": by_src.to_dict()})
    D = pd.DataFrame(rows)
    over = D[D.gap_value > 0]
    # split each over-performing line's extra value between "moved stock" and source groups, by parts
    split = {}
    for r in over.itertuples(index=False):
        if r.extra <= 0:
            split["limiting part used no more than expected (other part / execution)"] = split.get(
                "limiting part used no more than expected (other part / execution)", 0.0) + r.gap_value
            continue
        f_moved = r.moved / r.extra
        split["built with more than own supply (stock from another order)"] = split.get(
            "built with more than own supply (stock from another order)", 0.0) + r.gap_value * f_moved
        rest = r.gap_value * (1 - f_moved)
        tot = sum(r.by_src.values())
        for g, v in r.by_src.items():
            if tot > 0:
                split[f"own supply better than expected: {g}"] = split.get(f"own supply better than expected: {g}", 0.0) + rest * v / tot
        if tot <= 0 and rest > 0:
            split["own supply better than expected: unexplained"] = split.get("own supply better than expected: unexplained", 0.0) + rest
    tot = sum(split.values())
    print(f"\nOver-performing mid-band lines: {len(over)} of {len(D)}; value above prediction Rs {over.gap_value.sum() / 1e7:.2f} cr")
    for g, v in sorted(split.items(), key=lambda x: -x[1]):
        print(f"  {g:75} Rs {v / 1e7:5.2f} cr  {v / tot:5.0%}")

    # whole-month view of stock moving: builds that used more of a part than the order had (own stock + own passes)
    own_in = ps.assign(key_so=ps.so_id.where(~ps.rm_code.isin(shared), SHARED)).groupby(["key_so", "rm_code"]).qty_passed.sum()
    moved_all = 0.0
    keys = set(used_act) | set(own_in.index)
    over_keys = []
    for key in keys:
        if key[0] == SHARED:
            continue
        own = run.stock.qty.get(key, 0.0) + own_in.get(key, 0.0)
        m = used_act.get(key, 0.0) - own
        if m > 0.5:
            over_keys.append((key, m))
            moved_all += m
    price = t.pol.groupby("rm_code").unit_price.median()
    print(f"\nWhole month: (order, part) pairs whose builds used more than the order's own stock + deliveries: {len(over_keys)} "
          f"({sum(m * price.get(key[1], 0) for key, m in over_keys) / 1e7:.2f} cr of parts at PO price)")
    return D, split


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
