"""Turn an engine result into rows for schema `app`, and read them back.

Every rollup (day / order / product / supplier) is a SUM over app.run_line or app.run_source rows of
ONE run, so the same number is the same on every screen and totals always add up.
"""
from __future__ import annotations

import json

import numpy as np
import pandas as pd

from .db import copy_df
from .engine import config
from .engine.run import Run, _offset
from .engine.stock import SHARED

CAUSES = [  # (code, label shown on the "what holds it back" bar)
    ("supplier", "Waiting on supplier"),
    ("approval", "Awaiting PO approval"),
    ("no_po", "No PO raised"),
    ("no_po_topup", "PO raised for too little"),
    ("bom", "BOM not approved"),
    ("quality_check", "In quality check"),
    ("other", "Stock taken by earlier lines or rejects"),
    ("execution", "Usual production slip"),
    ("not_built", "Not built (month is over)"),
]
KIND_TO_CAUSE = {"with_supplier": "supplier", "awaiting_approval": "approval", "no_po": "no_po", "in_qc": "quality_check"}


def _ordered_pos(run: Run) -> dict:
    """(order, part) -> PO ids raised for it, as known on the as-of date. A "no PO" need on a pair that
    already has a PO is a top-up: it was ordered, but for too little."""
    k = run.k
    m = k.pol.merge(k.po[["po_id", "so_id"]], on="po_id")
    return {key: sorted(g.po_id.unique()) for key, g in m.groupby(["so_id", "rm_code"])}


def _cause_of(sid: str, src: dict, ordered: dict | None = None) -> str:
    if sid.startswith("BOM:"):
        return "bom"
    if sid.startswith("OTHER:"):
        return "other"
    s = src[sid]
    if s.kind == "no_po" and ordered and (s.so_id, s.rm_code) in ordered:
        return "no_po_topup"
    return KIND_TO_CAUSE[s.kind]


