"""Early-warning signals shown next to the score. They read the data known on the as-of date and never
change the score itself.

Supplier getting slower: the share of a supplier's PO lines delivered within HORIZON days of approval,
for lines approved in the last RECENT_DAYS vs earlier. Only lines approved at least HORIZON days before
the as-of date count, so every line has had the full HORIZON days to arrive: lines still open are not
left out (a plain median of delivered lines would drop them and make recent POs look faster than they are).
"""
from __future__ import annotations

import pandas as pd

from .engine.asof import known_at

HORIZON = 10                 # "delivered within 10 days of approval"
RECENT_DAYS = 60             # recent = approved in the 60 days before (as-of - HORIZON)
MIN_RECENT, MIN_OLDER = 8, 10
MIN_DROP = 0.15              # 15 points fewer delivered within HORIZON days


def supplier_slowing(tables, as_of: str) -> list[dict]:
    a = pd.Timestamp(as_of)
    k = known_at(tables, a)
    po = k.po[k.po.approved_at.notna() & (k.po.approved_at < a)][["po_id", "vendor_id", "approved_at"]]
    lines = k.pol[["po_line_id", "po_id"]].merge(po, on="po_id")
    first = k.receipts.groupby("po_line_id").grn_date.min().rename("first_grn")
    lines = lines.merge(first, on="po_line_id", how="left")
    lines["days"] = (lines.first_grn - lines.approved_at).dt.days.clip(lower=0)   # NaN = not delivered yet
    rec_end = a - pd.Timedelta(days=HORIZON)
    old_end = rec_end - pd.Timedelta(days=RECENT_DAYS)
    names = k.vendors.set_index("vendor_id")["name"].to_dict()
    out = []
    for v, g in lines.groupby("vendor_id"):
        rec = g[(g.approved_at >= old_end) & (g.approved_at < rec_end)]
        old = g[g.approved_at < old_end]
        if len(rec) < MIN_RECENT or len(old) < MIN_OLDER:
            continue
        r, o = float((rec.days <= HORIZON).mean()), float((old.days <= HORIZON).mean())
        if o - r >= MIN_DROP:
            out.append({"vendor_id": v, "supplier": names.get(v, v), "horizon_days": HORIZON,
                        "recent_share": r, "older_share": o, "recent_lines": int(len(rec)), "older_lines": int(len(old))})
    return sorted(out, key=lambda x: x["recent_share"] - x["older_share"])
