"""Core simulation.

For a month M scored as of day T:
  1. Queue = unbuilt plan lines that compete for parts, in build-date order:
       backlog (earlier months' final plan lines not yet built) first, then month M's lines.
     Backlog takes parts but never counts in M's score (denominator = M's plan only).
  2. Supply per (order, part) = usable stock now + sources that may become usable later:
       PO line with supplier, PO awaiting approval, delivery waiting for quality check,
       and "no PO" for any need not covered at all.
  3. Each source gets N sampled "usable day"s from the real history of that supplier/buyer.
     Sources are independent (tested: only 4% of multi-line POs deliver all lines the same day).
  4. In each simulated future, lines take parts in queue order; a line can build
     min over its parts of (available by deadline - taken by earlier lines) / qty per unit.
     Two passes: deadline = month end ("built in month") and deadline = planned date.
  5. Expected built = already built + execution factor x mean(buildable).
  6. Lost value in each future is blamed on the part(s) that limited the line, and within
     a part on the sources that had not arrived. Averaged blame = chase list ranking.
     If everything for that part had arrived and it is still short, the loss goes to
     "OTHER" (stock taken by earlier lines, or expected quality rejects): not an action.
"""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
import pandas as pd

from . import config
from .allocate import allocate_builds
from .asof import known_at
from .execution import ExecFactor, execution_factor
from .models import Models, RaiseModel
from .stock import stock_at

INF = config.INF_DAY


@dataclass
class Source:
    sid: str
    kind: str                 # with_supplier | awaiting_approval | in_qc | no_po
    so_id: str
    rm_code: str
    qty: float                # expected usable quantity (after pass rate)
    usable: np.ndarray        # (N,) day offset from as_of when usable (INF = not in data horizon)
    vendor_id: str | None = None
    buyer_id: str | None = None
    po_id: str | None = None
    owner_id: str | None = None
    confidence: str = "high"
    level: str | None = None
    detail: dict = field(default_factory=dict)
    gross: float = 0.0        # quantity before expected quality rejects
    alt: np.ndarray | None = None   # usable day "if approved / raised today" (what-if); None = n/a


def _offset(day, as_of) -> int:
    return int((pd.Timestamp(day).normalize() - as_of).days)


