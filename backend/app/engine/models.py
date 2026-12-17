"""Behaviour models learned ONLY from data known at as_of (input is always known_at(...)).

  first delivery     : days from PO approval until the line's FIRST delivery is booked
                       (per supplier -> per lane Domestic/Import -> all suppliers)
  balance delivery   : days from a delivery that left the line short until the next delivery
                       (per lane -> all suppliers; there is no per-supplier level)
  partial first      : share of lines whose first delivery is partial, and the median share it brings
  approval wait      : days from PO creation until approval (per buyer -> all buyers)
  quality-check wait : days from booking (GRN) until the check (one model, all receipts)
  pass rate          : share of received qty that passes the check (per supplier -> all)

Fallback rule: a supplier's own history is used only if, at the PO's current age, at least
MIN_AT_RISK lines were still open and MIN_EVENTS of them later completed. Otherwise the
Domestic/Import lane is used and confidence is marked "low"; then all suppliers ("low");
if even that has no history at this age, the PO is older than any completed delivery
on record and is treated as not arriving ("none").
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

from .config import INF_DAY
from .survival import KM, km_fit, pick_model, sample_conditional

CONFIDENCE = {"supplier": "high", "lane": "low", "all": "low", None: "none",
              "buyer": "high", "all buyers": "low", "stale": "stale"}

STALE_STEP_DAYS = 7      # how often the history is re-checked when learning the "past every lead time" rule
STALE_WARMUP_DAYS = 28   # first check this long after the earliest record, so there is some history to compare with


def learn_stale(starts: pd.Series, ends: pd.Series, as_of: pd.Timestamp, min_age_ok) -> tuple:
    """What happened to waits that had already run longer than anything on record?

    Walks through past dates d (weekly, all before as_of). On each d, using only waits that had started
    before d, it asks the SAME question the engine asks today: is this open wait past the point where the
    history still has enough cases (`min_age_ok(km, age)` false)? The first time a wait is in that state,
    it is recorded, with the days from d until it actually ended (or still open at as_of = censored).
    Returns (KM of those days, number of waits learned from)."""
    s = pd.to_datetime(starts).dt.normalize().to_numpy()
    e = pd.to_datetime(ends).dt.normalize().to_numpy()
    a_ = np.datetime64(as_of.normalize())
    e = np.where(~pd.isna(e) & (e >= a_), np.datetime64("NaT"), e)     # never use anything from the as-of date on
    if len(s) == 0:
        return None, 0
    a = np.datetime64(as_of.normalize())
    start = pd.Timestamp(s.min()) + pd.Timedelta(days=STALE_WARMUP_DAYS)
    seen, dur, ev = set(), [], []
    for d in pd.date_range(start, as_of - pd.Timedelta(days=STALE_STEP_DAYS), freq=f"{STALE_STEP_DAYS}D"):
        d64 = np.datetime64(d)
        known = s < d64
        done = known & ~pd.isna(e) & (e < d64)
        days = np.where(done, (e - s).astype("timedelta64[D]").astype("float"), (d64 - s).astype("timedelta64[D]").astype("float"))
        km = km_fit(days[known], done[known])
        for i in np.where(known & ~done)[0]:
            if i in seen:
                continue
            if not min_age_ok(km, int((d64 - s[i]).astype("timedelta64[D]").astype(int))):
                seen.add(i)
                ended = not pd.isna(e[i])
                dur.append(int(((e[i] if ended else a) - d64).astype("timedelta64[D]").astype(int)))
                ev.append(ended)
    if not dur:
        return None, 0
    return km_fit(np.array(dur), np.array(ev, dtype=bool)), len(dur)


def first_unusable_age(km: KM) -> int:
    """The age from which this history no longer has enough cases (the wait is 'past every lead time')."""
    for age in range(len(km.S)):
        if not km.usable_at(age):
            return age
    return len(km.S)


def _days(a, b) -> np.ndarray:
    return ((pd.to_datetime(b) - pd.to_datetime(a)).dt.days).to_numpy()


@dataclass
class Draw:
    days: np.ndarray        # sampled duration from the reference start (INF_DAY = never)
    level: str | None       # which history was used
    confidence: str


class Models:
    def __init__(self, k, as_of, stale_mode: str = "never"):
        self.as_of = pd.Timestamp(as_of).normalize()
        self.stale_mode = stale_mode
        a = self.as_of
        po, pol, rc, qc = k.po, k.pol, k.receipts, k.qc
        vend = k.vendors.set_index("vendor_id")
        self.vendor_lane = vend["lane"].to_dict()
        self.vendor_name = vend["name"].to_dict()

        # ---- first delivery (approval -> first booking of the line) ----
        lines = pol.merge(po[["po_id", "vendor_id", "buyer_id", "approved_at"]], on="po_id")
        lines = lines[lines.approved_at.notna()].copy()
        first = rc.groupby("po_line_id").grn_date.min()
        lines["first"] = lines.po_line_id.map(first)
        start = lines.approved_at.dt.normalize()
        lines["event"] = lines["first"].notna()
        lines["dur"] = np.where(lines.event, _days(start, lines["first"]), _days(start, pd.Series(a, index=lines.index)))
        lines["dur"] = lines.dur.clip(lower=0)
        lines["lane"] = lines.vendor_id.map(self.vendor_lane)
        self.lead_lines = lines
        self.lead_all = km_fit(lines.dur, lines.event)
        self.lead_lane = {ln: km_fit(g.dur, g.event) for ln, g in lines.groupby("lane")}
        self.lead_vendor = {v: km_fit(g.dur, g.event) for v, g in lines.groupby("vendor_id")}

        # ---- balance deliveries (a delivery that left the line short -> next delivery) ----
        x = rc.sort_values(["po_line_id", "grn_date", "receipt_id"]).merge(
            pol[["po_line_id", "qty"]].rename(columns={"qty": "ordered"}), on="po_line_id")
        x["cum"] = x.groupby("po_line_id").qty.cumsum()
        x["next"] = x.groupby("po_line_id").grn_date.shift(-1)
        short = x[x.cum < x.ordered].copy()
        short["event"] = short["next"].notna()
        short["dur"] = np.where(short.event, _days(short.grn_date, short["next"]),
                                _days(short.grn_date, pd.Series(a, index=short.index)))
        short["dur"] = short.dur.clip(lower=0)
        short = short.merge(lines[["po_line_id", "lane"]], on="po_line_id", how="left")
        self.bal_all = km_fit(short.dur, short.event)
        self.bal_lane = {ln: km_fit(g.dur, g.event) for ln, g in short.groupby("lane")}

        # ---- waits already past every recorded lead time (only used if stale_mode == "learned") ----
        ok = lambda km, age: km.usable_at(age)
        self.stale_first, self.stale_first_n = (None, 0)
        self.stale_bal, self.stale_bal_n = (None, 0)
        if stale_mode == "learned":
            self.stale_first, self.stale_first_n = learn_stale(start, lines["first"], a, ok)
            self.stale_bal, self.stale_bal_n = learn_stale(short.grn_date, short["next"], a, ok)
        self.first_stale_age = first_unusable_age(self.lead_all)
        self.bal_stale_age = first_unusable_age(self.bal_all)

        # ---- how often the first delivery is partial, and what share it brings ----
        fx = x.groupby("po_line_id").head(1)
        part = fx[fx.qty < fx.ordered]
        self.p_first_partial = float(len(part) / len(fx)) if len(fx) else 0.0
        self.first_share = float((part.qty / part.ordered).median()) if len(part) else 1.0

        # ---- approval wait (creation -> approval), per PO ----
        p = po.copy()
        p["event"] = p.approved_at.notna()
        end = p.approved_at.dt.normalize().where(p.event, a)
        p["dur"] = _days(p.created_at.dt.normalize(), end).clip(min=0)
        self.appr_all = km_fit(p.dur, p.event)
        self.appr_buyer = {b: km_fit(g.dur, g.event) for b, g in p.groupby("buyer_id")}

        # ---- quality-check wait (GRN -> check) ----
        r = rc.merge(qc[["receipt_id", "checked_at"]], on="receipt_id", how="left")
        r["event"] = r.checked_at.notna()
        end = r.checked_at.dt.normalize().where(r.event, a)
        r["dur"] = _days(r.grn_date, end).clip(min=0)
        self.qc_km = km_fit(r.dur, r.event)

        # ---- pass rates ----
        q = qc.merge(rc[["receipt_id", "po_line_id"]], on="receipt_id") \
              .merge(pol[["po_line_id", "po_id"]], on="po_line_id").merge(po[["po_id", "vendor_id"]], on="po_id")
        tot = q.qty_passed.sum() + q.qty_rejected.sum()
        self.pass_all = float(q.qty_passed.sum() / tot) if tot else 1.0
        g = q.groupby("vendor_id")[["qty_passed", "qty_rejected"]].sum()
        g = g[(g.qty_passed + g.qty_rejected) > 0]
        self.pass_vendor = (g.qty_passed / (g.qty_passed + g.qty_rejected)).to_dict()

        # ---- who supplies / buys each part (one supplier per part in this data) ----
        pv = pol.merge(po[["po_id", "vendor_id", "buyer_id"]], on="po_id")
        self.part_vendor = pv.groupby("rm_code").vendor_id.agg(lambda s: s.value_counts().index[0]).to_dict()
        self.vendor_buyer = pv.groupby("vendor_id").buyer_id.agg(lambda s: s.value_counts().index[0]).to_dict()

    # ------------------------------------------------------------------ sampling
    def _draw(self, chain, age, n, rng, stale=None) -> Draw:
        """stale = (KM of 'past every lead time' waits, age from which a wait counts as past it) or None."""
        level, km = pick_model(chain, age)
        if km is None:
            if stale is not None and stale[0] is not None:
                since = max(0, age - stale[1])                 # how long it has been past every lead time
                if stale[0].usable_at(since):
                    extra = sample_conditional(stale[0], since, n, rng)
                    return Draw(np.where(extra >= INF_DAY, INF_DAY, age + extra - since), "stale", "stale")
            return Draw(np.full(n, INF_DAY), None, "none")
        return Draw(sample_conditional(km, age, n, rng), level, CONFIDENCE[level])

    def lead_chain(self, vendor_id):
        lane = self.vendor_lane.get(vendor_id)
        return [("supplier", self.lead_vendor.get(vendor_id)), ("lane", self.lead_lane.get(lane)),
                ("all", self.lead_all)]

    def draw_lead(self, vendor_id, age, n, rng) -> Draw:
        return self._draw(self.lead_chain(vendor_id), age, n, rng, (self.stale_first, self.first_stale_age))

    def draw_balance(self, vendor_id, age, n, rng) -> Draw:
        lane = self.vendor_lane.get(vendor_id)
        return self._draw([("lane", self.bal_lane.get(lane)), ("all", self.bal_all)], age, n, rng,
                          (self.stale_bal, self.bal_stale_age))

    def draw_approval(self, buyer_id, age, n, rng) -> Draw:
        return self._draw([("buyer", self.appr_buyer.get(buyer_id)), ("all buyers", self.appr_all)], age, n, rng)

    def draw_qc(self, age, n, rng) -> np.ndarray:
        level, km = pick_model([("all", self.qc_km)], age)
        if km is None:              # waiting longer than any check on record: assume cleared next day
            return np.full(n, age)
        return sample_conditional(km, age, n, rng)

    def pass_rate(self, vendor_id) -> float:
        return self.pass_vendor.get(vendor_id, self.pass_all)


RAISE_SHIFT = 200   # raise delays can be negative (raised before need); shifted to fit the survival curve


class RaiseModel:
    """When does a still-missing PO get raised, relative to the date the plan needs the part?

    Learned ONLY from data known at as_of: POs raised before as_of, and plans for months up to the
    as-of month (assumption A5). Each (order, part)'s POs, in creation order, are matched against its
    plan lines, in build-date order, by running totals. One observation per PO line: days from the
    build date of the first line it covers to the day it was raised (negative = raised early).
    Plan lines not covered by as_of are "not raised yet" (censored at as_of - build date).
    """

    def __init__(self, k, as_of, shared: set):
        a = pd.Timestamp(as_of).normalize()
        self.as_of = a
        plan = k.plan[(k.plan.plan_status == "final") & ~k.plan.excluded & (k.plan.month <= a.strftime("%Y-%m"))]
        L = plan.merge(k.bom[["fg_code", "rm_code", "qty_per_fg"]], on="fg_code")
        L = L[~L.rm_code.isin(shared)]
        L = L.assign(need=L.planned_qty * L.qty_per_fg).sort_values(["build_date", "plan_line_id"])
        P = k.pol.merge(k.po[["po_id", "so_id", "created_at"]], on="po_id").sort_values(["created_at", "po_line_id"])
        by_key = {key: g for key, g in P.groupby(["so_id", "rm_code"])}
        dur, ev = [], []
        for key, g in L.groupby(["so_id", "rm_code"]):
            cum = g.need.cumsum().to_numpy()
            dates = g.build_date.to_numpy()
            ordered = 0.0
            p = by_key.get(key)
            if p is not None:
                for r in p.itertuples(index=False):
                    if ordered >= cum[-1] - 1e-9:
                        break                      # covers need beyond the known plan: no need date
                    i = int(np.searchsorted(cum, ordered + 1e-9, side="left"))
                    dur.append((r.created_at.normalize() - pd.Timestamp(dates[i])).days)
                    ev.append(True)
                    ordered += r.qty
            for j in np.where(cum > ordered + 0.5)[0]:
                dur.append((a - pd.Timestamp(dates[j])).days)
                ev.append(False)
        self.offsets = np.array(dur)
        self.events = np.array(ev, dtype=bool)
        self.km = km_fit(self.offsets + RAISE_SHIFT, self.events)

    def draw(self, need_day_offset: int, n, rng) -> Draw:
        """need_day_offset = (build date - as_of) in days. Returns the raise day as an offset from as_of."""
        age = RAISE_SHIFT - need_day_offset          # not raised before as_of: offset >= -need_day_offset
        level, km = pick_model([("all", self.km)], max(age, 0))
        if km is None:
            return Draw(np.full(n, INF_DAY), None, "none")
        s = sample_conditional(km, max(age, 0), n, rng)
        day = np.where(s >= INF_DAY, INF_DAY, s - RAISE_SHIFT + need_day_offset)
        return Draw(np.maximum(day, 0), level, "low")
