"""Public entry points: score(), chase_list(), what_if(), rollup()."""
from __future__ import annotations

import numpy as np
import pandas as pd

from . import config
from .run import Run, _offset

CONF_RANK = {"none": 0, "stale": 1, "low": 1, "high": 2}
CONF_TEXT = {
    "high": "Good: this supplier's own history",
    "low": "Rough: based on similar suppliers",
    "none": "Waiting longer than anything on record - counted as not arriving this month",
    "stale": "Rough: older than anything on record; timed from how such POs went before",
}
CHASE_COLUMNS = ["rank", "key", "sids", "kind", "value", "action", "owner", "so_id", "parts", "po_id", "supplier",
                 "p_in_time", "confidence", "why", "need_date", "decide_by", "deadline", "if_done_today",
                 "confidence_code", "what_if"]
WHAT_IF_TEXT = {
    "with_supplier": "if it were in stores tomorrow",
    "in_qc": "if checked today",
    "awaiting_approval": "if approved today (normal supplier time after that)",
    "no_po": "if raised and approved today (normal supplier time after that)",
    "bom": "not estimated: approving the BOM alone does not create parts",
}


def rollup(lines: pd.DataFrame, by: list[str]) -> pd.DataFrame:
    """Same maths at every level: sum line values, then divide. Totals always add up."""
    g = lines.groupby(by).agg(planned_units=("planned_qty", "sum"), planned_value=("planned_value", "sum"),
                              exp_units_month=("exp_units_month", "sum"), exp_units_date=("exp_units_date", "sum"),
                              exp_value_month=("exp_value_month", "sum"), exp_value_date=("exp_value_date", "sum"),
                              built_in_month=("built_in_month", "sum"), lines=("plan_line_id", "count"))
    g["score_month"] = g.exp_value_month / g.planned_value
    g["score_date"] = g.exp_value_date / g.planned_value
    g["value_at_risk"] = g.planned_value - g.exp_value_month
    return g.reset_index()


def _action_key(s) -> str:
    """One action per thing a person actually does: one call/approval per PO, one check per receipt,
    one new PO per (order, part)."""
    if s.kind in ("with_supplier", "awaiting_approval"):
        return f"{s.kind}:{s.po_id}"
    return s.sid


def _days(n) -> str:
    """1 day / 2 days."""
    return f"{int(n)} day" if int(n) == 1 else f"{int(n)} days"