def result_rows(run: Run, res: dict, chase: pd.DataFrame) -> dict[str, pd.DataFrame | dict]:
    k = run.k
    names = k.products.set_index("product_code")["name"].to_dict()
    cust = k.so.merge(k.customers, on="customer_id").set_index("so_id")["name"].to_dict()
    people = k.people.set_index("person_id")["name"].to_dict()
    me_off = _offset(run.month_end, run.as_of)
    blame = res["blame"]
    src = {s.sid: s for s in run.sources}
    ordered = _ordered_pos(run)

    # ---- lines ----
    L = res["lines"].copy()
    L["customer"] = L.so_id.map(cust)
    L["fg_name"] = L.fg_code.map(names)
    L["main_blocker_name"] = L.main_blocker.map(lambda r: "BOM not approved" if r == "BOM" else names.get(r) if r else None)
    lines = L[["plan_line_id", "so_id", "customer", "fg_code", "fg_name", "build_date", "planned_qty", "unit_price",
               "price_estimated", "planned_value", "built_in_month", "built_by_plan_date", "remaining",
               "exp_units_month", "exp_units_date", "exp_value_month", "exp_value_date", "p_parts_ready_month",
               "main_blocker", "main_blocker_name", "value_lost_parts", "value_lost_execution"]].copy()
    lines["build_date"] = lines.build_date.dt.date

    # ---- parts per line ----
    by_key: dict = {}
    for s in run.sources:
        d = by_key.setdefault((s.so_id, s.rm_code), {"open": 0.0, "missing": 0.0})
        d["missing" if s.kind == "no_po" else "open"] += s.gross
    pb = res["part_block"]
    bom = k.bom
    prow = []
    for row in L.itertuples(index=False):
        for b in bom[bom.fg_code == row.fg_code].itertuples(index=False):
            shared = b.rm_code in run.shared
            key = (row.so_id, b.rm_code)
            prow.append({"plan_line_id": row.plan_line_id, "rm_code": b.rm_code, "rm_name": names.get(b.rm_code),
                         "qty_per_unit": b.qty_per_fg, "need": row.remaining * b.qty_per_fg,
                         "order_stock": run.stock.qty.get((SHARED, b.rm_code) if shared else key, 0.0),
                         "order_open_qty": None if shared else by_key.get(key, {}).get("open", 0.0),
                         "order_missing_qty": None if shared else by_key.get(key, {}).get("missing", 0.0),
                         "blocks_share": (pb.get(row.plan_line_id) or {}).get(b.rm_code, 0.0),
                         "shared_pool": shared})
    parts = pd.DataFrame(prow)

    # ---- sources ----
    srow = []
    for s in run.sources:
        med = likely_day(s.usable)
        likely = None if med is None else (run.as_of + pd.Timedelta(days=med)).date()
        srow.append({"sid": s.sid, "kind": s.kind, "so_id": s.so_id, "rm_code": s.rm_code, "rm_name": names.get(s.rm_code),
                     "po_id": s.po_id, "vendor_id": s.vendor_id, "vendor_name": run.models.vendor_name.get(s.vendor_id),
                     "owner": people.get(s.owner_id, s.owner_id), "qty": s.qty,
                     "p_by_month_end": float((s.usable <= me_off).mean()), "likely_usable_date": likely,
                     "confidence": s.confidence, "holds_back": blame.get(s.sid, 0.0),
                     "detail": json.dumps({**s.detail, **({"existing_pos": ordered[(s.so_id, s.rm_code)]}
                                          if s.kind == "no_po" and (s.so_id, s.rm_code) in ordered else {})}, default=str)})
    sources = pd.DataFrame(srow)

    # ---- causes (add up exactly to value at risk) ----
    tot = {c: 0.0 for c, _ in CAUSES}
    for sid, v in blame.items():
        tot[_cause_of(sid, src, ordered)] += v
    tot["execution"] = res["headline"]["value_at_risk_execution"]
    tot["not_built"] = res["headline"]["value_not_built"]
    causes = pd.DataFrame([{"cause": c, "label": lab, "value": tot[c], "sort_order": i} for i, (c, lab) in enumerate(CAUSES)])

    # ---- single points of failure: how many of this month's orders each supplier holds back ----
    sup_orders: dict = {}
    for sid, v in blame.items():
        if v > 1e4 and sid in src and src[sid].vendor_id:
            sup_orders.setdefault(run.models.vendor_name.get(src[sid].vendor_id), set()).add(src[sid].so_id)

    # ---- chase ----
    ch = chase.rename(columns={"value": "holds_back", "confidence": "confidence"}).copy()
    ch["supplier_orders"] = ch.supplier.map(lambda v: len(sup_orders.get(v, ())) if v else None)
    for i, r in ch[ch.kind == "no_po"].iterrows():        # top-ups: say which PO was too small
        pos = ordered.get(tuple(r.key.split(":")[1:3]))
        if pos:
            had = ", ".join(pos[:2]) + (f" +{len(pos) - 2}" if len(pos) > 2 else "")
            ch.at[i, "action"] = f"Raise a top-up PO for {r.parts} for {r.so_id} (supplier {r.supplier})"
            ch.at[i, "why"] = f"Ordered too little: {had} does not cover the plan"
    ch["sids"] = ch.sids.map(lambda x: json.dumps(list(x)) if isinstance(x, (list, tuple)) else json.dumps([]))
    ch = ch[["rank", "key", "kind", "action", "owner", "so_id", "po_id", "supplier", "parts", "gain_pts", "gain_value",
             "holds_back", "p_in_time", "confidence", "why", "what_if", "need_date", "decide_by", "deadline",
             "if_done_today", "supplier_orders", "sids", "wait_cost"]]
    ch["supplier_orders"] = ch.supplier_orders.astype("Int64")

    # ---- per order: when could it be ready (likely 50% / safe 80%), as things stand and if acted on today ----
    o1, o2 = run.order_ready(), run.order_ready(act_today=True)
    orders = o1.merge(o2.rename(columns={"ready_p50": "act_p50", "ready_p80": "act_p80"}), on=["so_id", "last_plan_date"])
    so_info = k.so.set_index("so_id")
    orders.insert(1, "customer", orders.so_id.map(cust))
    orders.insert(2, "due_date", orders.so_id.map(lambda x: so_info.due_date.get(x).date() if x in so_info.index else None))
    orders = orders[["so_id", "customer", "due_date", "last_plan_date", "ready_p50", "ready_p80", "act_p50", "act_p80"]]

    # ---- headline ----
    h = dict(res["headline"])
    ex = res["exec"]
    excl = run.scored_all[run.scored_all.excluded]
    h.update({
        "month_end": run.month_end.date().isoformat(),
        "exec_in_month": ex.in_month, "exec_by_date": ex.by_plan_date, "exec_note": ex.note,
        "exec_months": ex.months_used,
        "excluded": [{"so_id": r.so_id, "fg_code": r.fg_code, "units": int(r.planned_qty), "reason": r.exclude_reason}
                     for r in excl.groupby(["so_id", "fg_code", "exclude_reason"]).planned_qty.sum().reset_index().itertuples()],
        "estimated_price_lines": int(L.price_estimated.sum()),
        "stock_snapshot": run.stock.snapshot_date.date().isoformat() if run.stock.snapshot_date is not None else None,
        "stock_estimated_parts": sorted(run.stock.estimated_parts),
        "uncovered_mode": run.uncovered_mode,
        "orders_in_plan": int(L.so_id.nunique()),
        "orders_at_risk": int(L[L.exp_units_month < L.planned_qty - 1e-6].so_id.nunique()),
    })
    return {"headline": h, "lines": lines, "parts": parts, "sources": sources, "causes": causes, "chase": ch,
            "orders": orders, "flags": run.flags}


