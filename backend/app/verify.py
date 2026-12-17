"""Did it work? Check an earlier chase list against what the data shows happened afterwards.

No buttons, no manual marking: an action counts as done only if later data shows it -
a PO approved, a delivery booked, a quality check done, or a new PO raised for that order and part.
Then each order's number then vs now says whether it is back on track.
"""
from __future__ import annotations

import json

import pandas as pd

from . import store

BACK_ON_TRACK = 0.5      # same cut as the green band: half or more of the order gets built


def _done(t, item: dict, start: pd.Timestamp, end: pd.Timestamp) -> tuple[str | None, str]:
    """(date done or None, plain words). Only what the data can show."""
    kind = item["kind"]
    sids = [s.split(":balance")[0] for s in json.loads(item["sids"] or "[]")]
    if kind == "awaiting_approval":
        po = t.po[t.po.po_id == item["po_id"]]
        d = pd.to_datetime(po.approved_at).dropna()
        d = d[(d >= start) & (d < end)]
        return (d.min().date().isoformat(), "approved") if len(d) else (None, "still not approved")
    if kind == "with_supplier":
        rc = t.receipts[t.receipts.po_line_id.isin(sids)]
        d = pd.to_datetime(rc.grn_date)
        d = d[(d >= start) & (d < end)]
        return (d.min().date().isoformat(), "delivered") if len(d) else (None, "nothing delivered yet")
    if kind == "in_qc":
        ids = [s.replace("QC:", "") for s in sids]
        q = t.qc[t.qc.receipt_id.isin(ids)]
        d = pd.to_datetime(q.checked_at)
        d = d[(d >= start) & (d < end)]
        return (d.min().date().isoformat(), "checked") if len(d) else (None, "not checked yet")
    if kind == "no_po":
        so, rm = sids[0].split(":")[1:3] if sids else (item.get("so_id"), None)
        lines = t.pol.merge(t.po[["po_id", "so_id", "created_at"]], on="po_id")
        hit = lines[(lines.so_id == so) & (lines.rm_code == rm)]
        d = pd.to_datetime(hit.created_at)
        d = d[(d >= start) & (d < end)]
        return (d.min().date().isoformat(), "PO raised") if len(d) else (None, "still no PO")
    return None, "can't tell: the data has no BOM approval dates"


def did_it_work(t, conn, from_run: int, to_run: int, start: str, end: str, top: int = 15) -> dict:
    s, e = pd.Timestamp(start), pd.Timestamp(end)
    items = conn.execute(
        "SELECT key, kind, action, owner, so_id, po_id, sids, gain_pts, holds_back FROM app.run_chase "
        "WHERE run_id=%s ORDER BY rank", (from_run,)).fetchall()
    cols = ["key", "kind", "action", "owner", "so_id", "po_id", "sids", "gain_pts", "holds_back"]
    items = [dict(zip(cols, r)) for r in items]
    before = _order_scores(conn, from_run)
    after = _order_scores(conn, to_run)

    rows, done_orders, all_orders = [], set(), set()
    for it in items:
        when, words = _done(t, it, s, e)
        if it["so_id"]:
            all_orders.add(it["so_id"])
            if when:
                done_orders.add(it["so_id"])
        b, a = before.get(it["so_id"]), after.get(it["so_id"])
        rows.append({**{k: it[k] for k in ("key", "kind", "action", "owner", "so_id", "gain_pts", "holds_back")},
                     "done_on": when, "what_happened": words, "order_before": b, "order_after": a,
                     "back_on_track": None if a is None else a >= BACK_ON_TRACK})

    def avg_change(ids):
        ch = [after[o] - before[o] for o in ids if o in after and o in before]
        return (sum(ch) / len(ch) * 100, len(ch)) if ch else (None, 0)

    done_ch, n_done = avg_change(done_orders)
    not_ch, n_not = avg_change(all_orders - done_orders)
    checkable = [r for r in rows if r["kind"] != "bom"]
    return {
        "from": start, "to": end,
        "actions": len(checkable), "done": sum(1 for r in checkable if r["done_on"]),
        "value_done": sum(r["holds_back"] for r in checkable if r["done_on"]),
        "value_total": sum(r["holds_back"] for r in checkable),
        "orders_acted_on": {"orders": n_done, "avg_change_pts": done_ch},
        "orders_not_acted_on": {"orders": n_not, "avg_change_pts": not_ch},
        "items": rows[:top],
    }


def _order_scores(conn, run_id: int) -> dict:
    """Each order's share of plan value built in the month (same roll-up as the Orders page)."""
    return {r["key"]: float(r["score_month"]) for r in store.rollup(conn, run_id, "order")}