def chase_list(run: Run, blame: dict, top: int | None = None) -> pd.DataFrame:
    k = run.k
    people = k.people.set_index("person_id")["name"].to_dict()
    vname = run.models.vendor_name
    names = k.products.set_index("product_code")["name"].to_dict()
    src = {s.sid: s for s in run.sources}
    me_off = _offset(run.month_end, run.as_of)

    groups: dict = {}
    for sid, val in blame.items():
        if sid.startswith("OTHER:"):
            continue          # earlier lines / expected rejects: not an action (reported as a total)
        if sid.startswith("BOM:"):
            groups.setdefault(sid, {"kind": "bom", "fg": sid[4:], "srcs": [], "value": 0.0})["value"] += val
            continue
        s = src[sid]
        g = groups.setdefault(_action_key(s), {"kind": s.kind, "srcs": [], "value": 0.0})
        g["srcs"].append(s)
        g["value"] += val

    rows = []
    for key, g in groups.items():
        if g["kind"] == "bom":
            fg = g["fg"]
            rows.append({"key": key, "sids": [key], "kind": "bom", "value": g["value"],
                         "action": f"Approve the bill of materials for {fg} ({names.get(fg, fg)})",
                         "owner": people.get("P11"), "so_id": None, "parts": None, "po_id": None, "supplier": None,
                         "p_in_time": 0.0, "confidence": "high", "why": "New product; BOM still with NPD"})
            continue
        ss = g["srcs"]
        s = ss[0]
        sup = vname.get(s.vendor_id, "unknown supplier")
        seen, bits = set(), []
        for x in ss:                       # a line split into first delivery + balance is shown once
            base = x.sid.replace(":balance", "")
            if base in seen:
                continue
            seen.add(base)
            q = x.detail.get("open_qty", x.detail.get("missing_qty", x.detail.get("received_qty", 0)))
            bits.append(f"{int(round(q)):,} {names.get(x.rm_code, x.rm_code)}")
        parts = ", ".join(bits)
        # chance that ALL of this action's blamed parts are usable by month end
        p_in = float(np.mean(np.all(np.vstack([x.usable for x in ss]) <= me_off, axis=0)))
        conf = min((x.confidence for x in ss), key=lambda c: CONF_RANK.get(c, 0))
        d = s.detail
        if s.kind == "with_supplier":
            act = f"Chase {sup} for {parts} on {s.po_id}"
            late = max(x.detail["days_past_promise"] for x in ss)
            why = (f"{_days(late)} past promised date" if late > 0 else f"due {d['promised_date']}") \
                  + f"; {_days(d['age_days'])} since approval"
        elif s.kind == "awaiting_approval":
            act = f"Approve {s.po_id} ({parts}; supplier {sup})"
            why = f"Waiting for approval for {_days(d['waiting_days'])}"
        elif s.kind == "in_qc":
            act = f"Clear quality check of {d['receipt_id']} ({parts})"
            why = f"Delivered {d['waiting_days']} day(s) ago, not checked yet"
        else:
            act = f"Raise a PO for {parts} for {s.so_id} (supplier {sup})"
            why = "Needed by the plan but not ordered"
        rows.append({"key": key, "sids": [x.sid for x in ss], "kind": s.kind, "value": g["value"], "action": act,
                     "owner": people.get(s.owner_id, s.owner_id), "so_id": s.so_id, "parts": parts, "po_id": s.po_id,
                     "supplier": sup, "p_in_time": p_in, "confidence": conf, "why": why})
    if not rows:      # e.g. a finished month: nothing to chase, but keep the columns (API/store rely on them)
        return pd.DataFrame(columns=CHASE_COLUMNS)
    df = pd.DataFrame(rows)
    df = df.join(df.apply(lambda r: pd.Series(_deadline(run, r, src)), axis=1))
    df["confidence_code"] = df["confidence"]
    df["confidence"] = df.confidence_code.map(CONF_TEXT)
    df["what_if"] = df.kind.map(WHAT_IF_TEXT)
    df = df.sort_values(["value", "key"], ascending=[False, True]).reset_index(drop=True)
    df.insert(0, "rank", np.arange(1, len(df) + 1))
    return df.head(top) if top else df


def _d(ts) -> str:
    return f"{ts.day} {ts.strftime('%b')}"


def _deadline(run: Run, r, src: dict) -> dict:
    """Decide-by date and one plain sentence per chase item (80% likely, from the supplier history)."""
    out = {"need_date": None, "decide_by": None, "deadline": None, "if_done_today": None}
    if r.kind == "bom":
        fg = r.key[4:]
        d, need = run.bom_decide_by(fg)
        if need is None:
            return out
        out["need_date"] = need.date()
        if d is pd.NaT or d is None:
            out["deadline"] = f"Even if approved today, its parts are unlikely in time for the {_d(need)} build"
        elif d >= run.as_of:
            out["decide_by"] = d.date()
            out["deadline"] = f"Approve by {_d(d)} or the {_d(need)} build of {fg} slips"
        else:
            out["decide_by"] = d.date()
            out["deadline"] = f"Was due {_d(d)}: the {_d(need)} build of {fg} will slip"
        return out
    ss = [src[x] for x in r.sids]
    so = ss[0].so_id
    needs = [n for n in (run.needed_by(x.so_id, x.rm_code) for x in ss) if n is not None]
    if not needs:
        return out
    need = min(needs)
    out["need_date"] = need.date()
    if r.kind == "with_supplier":
        out["deadline"] = f"Needed in stores by {_d(need)} for {so}"
        return out
    if r.kind == "in_qc":
        out["decide_by"] = need.date()
        out["deadline"] = f"Check by {_d(need)} or {so} slips"
        return out
    verb = "Approve" if r.kind == "awaiting_approval" else "Raise and approve"
    dbs = [run.decide_by(x)[0] for x in ss]
    real = [d for d in dbs if d is not None and d is not pd.NaT]
    alts = np.concatenate([x.alt for x in ss if x.alt is not None]) if any(x.alt is not None for x in ss) else None
    if alts is not None:
        med = np.quantile(alts, 0.5, method="higher")
        if med < config.INF_DAY // 2:
            out["if_done_today"] = (run.as_of + pd.Timedelta(days=int(med))).date()
    if not real:
        out["deadline"] = f"Even if done today, unlikely in stores by {_d(need)} for {so}"
        return out
    d = min(real)
    out["decide_by"] = d.date()
    if d >= run.as_of:
        out["deadline"] = f"{verb} by {_d(d)} or {so} slips"
    else:
        # the 80%-safe day has passed; say what happens if it is done today (median arrival) vs the build date
        today = pd.Timestamp(out["if_done_today"]) if out["if_done_today"] else None
        if today is None:
            out["deadline"] = f"Was due {_d(d)}; even if done today, {so}'s {_d(need)} build is unlikely to make it"
        elif today <= need:
            out["deadline"] = f"Was due {_d(d)} to be safe; done today, likely in stores {_d(today)}, before {so}'s {_d(need)} build"
        else:
            out["deadline"] = f"Was due {_d(d)}; done today, likely in stores {_d(today)}, after {so}'s {_d(need)} build"
    return out