def save_run(conn, as_of, month: str, data_hash: str, run: Run, rows: dict, seconds: float) -> int:
    with conn.transaction():
        conn.execute("DELETE FROM app.score_run WHERE as_of=%s AND month=%s AND engine_version=%s AND data_hash=%s",
                     (as_of, month, config.ENGINE_VERSION, data_hash))
        run_id = conn.execute(
            "INSERT INTO app.score_run (as_of, month, engine_version, data_hash, uncovered_mode, n_sims, seed, seconds) "
            "VALUES (%s,%s,%s,%s,%s,%s,%s,%s) RETURNING run_id",
            (as_of, month, config.ENGINE_VERSION, data_hash, run.uncovered_mode, run.n, config.SEED, seconds)).fetchone()[0]
        conn.execute("INSERT INTO app.run_headline (run_id, headline) VALUES (%s, %s)",
                     (run_id, json.dumps(rows["headline"], default=_json_default)))
        for table, key in (("app.run_line", "lines"), ("app.run_part", "parts"), ("app.run_source", "sources"),
                           ("app.run_cause", "causes"), ("app.run_chase", "chase"), ("app.run_order", "orders")):
            df = rows[key].copy()
            df.insert(0, "run_id", run_id)
            copy_df(conn, table, df)
        conn.execute("DELETE FROM app.data_flag WHERE as_of=%s AND data_hash=%s", (as_of, data_hash))
        for f in rows["flags"]:
            conn.execute("INSERT INTO app.data_flag (code, source_table, ref, message, handling, as_of, data_hash) "
                         "VALUES (%s,%s,%s,%s,%s,%s,%s)", (f.code, f.table, f.ref, f.message, f.handling, as_of, data_hash))
    return run_id


def _json_default(o):
    if isinstance(o, (np.floating, np.integer)):
        return o.item()
    if isinstance(o, (pd.Timestamp,)):
        return o.isoformat()
    return str(o)


def find_run(conn, as_of, month: str, data_hash: str):
    row = conn.execute("SELECT run_id FROM app.score_run WHERE as_of=%s AND month=%s AND engine_version=%s AND data_hash=%s",
                       (as_of, month, config.ENGINE_VERSION, data_hash)).fetchone()
    return row[0] if row else None


def likely_day(usable: np.ndarray) -> int | None:
    """Median arrival day, or None if it does not arrive in more than half the futures.
    Uses a real simulated day ("higher"), never an average of a day and "never" (that overflowed once)."""
    med = np.quantile(usable, 0.5, method="higher")
    return int(med) if med < config.INF_DAY else None


# ------------------------------------------------------------------ reads (all sums over one run)
ROLLUP_SQL = """
SELECT {key} AS key{extra},
       COUNT(*) AS lines,
       SUM(planned_qty) AS planned_units, SUM(planned_value) AS planned_value,
       SUM(exp_units_month) AS exp_units_month, SUM(exp_units_date) AS exp_units_date,
       SUM(exp_value_month) AS exp_value_month, SUM(exp_value_date) AS exp_value_date,
       SUM(built_in_month) AS built_in_month,
       SUM(exp_value_month) / NULLIF(SUM(planned_value), 0) AS score_month,
       SUM(exp_value_date) / NULLIF(SUM(planned_value), 0) AS score_date,
       SUM(exp_units_month) / NULLIF(SUM(planned_qty), 0) AS score_month_units,
       SUM(planned_value) - SUM(exp_value_month) AS value_at_risk
FROM app.run_line WHERE run_id = %s {where}
GROUP BY {key}{extra_group} ORDER BY {order}
"""


def rollup(conn, run_id: int, by: str, where: str = "", params: tuple = ()) -> list[dict]:
    spec = {
        "day": ("build_date", "", "", "build_date"),
        "order": ("so_id", ", MIN(customer) AS customer", "", "value_at_risk DESC"),
        "product": ("fg_code", ", MIN(fg_name) AS name, COUNT(DISTINCT so_id) AS orders", "", "value_at_risk DESC"),
        "customer": ("customer", "", "", "value_at_risk DESC"),
    }[by]
    sql = ROLLUP_SQL.format(key=spec[0], extra=spec[1], extra_group=spec[2], order=spec[3], where=where)
    return _dicts(conn, sql, (run_id, *params))


def _dicts(conn, sql: str, params: tuple = ()) -> list[dict]:
    with conn.cursor() as cur:
        cur.execute(sql, params)
        cols = [d.name for d in cur.description]
        return [dict(zip(cols, r)) for r in cur.fetchall()]