class Run:
    """Everything needed to score month M as of T. Build once, simulate many times (what-ifs)."""

    def __init__(self, tables, as_of, month: str, n: int = config.N_SIMS, seed: int = config.SEED,
                 uncovered_mode: str = config.UNCOVERED_MODE, stale_mode: str = config.STALE_MODE):
        self.as_of = pd.Timestamp(as_of).normalize()
        self.month = month
        self.n = n
        self.uncovered_mode = uncovered_mode
        self.k = k = known_at(tables, self.as_of)
        rng = np.random.default_rng(seed)

        self.stock = stock_at(k, self.as_of)
        self.shared = self.stock.shared_parts
        self.models = Models(k, self.as_of, stale_mode)
        self.raise_model = RaiseModel(k, self.as_of, self.stock.shared_parts) if uncovered_mode == "learned_delay" else None
        self.exec: ExecFactor = execution_factor(k, self.as_of, self.shared)

        alloc = allocate_builds(k.plan, k.actuals)
        mstart = pd.Timestamp(month + "-01")
        self.month_end = mstart + pd.offsets.MonthEnd(0)
        versions = alloc[alloc.month == month]
        self.plan_status = "final" if (versions.plan_status == "final").any() else "draft"
        scored = versions[versions.plan_status == self.plan_status]
        self.scored_all = scored.copy()                       # incl. excluded, for display
        scored = scored[~scored.excluded]
        backlog = alloc[(alloc.plan_status == "final") & ~alloc.excluded & (alloc.build_date < mstart)
                        & (alloc.remaining > 0)]
        queue = pd.concat([backlog.assign(is_scored=False), scored.assign(is_scored=True)])
        queue = queue[queue.remaining > 0].sort_values(["build_date", "plan_line_id"])
        self.scored = scored
        self.queue = queue

        bom = k.bom
        self.pending_fg = set(bom.loc[bom.bom_status != "approved", "fg_code"])
        tracked = bom[~bom.rm_code.isin(self.shared)]
        self.parts_of = {fg: list(zip(g.rm_code, g.qty_per_fg)) for fg, g in tracked.groupby("fg_code")}

        # total remaining need per (order, part) across the queue
        need: dict = {}
        for row in queue.itertuples(index=False):
            if row.fg_code in self.pending_fg:
                continue
            for rm, q in self.parts_of.get(row.fg_code, []):
                need[(row.so_id, rm)] = need.get((row.so_id, rm), 0.0) + row.remaining * q
        self.need = need
        self.sources = self._build_sources(rng)
        self._index_sources()
        self.flags = self._run_flags()
        # first build date each (order, part) needs more than the stock on hand (the "needed by" date)
        self.need_date = self._first_uncovered_dates({})

    def _run_flags(self) -> list:
        from .loader import Flag
        out = []
        for so, rm, v in self.stock.clipped:
            out.append(Flag("stock_clipped_at_zero", "inventory_snapshots.csv", f"{so} {rm}",
                            f"Stock for {so} {rm} worked out at {v:,.0f} on {self.as_of.date()} (more used than received).",
                            "Set to 0."))
        if self.stock.estimated_parts:
            out.append(Flag("stock_estimated", "inventory_snapshots.csv", ", ".join(sorted(self.stock.estimated_parts)),
                            "No stock records for these parts at this date.",
                            "Stock = passed quality minus used in builds."))
        pend = [s for s in self.sources if s.kind == "in_qc"]
        if pend:
            out.append(Flag("awaiting_quality_check", "quality_checks.csv", ", ".join(s.detail["receipt_id"] for s in pend[:3]),
                            f"{len(pend)} needed deliveries are booked but not yet quality-checked.",
                            "Not usable yet; expected usable after the usual 0-3 day check."))
        return out

    # ------------------------------------------------------------------ supply
    def _build_sources(self, rng) -> list[Source]:
        k, m, a, n = self.k, self.models, self.as_of, self.n
        keys = set(self.need)
        srcs: list[Source] = []
        received = k.receipts.groupby("po_line_id").qty.sum()
        last_grn = k.receipts.groupby("po_line_id").grn_date.max()
        checked = set(k.qc.receipt_id)
        lines = k.pol.merge(k.po[["po_id", "so_id", "vendor_id", "buyer_id", "created_at", "approved_at"]], on="po_id")
        lines = lines[[(s, r) in keys for s, r in zip(lines.so_id, lines.rm_code)]]
        f, p_part = m.first_share, m.p_first_partial

        def first_and_balance(ln, start_day, open_qty, pr, kind, owner, conf, level, detail, alt_start=None):
            """Line with nothing delivered yet. start_day = offset of the first-delivery booking per future.
            Share f arrives at the first delivery; the rest arrives with it (most lines) or after a balance wait."""
            qa, qb = m.draw_qc(0, n, rng), m.draw_qc(0, n, rng)
            bal = m.draw_balance(ln.vendor_id, 0, n, rng)
            never = start_day >= INF // 2
            ua = np.where(never, INF, start_day + qa + 1)
            partial = rng.random(n) < p_part
            ub = np.where(never | (partial & (bal.days >= INF)), INF,
                          np.where(partial, start_day + bal.days + qb + 1, ua))
            alt_a = alt_b = None
            if alt_start is not None:           # same draws, earlier start: "approved today"
                nv = alt_start >= INF // 2
                alt_a = np.where(nv, INF, alt_start + qa + 1)
                alt_b = np.where(nv | (partial & (bal.days >= INF)), INF,
                                 np.where(partial, alt_start + bal.days + qb + 1, alt_a))
            d2 = dict(detail, part="first delivery")
            srcs.append(Source(ln.po_line_id, kind, ln.so_id, ln.rm_code, open_qty * f * pr, ua, ln.vendor_id,
                               ln.buyer_id, ln.po_id, owner, conf, level, d2, gross=open_qty * f, alt=alt_a))
            srcs.append(Source(ln.po_line_id + ":balance", kind, ln.so_id, ln.rm_code, open_qty * (1 - f) * pr, ub,
                               ln.vendor_id, ln.buyer_id, ln.po_id, owner, conf, level,
                               dict(detail, part="rest of order"), gross=open_qty * (1 - f), alt=alt_b))

        for ln in lines.itertuples(index=False):
            got = received.get(ln.po_line_id, 0)
            open_qty = ln.qty - got
            if open_qty <= 0:
                continue
            pr = m.pass_rate(ln.vendor_id)
            promised_off = _offset(ln.promised_date, a)
            if pd.notna(ln.approved_at):
                age = -_offset(ln.approved_at, a)
                detail = {"age_days": age, "open_qty": int(open_qty), "ordered": int(ln.qty),
                          "days_past_promise": max(0, -promised_off),
                          "promised_date": ln.promised_date.date().isoformat()}
                if got == 0:
                    d = m.draw_lead(ln.vendor_id, age, n, rng)
                    start = np.where(d.days >= INF, INF, _offset(ln.approved_at, a) + d.days)
                    first_and_balance(ln, start, open_qty, pr, "with_supplier", ln.buyer_id, d.confidence, d.level, detail)
                else:
                    # part-delivered: the rest is timed from the last delivery (balance history)
                    last_off = _offset(last_grn[ln.po_line_id], a)
                    bal = m.draw_balance(ln.vendor_id, -last_off, n, rng)
                    q = m.draw_qc(0, n, rng)
                    usable = np.where(bal.days >= INF, INF, last_off + bal.days + q + 1)
                    detail.update(part="rest of order", days_since_last_delivery=-last_off)
                    srcs.append(Source(ln.po_line_id, "with_supplier", ln.so_id, ln.rm_code, open_qty * pr, usable,
                                       ln.vendor_id, ln.buyer_id, ln.po_id, ln.buyer_id, bal.confidence, bal.level,
                                       detail, gross=open_qty))
            else:
                age_c = -_offset(ln.created_at, a)
                ap = m.draw_approval(ln.buyer_id, age_c, n, rng)
                ld = m.draw_lead(ln.vendor_id, 0, n, rng)
                start = np.where((ap.days >= INF) | (ld.days >= INF), INF, _offset(ln.created_at, a) + ap.days + ld.days)
                if "none" in (ap.confidence, ld.confidence):
                    conf = "none"           # waiting longer than any approval on record
                else:
                    conf = "high" if (ap.confidence == "high" and ld.confidence == "high") else "low"
                detail = {"waiting_days": age_c, "open_qty": int(open_qty), "ordered": int(ln.qty),
                          "promised_date": ln.promised_date.date().isoformat()}
                alt_start = np.where(ld.days >= INF, INF, ld.days)   # approved today, same supplier draw
                first_and_balance(ln, start, open_qty, pr, "awaiting_approval", config.OWNER_APPROVAL, conf, ld.level,
                                  detail, alt_start=alt_start)

        pend = k.receipts[~k.receipts.receipt_id.isin(checked)].merge(
            lines[["po_line_id", "po_id", "so_id", "rm_code", "vendor_id", "buyer_id"]], on="po_line_id")
        for rc in pend.itertuples(index=False):
            age = -_offset(rc.grn_date, a)
            lag = m.draw_qc(age, n, rng)
            usable = _offset(rc.grn_date, a) + lag + 1
            srcs.append(Source("QC:" + rc.receipt_id, "in_qc", rc.so_id, rc.rm_code, rc.qty * m.pass_rate(rc.vendor_id),
                               usable, rc.vendor_id, rc.buyer_id, rc.po_id, config.OWNER_QC, "high", "all",
                               {"receipt_id": rc.receipt_id, "waiting_days": age, "received_qty": int(rc.qty)},
                               gross=rc.qty))

        # "No PO" = need not covered by stock or by ORDERED quantity. Expected quality rejects on
        # ordered quantity are not a missing PO (fix #26); they simply reduce what can be built.
        covered: dict = {}
        for s in srcs:
            covered[(s.so_id, s.rm_code)] = covered.get((s.so_id, s.rm_code), 0.0) + s.gross
        first_uncovered = self._first_uncovered_dates(covered)
        for (so, rm), need in self.need.items():
            gap = need - self.stock.qty.get((so, rm), 0.0) - covered.get((so, rm), 0.0)
            if gap <= 0.5:
                continue
            vendor = m.part_vendor.get(rm)
            buyer = m.vendor_buyer.get(vendor)
            ld = m.draw_lead(vendor, 0, n, rng)          # supplier time if a PO is placed
            lag = m.draw_qc(0, n, rng)
            conf, level = "high", None
            need_off = _offset(first_uncovered[(so, rm)], a)
            if self.uncovered_mode == "raise_today":
                ap = m.draw_approval(None, 0, n, rng)
                usable = np.where((ap.days >= INF) | (ld.days >= INF), INF, ap.days + ld.days + lag + 1)
            elif self.uncovered_mode == "learned_delay":
                rd = self.raise_model.draw(need_off, n, rng)
                ap = m.draw_approval(buyer, 0, n, rng)
                usable = np.where((rd.days >= INF) | (ap.days >= INF) | (ld.days >= INF), INF,
                                  rd.days + ap.days + ld.days + lag + 1)
                conf, level = rd.confidence, rd.level
            else:
                usable = np.full(n, INF)
            alt = np.where(ld.days >= INF, INF, ld.days + lag + 1)   # raised and approved today
            srcs.append(Source(f"NOPO:{so}:{rm}", "no_po", so, rm, gap, usable, vendor, buyer, None,
                               config.OWNER_APPROVAL, conf, level,
                               {"missing_qty": int(round(gap)), "needed_from": first_uncovered[(so, rm)].date().isoformat()},
                               gross=gap, alt=alt))
        return srcs

    # ------------------------------------------------------------------ deadlines and ready dates
    def needed_by(self, so_id: str, rm_code: str):
        """First build date that needs supply beyond today's stock for this order's part (never before today)."""
        d = self.need_date.get((so_id, rm_code))
        if d is None:
            return None
        return max(pd.Timestamp(d), self.as_of)

    def decide_by(self, src: "Source", likely: float = 0.8):
        """Last day to approve / raise this PO and still have the part usable by its build date with `likely`
        probability, using the SAME supplier history as the score: if done today the part is usable on day
        alt[n]; doing it k days later shifts that by k. Returns (decide_by date or None, needed_by date)."""
        need = self.needed_by(src.so_id, src.rm_code)
        if need is None or src.alt is None:
            return None, need
        q = np.quantile(src.alt, likely)                 # days from "done today" to usable, 80% of futures
        if q >= INF // 2:
            return pd.NaT, need                          # not even likely if done today
        need_off = (need - self.as_of).days
        return self.as_of + pd.Timedelta(days=int(need_off - q)), need

    def bom_decide_by(self, fg_code: str, likely: float = 0.8):
        """For a product whose BOM is not approved: last day to approve the BOM so its parts can still be
        bought (typical supplier first delivery, 80% likely, plus quality check) before its first build."""
        lines = self.scored[(self.scored.fg_code == fg_code) & (self.scored.remaining > 0)]
        if lines.empty:
            return None, None
        need = max(lines.build_date.min(), self.as_of)
        km = self.models.lead_all
        lead80 = int(np.argmax(km.S <= 1 - likely)) if (km.S <= 1 - likely).any() else INF
        qc80 = int(np.argmax(self.models.qc_km.S <= 1 - likely)) if (self.models.qc_km.S <= 1 - likely).any() else 3
        if lead80 >= INF:
            return pd.NaT, need
        return need - pd.Timedelta(days=lead80 + qc80 + 1), need

    def order_ready(self, act_today: bool = False) -> pd.DataFrame:
        """Per order of the month: the day ALL its remaining lines could be built (every part in stores),
        in each simulated future. Likely = 50% of futures, safe = 80%. Uses ordered quantities (expected
        rejects ignored here) and no production capacity limit (assumption A2).
        act_today=True: every unapproved PO approved and every missing PO raised today (normal supplier time)."""
        rows = []
        orders = self.scored[self.scored.remaining > 0].so_id.unique()
        for so in orders:
            q_lines = self.queue[self.queue.so_id == so]
            if q_lines.fg_code.isin(self.pending_fg).any():
                day = np.full(self.n, INF)
            else:
                day = np.zeros(self.n)
                for (s2, rm), need in self.need.items():
                    if s2 != so:
                        continue
                    stock = self.stock.qty.get((so, rm), 0.0)
                    if stock >= need - 0.5:
                        continue
                    idx = self.src_by_key.get((so, rm), [])
                    if not idx:
                        day[:] = INF
                        continue
                    U = np.vstack([(self.sources[i].alt if act_today and self.sources[i].alt is not None
                                    else self.sources[i].usable) for i in idx]).astype(float)
                    qv = np.array([self.sources[i].gross for i in idx])
                    order = np.argsort(U, axis=0)
                    Us = np.take_along_axis(U, order, axis=0)
                    cum = stock + np.cumsum(qv[order], axis=0)
                    ok = cum >= need - 0.5
                    first = np.where(ok.any(axis=0), ok.argmax(axis=0), -1)
                    d = np.where(first >= 0, Us[np.clip(first, 0, None), np.arange(self.n)], INF)
                    day = np.maximum(day, d)
            lines = self.scored[self.scored.so_id == so]
            p50, p80 = np.quantile(day, 0.5, method="higher"), np.quantile(day, 0.8, method="higher")
            as_date = lambda x: None if x >= INF // 2 else (self.as_of + pd.Timedelta(days=int(x))).date()
            rows.append({"so_id": so, "last_plan_date": lines.build_date.max().date(),
                         "ready_p50": as_date(p50), "ready_p80": as_date(p80)})
        return pd.DataFrame(rows, columns=["so_id", "last_plan_date", "ready_p50", "ready_p80"])

    def _first_uncovered_dates(self, covered: dict) -> dict:
        """Build date of the first queue line whose cumulative need exceeds stock + ordered quantity."""
        out, cum = {}, {}
        for row in self.queue.itertuples(index=False):
            if row.fg_code in self.pending_fg:
                continue
            for rm, q in self.parts_of.get(row.fg_code, []):
                key = (row.so_id, rm)
                cum[key] = cum.get(key, 0.0) + row.remaining * q
                if key not in out and cum[key] > self.stock.qty.get(key, 0.0) + covered.get(key, 0.0) + 0.5:
                    out[key] = row.build_date
        return out

    def _index_sources(self):
        by_key: dict = {}
        for i, s in enumerate(self.sources):
            by_key.setdefault((s.so_id, s.rm_code), []).append(i)
        self.src_by_key = by_key

    # ------------------------------------------------------------------ simulation
    def simulate(self, overrides: dict | None = None, attribute: bool = True) -> dict:
        """overrides: {source_id: day_offset} forces that source to be usable on that day (what-if)."""
        n = self.n
        U_all = [s.usable for s in self.sources]
        if overrides:
            U_all = list(U_all)
            for i, s in enumerate(self.sources):
                if s.sid in overrides:
                    v = overrides[s.sid]
                    U_all[i] = v if isinstance(v, np.ndarray) else np.full(n, int(v))
        mats = {}
        for key, idx in self.src_by_key.items():
            mats[key] = (np.vstack([U_all[i] for i in idx]), np.array([self.sources[i].qty for i in idx]), idx)

        me_off = _offset(self.month_end, self.as_of)
        out = {}
        for pass_name in ("month", "date"):
            used: dict = {}
            cache: dict = {}
            res_b, blame, part_block = {}, {}, {}

            def avail(key, D):
                ck = (key, D)
                if ck not in cache:
                    base = self.stock.qty.get(key, 0.0)
                    if key in mats:
                        U, q, _ = mats[key]
                        cache[ck] = base + q @ (U <= D)
                    else:
                        cache[ck] = np.full(n, base)
                return cache[ck]

            for row in self.queue.itertuples(index=False):
                r = float(row.remaining)
                if pass_name == "month":
                    D = me_off
                else:
                    D = _offset(row.build_date, self.as_of) if (row.is_scored and row.build_date >= self.as_of) else 0
                parts = self.parts_of.get(row.fg_code, [])
                if D < 0:
                    # deadline already passed (a finished month): nothing more can be built for it,
                    # and it takes no parts. Without this, today's stock counted as "in time".
                    if row.is_scored:
                        res_b[row.plan_line_id] = np.zeros(n)
                    continue
                if row.fg_code in self.pending_fg:
                    b = np.zeros(n)
                    fr = None
                elif not parts:
                    b = np.full(n, r)
                    fr = None
                else:
                    fr = np.vstack([(avail((row.so_id, rm), D) - used.get((row.so_id, rm), 0.0)) / q
                                    for rm, q in parts])
                    b = np.clip(fr.min(axis=0), 0, r)
                    for rm, q in parts:
                        used[(row.so_id, rm)] = used.get((row.so_id, rm), 0.0) + b * q
                if row.is_scored:
                    res_b[row.plan_line_id] = b
                    if attribute and pass_name == "month":
                        self._attribute(row, r, b, fr, parts, D, mats, blame, part_block)
            out[pass_name] = {"b": res_b, "blame": blame, "part_block": part_block}
        return self._summarise(out)

    def _attribute(self, row, r, b, fr, parts, D, mats, blame, part_block):
        short = r - b
        if not (short > 1e-9).any():
            return
        loss = short * row.unit_price * self.exec.in_month
        if row.fg_code in self.pending_fg:
            sid = f"BOM:{row.fg_code}"
            blame[sid] = blame.get(sid, 0.0) + loss.mean()
            part_block[row.plan_line_id] = {"BOM": 1.0}
            return
        if fr is None:
            return
        mn = fr.min(axis=0)
        binding = (fr <= mn + 1e-9) & (short > 1e-9)
        nb = np.maximum(binding.sum(axis=0), 1)
        pb = {}
        for p, (rm, _) in enumerate(parts):
            share = binding[p] / nb
            if not share.any():
                continue
            pb[rm] = float(binding[p].mean())
            part_loss = loss * share
            key = (row.so_id, rm)
            if key in mats:
                U, q, idx = mats[key]
                notarr = (U > D) * q[:, None]
                tot = notarr.sum(axis=0)
                w = np.divide(notarr, tot, out=np.zeros_like(notarr, dtype=float), where=tot > 0)
                for j, i in enumerate(idx):
                    v = float((part_loss * w[j]).mean())
                    if v > 0:
                        sid = self.sources[i].sid
                        blame[sid] = blame.get(sid, 0.0) + v
                rest = float((part_loss * (tot == 0)).mean())
            else:
                rest = float(part_loss.mean())
            if rest > 0:
                sid = f"OTHER:{row.so_id}:{rm}"
                blame[sid] = blame.get(sid, 0.0) + rest
        part_block[row.plan_line_id] = pb

    # ------------------------------------------------------------------ results
    def _summarise(self, out) -> dict:
        ex = self.exec
        L = self.scored.copy()
        L["planned_value"] = L.planned_qty * L.unit_price
        bm, bd = out["month"]["b"], out["date"]["b"]
        # A line cannot be on time unless it is built in the month: cap per simulated future.
        bd = {i: np.minimum(v, bm[i]) if i in bm else v for i, v in bd.items()}
        mean_m = L.plan_line_id.map(lambda i: float(bm[i].mean()) if i in bm else 0.0)
        mean_d = L.plan_line_id.map(lambda i: float(bd[i].mean()) if i in bd else 0.0)
        future = L.build_date >= self.as_of
        L["exp_units_month"] = L.built_in_month + ex.in_month * mean_m
        L["exp_units_date"] = L.built_by_plan_date + np.where(future, ex.by_plan_date * mean_d, 0.0)
        L["exp_value_month"] = L.exp_units_month * L.unit_price
        L["exp_value_date"] = L.exp_units_date * L.unit_price
        rem = L.set_index("plan_line_id").remaining
        L["p_parts_ready_month"] = L.plan_line_id.map(
            lambda i: float((bm[i] >= rem[i] - 1e-6).mean()) if i in bm else 1.0)
        # value lost because parts are missing vs. lost to execution (history says ready lines still slip a bit)
        L["value_lost_parts"] = L.plan_line_id.map(
            lambda i: float(((rem[i] - bm[i]) * ex.in_month).mean()) if i in bm else 0.0) * L.unit_price
        L["value_lost_execution"] = L.remaining * (1 - ex.in_month) * L.unit_price
        if self.month_end < self.as_of:          # finished month: whatever is left was simply not built
            L["value_lost_parts"] = 0.0
            L["value_lost_execution"] = 0.0
        # not built WITHIN the month (units built later, in another month, still count as missed here)
        L["value_not_built"] = ((L.planned_qty - L.built_in_month) * L.unit_price) if self.month_end < self.as_of else 0.0
        pb = out["month"]["part_block"]
        L["main_blocker"] = L.plan_line_id.map(lambda i: max(pb[i], key=pb[i].get) if pb.get(i) else None)

        # distribution of the month score across simulated futures
        tot_planned = L.planned_value.sum()
        per_n = np.zeros(self.n)
        for row in L.itertuples(index=False):
            add = bm[row.plan_line_id] * ex.in_month if row.plan_line_id in bm else 0.0
            per_n += (row.built_in_month + add) * row.unit_price
        dist = per_n / tot_planned if tot_planned else per_n

        head = {
            "as_of": self.as_of.date().isoformat(), "month": self.month, "plan_status": self.plan_status,
            "planned_units": int(L.planned_qty.sum()), "planned_value": float(tot_planned),
            "exp_units_month": float(L.exp_units_month.sum()), "exp_units_date": float(L.exp_units_date.sum()),
            "exp_value_month": float(L.exp_value_month.sum()), "exp_value_date": float(L.exp_value_date.sum()),
            "built_units_so_far_in_month": int(L.built_in_month.sum()),
            "built_value_so_far_in_month": float((L.built_in_month * L.unit_price).sum()),
        }
        head["score_month"] = head["exp_value_month"] / tot_planned if tot_planned else 0.0
        head["score_date"] = head["exp_value_date"] / tot_planned if tot_planned else 0.0
        head["score_month_units"] = head["exp_units_month"] / head["planned_units"] if head["planned_units"] else 0.0
        head["score_date_units"] = head["exp_units_date"] / head["planned_units"] if head["planned_units"] else 0.0
        head["score_month_p10"] = float(np.percentile(dist, 10))
        head["score_month_p90"] = float(np.percentile(dist, 90))
        head["value_at_risk_month"] = tot_planned - head["exp_value_month"]
        head["final"] = bool(self.month_end < self.as_of)     # month already over: this is the actual result
        head["value_at_risk_parts"] = float(L.value_lost_parts.sum())
        head["value_at_risk_execution"] = float(L.value_lost_execution.sum())
        head["value_not_built"] = float(L.value_not_built.sum())
        head = {k: (float(v) if isinstance(v, np.floating) else v) for k, v in head.items()}
        return {"headline": head, "lines": L, "blame": out["month"]["blame"], "exec": ex,
                "part_block": out["month"]["part_block"]}