def what_if(run: Run, base_head: dict, overrides: dict) -> dict:
    """Re-run with sources forced usable on given day offsets, using the SAME random draws as the base."""
    h = run.simulate(overrides, attribute=False)["headline"]
    return {"score_month": h["score_month"], "score_date": h["score_date"],
            "delta_month": h["score_month"] - base_head["score_month"],
            "delta_date": h["score_date"] - base_head["score_date"],
            "delta_value_month": h["exp_value_month"] - base_head["exp_value_month"]}


def _overrides(run: Run, kind: str, sids: list, delay: int = 0) -> dict:
    """What 'fixing' each kind of action means in the what-if.
    Supplier chase: in stores tomorrow. Quality check: checked today (usable tomorrow).
    Approve / raise PO: approved (raised) today, then the SAME sampled supplier time as the base run.
    delay=1: the same action done one day later (used for "what waiting costs")."""
    src = {s.sid: s for s in run.sources}
    out = {}
    for sid in sids:
        s = src[sid]
        if kind in ("awaiting_approval", "no_po") and s.alt is not None:
            out[sid] = s.alt + delay if delay else s.alt        # INF + 1 stays far beyond the horizon
        else:
            out[sid] = 1 + delay
    return out


def add_what_if(run: Run, base_head: dict, chase: pd.DataFrame, candidates: int = 40) -> pd.DataFrame:
    """Exact re-run for the top `candidates` actions by value held back, then sort by score gain.

    Ranking is by gain (what fixing it actually adds to the month score); "holds back" stays as a
    second column. Actions outside the candidate set get no gain and are listed after, by holds back.
    BOM items get no gain (approving the BOM alone does not create parts)."""
    c = chase.copy()
    c["gain_pts"] = np.nan
    c["gain_value"] = np.nan
    c["wait_cost"] = np.nan       # Rs of the month lost if the action is done tomorrow instead of today
    if c.empty:
        return c
    for i in c.index[:candidates]:
        row = c.loc[i]
        if row.kind == "bom":
            continue
        w = what_if(run, base_head, _overrides(run, row.kind, row.sids))
        c.loc[i, "gain_pts"] = w["delta_month"] * 100
        c.loc[i, "gain_value"] = w["delta_value_month"]
        w1 = what_if(run, base_head, _overrides(run, row.kind, row.sids, delay=1))
        c.loc[i, "wait_cost"] = max(0.0, w["delta_value_month"] - w1["delta_value_month"])
    c["_has"] = c.gain_pts.notna()
    c = c.sort_values(["_has", "gain_pts", "value", "key"], ascending=[False, False, False, True]).drop(columns="_has")
    c = c.reset_index(drop=True)
    c["rank"] = np.arange(1, len(c) + 1)
    return c


def score(tables, as_of, month: str, **kw) -> dict:
    run = Run(tables, as_of, month, **kw)
    res = run.simulate()
    res["run"] = run
    res["chase"] = chase_list(run, res["blame"])
    res["other_value"] = sum(v for s, v in res["blame"].items() if s.startswith("OTHER:"))
    return res
