"""PLANTHRU API (serves the Plan Readiness score).

Every scoring endpoint takes ?as_of=YYYY-MM-DD&month=YYYY-MM (defaults: today in the data, December).
If that result is still being worked out, the endpoint answers HTTP 202:
    {"status": "working", "message": "Working it out...", "progress": {...}}
so the screens can show a friendly message and ask again; never an error or a blank page.
"""
from __future__ import annotations

import json
from concurrent.futures import ThreadPoolExecutor
import logging
import os
from contextlib import asynccontextmanager

import pandas as pd
from fastapi import FastAPI, Query, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from . import signals, data_quality, db, inbox, store, verify
from .engine import config
from .engine.score import _overrides
from .service import FORECAST_FROM, MONTH_NAME, MONTHS, TODAY, NotReady, Service

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")

DATA_DIR = os.environ.get("DATA_DIR", os.path.join(os.path.dirname(__file__), "..", "..", "data", "tables"))
DEFAULT_AS_OF = TODAY.date().isoformat()
DEFAULT_MONTH = "2026-12"
SPOF_SHARE = 0.25   # a supplier holding back at least a quarter of the month's orders is a single point of failure


class Change(BaseModel):
    usable_on: str                      # YYYY-MM-DD: the day it is usable in stores
    po_id: str | None = None            # a whole PO arrives
    sid: str | None = None              # one source (PO line, check, missing PO)
    so_id: str | None = None            # with rm_code: everything still due for that part arrives
    rm_code: str | None = None

class WhatIf(BaseModel):
    as_of: str = DEFAULT_AS_OF
    month: str = DEFAULT_MONTH
    changes: list[Change] = []
    actions: list[str] = []                 # chase list keys: done "today" the same way the chase list values them



