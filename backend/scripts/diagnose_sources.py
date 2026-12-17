"""Diagnosis: of the value a run blames on each kind of source, how much actually arrived in the month?

Splits supplier POs by which history judged them (supplier's own / lane / nothing on record), so the
"old POs judged on the lane average are too gloomy" finding can be checked on any month.

Usage: python -m scripts.diagnose_sources 2026-10-05 2026-10
"""
from __future__ import annotations

import os
import sys

import pandas as pd

from app.engine.loader import load
from app.engine.score import score

DATA = os.environ.get("DATA_DIR", os.path.join(os.path.dirname(__file__), "..", "..", "data", "tables"))


def main(as_of: str, month: str):
    t = load(DATA)
    res = score(t, as_of, month)
    run = res["run"]
    me = pd.Period(month).end_time.normalize()
    rc = t.receipts.copy()
    rc["grn_date"] = pd.to_datetime(rc["grn_date"])
    got = set(rc[(rc["grn_date"] >= pd.Timestamp(as_of)) & (rc["grn_date"] <= me)]["po_line_id"])

    rows = []
    for s in run.sources:
        v = res["blame"].get(s.sid, 0.0)
        if v <= 0:
            continue
        if s.kind == "with_supplier":
            grp = "PO with supplier: " + ("nothing on record" if s.confidence == "none" else f"judged on {s.level}")
        else:
            grp = s.kind
        line = s.sid.split(":")[0]
        me_off = (me - pd.Timestamp(as_of)).days
        p_pred = float((s.usable <= me_off).mean())
        rows.append({"group": grp, "value": v, "p": p_pred, "arrived": (line in got) if s.kind in ("with_supplier", "awaiting_approval", "in_qc") else None})
    df = pd.DataFrame(rows)
    print(f"\nAs of {as_of}, month {month}: value blamed by source, and share whose PO line had a delivery in the month")
    for g, d in df.groupby("group"):
        arr = d.dropna(subset=["arrived"])
        share = (arr["value"] * arr["arrived"].astype(float)).sum() / arr["value"].sum() if len(arr) else float("nan")
        pred = (d["value"] * d["p"]).sum() / d["value"].sum()
        print(f"  {g:45} Rs {d['value'].sum() / 1e7:5.2f} cr   chance we gave: {pred:4.0%}   arrived in month: {share:5.0%}")
    h = res["headline"]
    print(f"  headline in month {h['score_month']:.1%} (likely {h['score_month_p10']:.1%}-{h['score_month_p90']:.1%})")


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