def create_app(service: Service | None = None) -> FastAPI:
    svc = service or Service(DATA_DIR)

    @asynccontextmanager
    async def lifespan(app):
        svc.start()
        yield

    app = FastAPI(title="PLANTHRU API", version=config.ENGINE_VERSION, lifespan=lifespan)
    app.state.svc = svc

    @app.exception_handler(NotReady)
    async def not_ready(_: Request, e: NotReady):
        return JSONResponse(status_code=202, content={"status": "working", "message": e.message, "progress": e.progress})

    @app.exception_handler(RuntimeError)
    async def failed(_: Request, e: RuntimeError):
        return JSONResponse(status_code=503, content={"status": "error", "message": str(e)})

    @app.exception_handler(ValueError)
    async def bad_input(_: Request, e: ValueError):
        return JSONResponse(status_code=400, content={"status": "error", "message": str(e)})

    def conn():
        return db.connect(svc.db_url)

    def rid(as_of: str, month: str) -> int:
        a, m = svc.validate(as_of, month)
        return svc.run_id(a, m)

    def headline(c, run_id: int) -> dict:
        return c.execute("SELECT headline FROM app.run_headline WHERE run_id=%s", (run_id,)).fetchone()[0]

    # ------------------------------------------------------------------ status
    @app.get("/api/health")
    def health():
        return {"ok": True}

    @app.get("/api/status")
    def status():
        p = svc.progress()
        return {**p, "message": "Ready" if p["state"] == "ready" else
                ("Something went wrong while starting" if p["state"] == "error" else "Working it out...")}

    @app.get("/api/months")
    def months():
        return {"today": DEFAULT_AS_OF, "default_month": DEFAULT_MONTH, "months": MONTHS}

    # ------------------------------------------------------------------ month view
    @app.get("/api/score")
    def score(as_of: str = DEFAULT_AS_OF, month: str = DEFAULT_MONTH):
        r = rid(as_of, month)
        with conn() as c:
            h = headline(c, r)
            causes = store._dicts(c, "SELECT cause, label, value FROM app.run_cause WHERE run_id=%s ORDER BY sort_order", (r,))
            bt = c.execute("SELECT measure, predicted, actual FROM app.backtest_result WHERE engine_version=%s AND data_hash=%s "
                           "AND month='2026-11' AND as_of='2026-11-01'", (config.ENGINE_VERSION, svc.data_hash)).fetchall()
        note = None
        bt = {m: (p, a) for m, p, a in bt}
        if "month" in bt and svc.validate(as_of, month)[0] >= "2026-12-01":          # November's result is only known from 1 Dec
            diff = (bt["month"][1] - bt["month"][0]) * 100
            word = "cautious" if diff > 0 else "optimistic"
            note = {"text": f"Last back-test: this forecast was {abs(diff):.1f} points {word} for November",
                    "predicted": bt["month"][0], "actual": bt["month"][1]}
        return {"as_of": as_of, "month": month, "headline": h, "causes": causes, "backtest_note": note}

    @app.get("/api/trend")
    def trend(month: str = DEFAULT_MONTH, as_of: str = DEFAULT_AS_OF):
        """The score for this month on every date worked out so far, up to and including as_of
        (weekly dates, plus any picked on request): nothing dated after the date being viewed."""
        as_of, month = svc.validate(as_of, month)
        with conn() as c:
            rows = c.execute(
                "SELECT r.as_of, h.headline FROM app.score_run r JOIN app.run_headline h USING (run_id) "
                "WHERE r.month=%s AND r.as_of<=%s AND r.engine_version=%s AND r.data_hash=%s ORDER BY r.as_of",
                (month, as_of, config.ENGINE_VERSION, svc.data_hash)).fetchall()
        points = [{"as_of": str(a), "score_month": h["score_month"], "p10": h["score_month_p10"], "p90": h["score_month_p90"],
                   "score_date": h["score_date"], "final": bool(h.get("final"))} for a, h in rows]
        waiting = [a for a, m in svc.trend if m == month and a <= as_of and a not in {p["as_of"] for p in points}]
        return {"month": month, "points": points, "still_working_out": waiting}

    @app.get("/api/did-it-work")
    def did_it_work(month: str = DEFAULT_MONTH, as_of: str = DEFAULT_AS_OF):
        """The chase list from the start of the month, checked against what the data showed by the as-of date.

        Only data known on the as-of date is used (dated before it, like `known_at`): the check window ends at the
        as-of date (or month end, if earlier), and "now" order numbers are the as-of run. On or before the list's
        own date there is nothing to check yet."""
        lists = {"2026-12": ("2026-12-01", "2027-01-01"), "2026-11": ("2026-11-01", "2026-12-01")}
        if month not in lists:
            raise ValueError("Can be checked for November (1 Nov list) and December (1 Dec list).")
        as_of, month = svc.validate(as_of, month)
        start, month_end = lists[month]
        if as_of <= start:
            return {"status": "too_early", "from": start, "as_of": as_of,
                    "message": "Not enough time has passed to check this yet."}
        end = min(as_of, month_end)
        a, b = rid(start, month), rid(as_of, month)
        with conn() as c:
            out = verify.did_it_work(svc.tables, c, a, b, start, end)
        out["status"] = "checked"
        out["as_of"] = as_of
        out["final"] = as_of >= month_end          # the whole month has been seen
        return out

    @app.get("/api/inbox")
    def inbox_view(customer: str | None = None, owner: str | None = None, stage: str | None = None,
                   severity: str | None = None, vendor: str | None = None, root_cause: str | None = None,
                   q: str | None = None, group: str = "customer"):
        """Value Chain Inbox: counts per stage and owner, the CEO view, 'call first' suppliers and the tree."""
        if svc.tables is None:
            raise NotReady("Working it out...", svc.progress())
        if svc.inbox is None:
            raise ValueError("The Value Chain Inbox file is not in the data folder (data/bonus/value_chain_inbox.csv).")
        if group not in ("customer", "owner", "supplier", "stage"):
            raise ValueError("Group by customer, owner, supplier or stage.")
        f = {"customer": customer, "owner": owner, "stage": stage, "severity": severity, "vendor": vendor,
             "root_cause": root_cause, "q": q}
        out = inbox.view(svc.inbox, f, group)
        out["forecast"] = _inbox_forecast()
        return out

    def _inbox_forecast() -> dict:
        """Our engine's view of inbox rows, keyed 'so_id|rm_code' (light badge only; never re-ranks the inbox).
        Uses the 15 Dec runs for December and January if they are ready; otherwise empty."""
        out = {}
        for month in ("2026-12", "2027-01"):
            try:
                r = svc.run_id(DEFAULT_AS_OF, month)
            except Exception:
                continue
            end = (pd.Period(month).end_time.normalize()).date().isoformat()
            with conn() as c:
                srcs = store._dicts(c, "SELECT sid, so_id, rm_code, p_by_month_end FROM app.run_source WHERE run_id=%s", (r,))
                chase = store._dicts(c, "SELECT sids, decide_by, so_id FROM app.run_chase WHERE run_id=%s", (r,))
            dec = {}
            for ch in chase:
                for sid in json.loads(ch["sids"] or "[]"):
                    if ch["decide_by"] is not None:
                        dec[sid] = min(dec.get(sid, ch["decide_by"]), ch["decide_by"])
            for s in srcs:
                k = f"{s['so_id']}|{s['rm_code']}"
                cur = out.get((month, k))
                p = float(s["p_by_month_end"])
                d = dec.get(s["sid"])
                if cur is None:
                    out[(month, k)] = {"month": month, "by": end, "chance": p, "decide_by": d}
                else:                                   # several sources for one part: all must arrive -> lowest chance
                    cur["chance"] = min(cur["chance"], p)
                    if d is not None and (cur["decide_by"] is None or d < cur["decide_by"]):
                        cur["decide_by"] = d
        return {f"{m}|{k}": {**v, "decide_by": v["decide_by"].isoformat() if v["decide_by"] else None} for (m, k), v in out.items()}

    @app.get("/api/days")
    def days(as_of: str = DEFAULT_AS_OF, month: str = DEFAULT_MONTH):
        r = rid(as_of, month)
        with conn() as c:
            return {"days": store.rollup(c, r, "day")}

    @app.get("/api/orders")
    def orders(as_of: str = DEFAULT_AS_OF, month: str = DEFAULT_MONTH, day: str | None = None, customer: str | None = None):
        r = rid(as_of, month)
        conds, ps = [], []
        if day:
            conds.append("build_date = %s"); ps.append(day)
        if customer:
            conds.append("customer = %s"); ps.append(customer)
        where, params = "".join(f" AND {x}" for x in conds), tuple(ps)
        with conn() as c:
            rows = store.rollup(c, r, "order", where, params)
            dates = {x["so_id"]: x for x in store._dicts(c, "SELECT * FROM app.run_order WHERE run_id=%s", (r,))}
        for x in rows:
            d = dates.get(x["key"], {})
            for k in ("due_date", "last_plan_date", "ready_p50", "ready_p80", "act_p50", "act_p80"):
                x[k] = d.get(k)
        return {"orders": rows}

    @app.get("/api/orders/{so_id}")
    def order_detail(so_id: str, as_of: str = DEFAULT_AS_OF, month: str = DEFAULT_MONTH):
        """Drill-down: one order -> its lines -> which parts are short -> PO -> supplier, with owners."""
        r = rid(as_of, month)
        with conn() as c:
            summary = store.rollup(c, r, "order", "AND so_id = %s", (so_id,))
            if not summary:
                raise ValueError(f"{so_id} has nothing planned in {month}.")
            lines = store._dicts(c, "SELECT * FROM app.run_line WHERE run_id=%s AND so_id=%s ORDER BY build_date, plan_line_id",
                                 (r, so_id))
            parts = store._dicts(c, "SELECT * FROM app.run_part WHERE run_id=%s AND plan_line_id = ANY(%s) AND NOT shared_pool",
                                 (r, [x["plan_line_id"] for x in lines]))
            srcs = store._dicts(c, "SELECT * FROM app.run_source WHERE run_id=%s AND so_id=%s ORDER BY holds_back DESC", (r, so_id))
            chase = store._dicts(c, "SELECT key, kind, action, owner, po_id, gain_pts, holds_back, deadline, decide_by, sids, "
                                    "confidence, why, wait_cost FROM app.run_chase WHERE run_id=%s AND so_id=%s ORDER BY rank", (r, so_id))
            dates = store._dicts(c, "SELECT * FROM app.run_order WHERE run_id=%s AND so_id=%s", (r, so_id))
            sups = {x["vendor_id"]: x for x in store._dicts(c, """
                SELECT vendor_id, MIN(vendor_name) AS vendor_name,
                       COUNT(DISTINCT so_id) FILTER (WHERE holds_back > 1e4) AS orders,   -- same rule as the Month page: held back by more than Rs 10,000
                       SUM(holds_back) AS holds_back,
                       SUM(qty * p_by_month_end) / NULLIF(SUM(qty), 0) AS share_arriving_in_time
                FROM app.run_source WHERE run_id=%s AND vendor_id IS NOT NULL GROUP BY vendor_id""", (r,))}
        by_line: dict = {}
        for p in parts:
            by_line.setdefault(p["plan_line_id"], []).append(p)
        by_part: dict = {}
        for x in srcs:
            x["detail"] = json.loads(x["detail"]) if isinstance(x["detail"], str) else x["detail"]
            x["supplier"] = sups.get(x["vendor_id"])
            by_part.setdefault(x["rm_code"], []).append(x)
        for ln in lines:
            ln["score_month"] = ln["exp_value_month"] / ln["planned_value"] if ln["planned_value"] else None
            ps = sorted(by_line.get(ln["plan_line_id"], []), key=lambda p: -p["blocks_share"])
            for p in ps:
                p["sources"] = by_part.get(p["rm_code"], [])
                p["short"] = p["need"] > p["order_stock"] + 1e-6
            ln["parts"] = ps
        return {"order": summary[0], "dates": dates[0] if dates else None, "lines": lines, "actions": chase}

    @app.get("/api/forecast-check")
    def forecast_check(month: str = DEFAULT_MONTH, as_of: str = DEFAULT_AS_OF):
        """For a finished month: what we forecast at its start vs what was actually built."""
        a, m = svc.validate(as_of, month)
        start = FORECAST_FROM[m]
        r_f, r_a = svc.run_ids([(start, m), (a, m)])
        with conn() as c:
            f, act = headline(c, r_f), headline(c, r_a)
        if not act.get("final"):
            raise ValueError(f"{MONTH_NAME.get(m, m)} is not over yet as of {a}.")
        return {"month": m, "forecast_as_of": start,
                "note": "October's first stock record is on 5 Oct, so that is the earliest honest forecast." if m == "2026-10" else None,
                "predicted": f["score_month"], "p10": f["score_month_p10"], "p90": f["score_month_p90"],
                "predicted_date": f["score_date"], "actual": act["score_month"], "actual_date": act["score_date"],
                "points_off": (act["score_month"] - f["score_month"]) * 100,
                "inside_range": f["score_month_p10"] <= act["score_month"] <= f["score_month_p90"],
                "planned_value": act["planned_value"], "built_value": act["built_value_so_far_in_month"]}

    @app.get("/api/products")
    def products(as_of: str = DEFAULT_AS_OF, month: str = DEFAULT_MONTH, day: str | None = None, so_id: str | None = None,
                 customer: str | None = None):
        r = rid(as_of, month)
        conds, params = [], []
        if customer:
            conds.append("customer = %s"); params.append(customer)
        if day:
            conds.append("build_date = %s"); params.append(day)
        if so_id:
            conds.append("so_id = %s"); params.append(so_id)
        where = "".join(f" AND {x}" for x in conds)
        with conn() as c:
            return {"products": store.rollup(c, r, "product", where, tuple(params))}

    @app.get("/api/watch-outs")
    def watch_outs(as_of: str = DEFAULT_AS_OF, month: str = DEFAULT_MONTH):
        """Plain lines under the score for what the month average can hide. All from the stored run; nothing new
        is simulated: orders that will almost surely not be built, the biggest customer's share and risk, and
        one approver holding most of the chase list."""
        r = rid(as_of, month)
        with conn() as c:
            h = headline(c, r)
            orders = store.rollup(c, r, "order")
            custs = store.rollup(c, r, "customer")
            owners = store._dicts(c, "SELECT owner, COUNT(*) AS actions FROM app.run_chase WHERE run_id=%s "
                                     "GROUP BY owner ORDER BY COUNT(*) DESC", (r,))
            appr = c.execute(
                "SELECT owner, COUNT(DISTINCT po_id), COALESCE(SUM(holds_back), 0), "
                "COUNT(DISTINCT po_id) FILTER (WHERE (detail->>'waiting_days')::float > 60), "
                "MAX((detail->>'waiting_days')::float) "
                "FROM app.run_source WHERE run_id=%s AND kind='awaiting_approval' GROUP BY owner "
                "ORDER BY 3 DESC LIMIT 1", (r,)).fetchone()
            held_by_vendor = c.execute("SELECT vendor_id, SUM(holds_back) FROM app.run_source WHERE run_id=%s "
                                       "AND vendor_id IS NOT NULL GROUP BY vendor_id", (r,)).fetchall()
            evidence = c.execute("SELECT COALESCE(confidence, 'none'), SUM(holds_back) FROM app.run_source "
                                 "WHERE run_id=%s GROUP BY 1", (r,)).fetchall()
        out: dict = {"final": bool(h.get("final")), "critical_orders": [], "biggest_customer": None, "approver": None,
                     "slowing": [], "evidence": None}
        if h.get("final"):
            return out
        # suppliers getting slower (data known on the as-of date), with what each holds back this month
        a_iso, _ = svc.validate(as_of, month)
        held = {v: x for v, x in held_by_vendor}
        out["slowing"] = [{**x, "holds_back": held.get(x["vendor_id"], 0.0)} for x in signals.supplier_slowing(svc.tables, a_iso)]
        # how much of the value held back by parts rests on each kind of evidence (P6 / P20)
        tot = sum(v for _, v in evidence) or 0.0
        if tot > 0:
            out["evidence"] = {"total": tot, **{lvl: v / tot for lvl, v in evidence}}
        planned = h["planned_value"] or 1.0
        # orders that will almost surely miss the month (under 10%) and carry a real share of it (2%+ of plan value)
        crit = [o for o in orders if o["score_month"] < 0.10 and o["value_at_risk"] >= 0.02 * planned]
        crit.sort(key=lambda o: -o["value_at_risk"])
        out["critical_orders"] = [{"so_id": o["key"], "customer": o.get("customer"), "score": o["score_month"],
                                   "value_at_risk": o["value_at_risk"], "planned_value": o["planned_value"]} for o in crit[:3]]
        out["critical_orders_total"] = len(crit)
        if custs:
            big = max(custs, key=lambda x: x["planned_value"])
            riskiest = max(custs, key=lambda x: x["value_at_risk"])
            out["biggest_customer"] = {"customer": big["key"], "share_of_plan": big["planned_value"] / planned,
                                       "value_at_risk": big["value_at_risk"], "score": big["score_month"],
                                       "also_biggest_risk": big["key"] == riskiest["key"]}
        total_actions = sum(o["actions"] for o in owners)
        if appr and owners and total_actions:
            top = owners[0]
            out["approver"] = {"owner": appr[0], "pos_waiting": appr[1], "value": appr[2], "over_60_days": appr[3],
                               "longest_days": appr[4], "actions": next((o["actions"] for o in owners if o["owner"] == appr[0]), 0),
                               "total_actions": total_actions, "is_top_owner": top["owner"] == appr[0]}
        return out

    @app.get("/api/customers")
    def customers(as_of: str = DEFAULT_AS_OF, month: str = DEFAULT_MONTH):
        r = rid(as_of, month)
        with conn() as c:
            return {"customers": store.rollup(c, r, "customer")}

    @app.get("/api/lines")
    def lines(as_of: str = DEFAULT_AS_OF, month: str = DEFAULT_MONTH, day: str | None = None,
              so_id: str | None = None, fg_code: str | None = None):
        r = rid(as_of, month)
        conds, params = ["run_id = %s"], [r]
        for col, v in (("build_date", day), ("so_id", so_id), ("fg_code", fg_code)):
            if v:
                conds.append(f"{col} = %s"); params.append(v)
        with conn() as c:
            rows = store._dicts(c, f"SELECT * FROM app.run_line WHERE {' AND '.join(conds)} ORDER BY build_date, plan_line_id",
                                tuple(params))
        for x in rows:
            x["score_month"] = x["exp_value_month"] / x["planned_value"] if x["planned_value"] else None
            x["score_date"] = x["exp_value_date"] / x["planned_value"] if x["planned_value"] else None
        return {"lines": rows}

    @app.get("/api/lines/{plan_line_id}/parts")
    def line_parts(plan_line_id: str, as_of: str = DEFAULT_AS_OF, month: str = DEFAULT_MONTH):
        r = rid(as_of, month)
        with conn() as c:
            line = store._dicts(c, "SELECT * FROM app.run_line WHERE run_id=%s AND plan_line_id=%s", (r, plan_line_id))
            if not line:
                raise ValueError(f"No plan line {plan_line_id} in {month}.")
            parts = store._dicts(c, "SELECT * FROM app.run_part WHERE run_id=%s AND plan_line_id=%s "
                                    "ORDER BY blocks_share DESC, shared_pool, rm_code", (r, plan_line_id))
            so = line[0]["so_id"]
            srcs = store._dicts(c, "SELECT * FROM app.run_source WHERE run_id=%s AND so_id=%s ORDER BY rm_code, sid", (r, so))
        by_part: dict = {}
        for s in srcs:
            by_part.setdefault(s["rm_code"], []).append(s)
        for p in parts:
            p["sources"] = by_part.get(p["rm_code"], [])
        return {"line": line[0], "parts": parts}

    @app.get("/api/sources")
    def sources(as_of: str = DEFAULT_AS_OF, month: str = DEFAULT_MONTH, po_id: str | None = None,
                vendor_id: str | None = None, so_id: str | None = None, rm_code: str | None = None):
        r = rid(as_of, month)
        conds, params = ["run_id = %s"], [r]
        for col, v in (("po_id", po_id), ("vendor_id", vendor_id), ("so_id", so_id), ("rm_code", rm_code)):
            if v:
                conds.append(f"{col} = %s"); params.append(v)
        with conn() as c:
            return {"sources": store._dicts(c, f"SELECT * FROM app.run_source WHERE {' AND '.join(conds)} "
                                               "ORDER BY holds_back DESC, sid", tuple(params))}

    @app.get("/api/suppliers")
    def suppliers(as_of: str = DEFAULT_AS_OF, month: str = DEFAULT_MONTH):
        r = rid(as_of, month)
        with conn() as c:
            return {"suppliers": store._dicts(c, """
                SELECT vendor_id, MIN(vendor_name) AS vendor_name, COUNT(*) AS open_items,
                       COUNT(DISTINCT po_id) AS pos, SUM(holds_back) AS holds_back,
                       SUM(qty * p_by_month_end) / NULLIF(SUM(qty), 0) AS share_arriving_in_time
                FROM app.run_source WHERE run_id=%s AND vendor_id IS NOT NULL
                GROUP BY vendor_id ORDER BY holds_back DESC""", (r,))}

    @app.get("/api/chase")
    def chase(as_of: str = DEFAULT_AS_OF, month: str = DEFAULT_MONTH, owner: str | None = None,
              kinds: str | None = None, limit: int = Query(50, le=500)):
        """kinds: comma list of with_supplier, awaiting_approval, no_po, in_qc, bom (e.g. January 'start now')."""
        r = rid(as_of, month)
        conds, params = ["run_id = %s"], [r]
        if owner:
            conds.append("owner = %s"); params.append(owner)
        if kinds:
            ks = [k.strip() for k in kinds.split(",") if k.strip()]
            conds.append("kind = ANY(%s)"); params.append(ks)
        with conn() as c:
            items = store._dicts(c, f"SELECT * FROM app.run_chase WHERE {' AND '.join(conds)} ORDER BY rank LIMIT %s",
                                 (*params, limit))
            total = c.execute(f"SELECT COUNT(*), COALESCE(SUM(holds_back), 0) FROM app.run_chase "
                              f"WHERE {' AND '.join(conds)}", tuple(params)).fetchone()
            owners = store._dicts(c, "SELECT owner, COUNT(*) AS actions, SUM(holds_back) AS holds_back "
                                     "FROM app.run_chase WHERE run_id=%s GROUP BY owner ORDER BY holds_back DESC", (r,))
        return {"items": items, "owners": owners, "total": {"actions": total[0], "holds_back": total[1]}}

    @app.get("/api/flow")
    def flow(as_of: str = DEFAULT_AS_OF, month: str = DEFAULT_MONTH, top: int = Query(5, ge=1, le=10)):
        """Suppliers -> late parts -> our plant -> customers, from ONE run.
        Link values = value held back on that path (the same 'holds back' as the chase list).
        Customer totals = value at risk from plan lines (same as the Orders and Customers screens)."""
        r = rid(as_of, month)
        with conn() as c:
            paths = store._dicts(c, """
                SELECT s.vendor_name AS supplier, s.rm_name AS part, l.customer, SUM(s.holds_back) AS value
                FROM app.run_source s
                JOIN (SELECT DISTINCT so_id, customer FROM app.run_line WHERE run_id = %s) l ON l.so_id = s.so_id
                WHERE s.run_id = %s AND s.holds_back > 0
                GROUP BY s.vendor_name, s.rm_name, l.customer""", (r, r))
            customers = store.rollup(c, r, "customer")
            orders = store.rollup(c, r, "order")
            sup_orders = {x["supplier"]: x["n"] for x in store._dicts(c, """
                SELECT vendor_name AS supplier, COUNT(DISTINCT so_id) AS n FROM app.run_source
                WHERE run_id=%s AND holds_back > 1e4 GROUP BY vendor_name""", (r,))}
        by_sup: dict = {}
        for p in paths:
            sup = p["supplier"] or "Supplier not known yet"
            d = by_sup.setdefault(sup, {"name": sup, "value": 0.0, "parts": {}, "customers": {}})
            d["value"] += p["value"]
            d["parts"][p["part"]] = d["parts"].get(p["part"], 0.0) + p["value"]
            d["customers"][p["customer"]] = d["customers"].get(p["customer"], 0.0) + p["value"]
        ranked = sorted(by_sup.values(), key=lambda d: -d["value"])
        shown, rest = ranked[:top], ranked[top:]
        out_s = [{"name": d["name"], "value": d["value"], "main_part": max(d["parts"], key=d["parts"].get),
                  "parts": len(d["parts"]), "customers": d["customers"], "orders": sup_orders.get(d["name"], 0)} for d in shown]
        if rest:
            merged: dict = {}
            for d in rest:
                for k, v in d["customers"].items():
                    merged[k] = merged.get(k, 0.0) + v
            out_s.append({"name": f"{len(rest)} more suppliers", "value": sum(d["value"] for d in rest), "main_part": None,
                          "parts": sum(len(d["parts"]) for d in rest), "customers": merged, "group": True})
        by_cust: dict = {}
        for o in orders:
            by_cust.setdefault(o["customer"], []).append({"so_id": o["key"], "score_month": o["score_month"],
                                                          "value_at_risk": o["value_at_risk"], "planned_value": o["planned_value"]})
        out_c = [{"name": cu["key"], "score_month": cu["score_month"], "planned_value": cu["planned_value"],
                  "value_at_risk": cu["value_at_risk"], "orders": by_cust.get(cu["key"], [])} for cu in customers]
        n_orders = len(orders)
        spof = sorted(({"supplier": k, "orders": v, "holds_back": by_sup.get(k, {}).get("value", 0.0)}
                       for k, v in sup_orders.items() if n_orders and v >= SPOF_SHARE * n_orders),
                      key=lambda x: -x["orders"])
        return {"suppliers": out_s, "customers": out_c, "orders_in_plan": n_orders, "single_points": spof,
                "held_back_by_suppliers": sum(d["value"] for d in ranked)}

    @app.get("/api/since-yesterday")
    def since_yesterday(as_of: str = DEFAULT_AS_OF, month: str = DEFAULT_MONTH):
        a, m = svc.validate(as_of, month)
        y = (pd.Timestamp(a) - pd.Timedelta(days=1)).date().isoformat()
        svc.validate(y, m)
        r_now, r_y = svc.run_ids([(a, m), (y, m)])
        with conn() as c:
            h1, h0 = headline(c, r_now), headline(c, r_y)
            movers = store._dicts(c, """
                SELECT n.plan_line_id, n.so_id, n.customer, n.fg_name, n.build_date,
                       n.exp_value_month - o.exp_value_month AS change_value,
                       n.exp_value_month / NULLIF(n.planned_value, 0) AS score_now,
                       o.exp_value_month / NULLIF(o.planned_value, 0) AS score_yesterday
                FROM app.run_line n JOIN app.run_line o ON o.plan_line_id = n.plan_line_id AND o.run_id = %s
                WHERE n.run_id = %s AND ABS(n.exp_value_month - o.exp_value_month) > 1
                ORDER BY ABS(n.exp_value_month - o.exp_value_month) DESC LIMIT 5""", (r_y, r_now))
            new = store._dicts(c, "SELECT action, owner, gain_pts FROM app.run_chase WHERE run_id=%s AND rank <= 20 AND key NOT IN "
                                  "(SELECT key FROM app.run_chase WHERE run_id=%s AND rank <= 20) ORDER BY rank", (r_now, r_y))
            gone = store._dicts(c, "SELECT action, owner FROM app.run_chase WHERE run_id=%s AND rank <= 20 AND key NOT IN "
                                   "(SELECT key FROM app.run_chase WHERE run_id=%s) ORDER BY rank", (r_y, r_now))
        return {"as_of": a, "yesterday": y,
                "score_month": {"now": h1["score_month"], "yesterday": h0["score_month"]},
                "score_date": {"now": h1["score_date"], "yesterday": h0["score_date"]},
                "exp_value_month": {"now": h1["exp_value_month"], "yesterday": h0["exp_value_month"]},
                "built_units_so_far": {"now": h1["built_units_so_far_in_month"], "yesterday": h0["built_units_so_far_in_month"]},
                "biggest_moves": movers, "new_in_top_20": new, "cleared_from_top_20": gone}

    # ------------------------------------------------------------------ what-if
    @app.post("/api/what-if")
    def what_if(body: WhatIf):
        a, m = svc.validate(body.as_of, body.month)
        svc.run_id(a, m)                                    # 202 until the base run exists
        run, base, base_lines = svc.live_run(a, m)
        overrides = {}
        if body.actions:
            r = svc.run_id(a, m)
            with conn() as c:
                rows = store._dicts(c, "SELECT key, kind, sids, gain_pts FROM app.run_chase WHERE run_id=%s AND key = ANY(%s)",
                                    (r, body.actions))
            if len(rows) != len(set(body.actions)):
                raise ValueError("Some of those actions are not on this month's chase list.")
            for row in rows:
                overrides.update(_overrides(run, row["kind"], json.loads(row["sids"] or "[]")))
            individual = [row["gain_pts"] for row in rows]
        for ch in body.changes:
            day = (pd.Timestamp(ch.usable_on) - pd.Timestamp(a)).days
            if day < 0:
                raise ValueError("A what-if date cannot be before the as-of date.")
            hits = [s for s in run.sources
                    if (ch.sid and s.sid in (ch.sid, ch.sid + ":balance")) or (ch.po_id and s.po_id == ch.po_id)
                    or (ch.so_id and ch.rm_code and s.so_id == ch.so_id and s.rm_code == ch.rm_code)]
            if not hits:
                raise ValueError("Nothing still due matches that change (check the PO, order or part).")
            for s in hits:
                overrides[s.sid] = day
        if not overrides:
            raise ValueError("Pick at least one action or change.")
        res = run.simulate(overrides, attribute=False)
        h = res["headline"]
        before = base_lines.groupby("so_id").agg(planned=("planned_value", "sum"), exp=("exp_value_month", "sum"))
        after = res["lines"].groupby("so_id").exp_value_month.sum()
        touched = []
        for so, row in before.iterrows():
            d = after.get(so, row.exp) - row.exp
            if abs(d) > 1e3:
                touched.append({"so_id": so, "before": row.exp / row.planned, "after": after[so] / row.planned,
                                "change_value": d})
        touched.sort(key=lambda x: -x["change_value"])
        individual_sum = sum(g for g in individual if g is not None) if body.actions else None
        return {"orders": touched, "individual_gains_sum_pts": individual_sum,
                "base": {"score_month": base["score_month"], "score_date": base["score_date"],
                         "exp_value_month": base["exp_value_month"]},
                "what_if": {"score_month": h["score_month"], "score_date": h["score_date"],
                            "exp_value_month": h["exp_value_month"]},
                "change_pts_month": (h["score_month"] - base["score_month"]) * 100,
                "change_pts_date": (h["score_date"] - base["score_date"]) * 100,
                "sources_changed": sorted(overrides)}

    # ------------------------------------------------------------------ best set of actions
    best_jobs: dict = {}
    best_pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="best")

    def _best_set(a: str, m: str, n: int) -> dict:
        """Greedy: add, one at a time, the action that raises the month score most *together with* those
        already picked (a real re-run each time, same simulated futures), up to n actions. Candidates are
        the actions whose points were worked out exactly (the top 40)."""
        run, base, _ = svc.live_run(a, m)
        r = svc.run_id(a, m)
        with conn() as c:
            cand = store._dicts(c, "SELECT key, kind, sids, gain_pts, action, owner, so_id FROM app.run_chase "
                                   "WHERE run_id=%s AND gain_pts IS NOT NULL AND gain_pts > 0 ORDER BY rank", (r,))
        ov = {x["key"]: _overrides(run, x["kind"], json.loads(x["sids"] or "[]")) for x in cand}
        picked, current, score = [], {}, base["score_month"]
        for _ in range(n):
            best = None
            for x in cand:
                if x["key"] in {p["key"] for p in picked}:
                    continue
                sc = run.simulate({**current, **ov[x["key"]]}, attribute=False)["headline"]["score_month"]
                if best is None or sc > best[1]:
                    best = (x, sc)
            if best is None or (best[1] - score) * 100 < 0.05:      # nothing left that adds a real gain
                break
            x, sc = best
            current.update(ov[x["key"]])
            picked.append({"key": x["key"], "action": x["action"], "owner": x["owner"], "so_id": x["so_id"],
                           "adds_pts": (sc - score) * 100, "alone_pts": x["gain_pts"], "total_pts": (sc - base["score_month"]) * 100})
            score = sc
        return {"as_of": a, "month": m, "base": base["score_month"], "after": score, "actions": picked,
                "gain_pts": (score - base["score_month"]) * 100,
                "alone_sum_pts": sum(p["alone_pts"] for p in picked), "candidates": len(cand)}

    @app.get("/api/best-set")
    def best_set(as_of: str = DEFAULT_AS_OF, month: str = DEFAULT_MONTH, n: int = 5):
        a, m = svc.validate(as_of, month)
        n = max(1, min(int(n), 10))
        svc.run_id(a, m)                                    # 202 until the base run exists
        key = (a, m, n, config.ENGINE_VERSION, svc.data_hash)
        job = best_jobs.get(key)
        if job is None:
            job = best_jobs[key] = best_pool.submit(_best_set, a, m, n)
        if not job.done():
            raise NotReady(f"Picking the best {n} actions together: re-running the month for each choice (about 30 seconds)...",
                           svc.progress())
        if job.exception() is not None:
            best_jobs.pop(key, None)
            raise job.exception()
        return job.result()

    # ------------------------------------------------------------------ data issues, back-test
    @app.get("/api/flags")
    def flags(as_of: str | None = None):
        if svc.tables is None:
            raise NotReady("Working it out...", svc.progress())
        with conn() as c:
            q = "SELECT code, source_table, ref, message, handling, as_of FROM app.data_flag WHERE data_hash=%s AND (as_of IS NULL"
            params = [svc.data_hash]
            if as_of:
                q += " OR as_of = %s"; params.append(as_of)
            rows = store._dicts(c, q + ") ORDER BY as_of NULLS FIRST, flag_id", tuple(params))
        return {"flags": rows, "summary": data_quality.summary(rows)}

    @app.get("/api/backtest")
    def backtest():
        with conn() as c:
            rows = store._dicts(c, "SELECT as_of, month, measure, predicted, actual FROM app.backtest_result "
                                   "WHERE engine_version=%s AND data_hash=%s", (config.ENGINE_VERSION, svc.data_hash))
            runs = store._dicts(c, "SELECT run_name, as_of, month, mode, measure, lines, predicted, actual, calibration_error, "
                                   "p10, p90 FROM app.backtest_run WHERE engine_version=%s AND data_hash=%s "
                                   "ORDER BY run_name, as_of, mode, measure", (config.ENGINE_VERSION, svc.data_hash))
        if not rows or not runs:
            raise NotReady("Working it out...", svc.progress())
        return {"results": rows, "runs": runs, "in_use": "learned_delay"}

    return app


app = create_app()
