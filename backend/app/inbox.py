"""Value Chain Inbox (bonus): 518 open problems, one row per part per product build per order.

Rules that keep the numbers honest:
  * value at risk is repeated on every part row of a build, so money is counted ONCE PER BUILD
    (so_id, fg_code, build_date). Summing rows would say Rs 179.7 cr instead of Rs 34.8 cr.
  * a build can wait on several owners / stages / suppliers, so money per owner, stage or supplier
    overlaps and is labelled "builds touched"; row counts always add up. Money per customer adds up.
  * rows with no value given (one build, SO-128) are kept, counted, and left out of the money.
Severity in the file follows days to the build date (as of 15 Dec): Critical <= 7, Warning 8-21, Watch >= 22.
"""
from __future__ import annotations

import os

import numpy as np
import pandas as pd

STAGES = ["BOM not approved", "PO not raised", "PO awaiting approval", "PO raised (with supplier)",
          "Partly received", "In quality check", "Received, short"]
SEVERITIES = ["Critical", "Warning", "Watch"]
SEV_RANK = {s: i for i, s in enumerate(SEVERITIES)}
BUILD = ["so_id", "fg_code", "build_date"]
FILTERS = ["customer", "owner", "stage", "severity", "vendor", "root_cause"]


def path(data_dir: str) -> str:
    """The inbox lives next to the tables: data/bonus/value_chain_inbox.csv."""
    return os.path.join(os.path.dirname(os.path.abspath(data_dir)), "bonus", "value_chain_inbox.csv")


def prepare(raw: pd.DataFrame, plan: pd.DataFrame | None = None) -> pd.DataFrame:
    """plan (optional): the production plan, to tell how many plan dates each inbox build covers. The file puts
    each order and product's whole remaining quantity on its next build date (80 of 99 builds cover more than
    one plan date), so the screen says "from <date>" for those. Totals and severity are left as the file has them."""
    d = raw.copy()
    for c in ("so_value", "value_at_risk", "planned_qty", "qty_needed", "qty_usable", "days_in_stage"):
        d[c] = pd.to_numeric(d[c].replace("", np.nan))
    for c in ("vendor", "po_id"):
        d[c] = d[c].replace("", None)
    d["row_id"] = np.arange(len(d))
    d["sev_rank"] = d.severity.map(SEV_RANK)
    d["plan_dates"] = 1
    if plan is not None and len(d):
        p = plan[["so_id", "fg_code", "build_date"]].assign(build_date=lambda x: pd.to_datetime(x.build_date)).drop_duplicates()
        bd = pd.to_datetime(d.build_date)
        keys = d[["so_id", "fg_code"]].assign(bd=bd).drop_duplicates()
        n = {(r.so_id, r.fg_code, r.bd): int(((p.so_id == r.so_id) & (p.fg_code == r.fg_code) & (p.build_date >= r.bd)).sum())
             for r in keys.itertuples()}
        d["plan_dates"] = [max(1, n.get((so, fg, b), 1)) for so, fg, b in zip(d.so_id, d.fg_code, bd)]
    return d


def _money(rows: pd.DataFrame) -> float:
    """Value at risk counted once per build."""
    b = rows.drop_duplicates(BUILD)
    return float(b.value_at_risk.fillna(0).sum())


def _filter(d: pd.DataFrame, f: dict, skip: str | None = None) -> pd.DataFrame:
    for k in FILTERS:
        if k != skip and f.get(k):
            d = d[d[k] == f[k]]
    q = (f.get("q") or "").strip().lower()
    if q:
        hay = (d.customer + " " + d.so_id + " " + d.fg_code + " " + d.fg_name + " " + d.rm_code + " " + d.rm_name
               + " " + d.vendor.fillna("") + " " + d.po_id.fillna("") + " " + d.owner).str.lower()
        d = d[hay.str.contains(q, regex=False)]
    return d


def _sev(rows: pd.DataFrame) -> dict:
    c = rows.severity.value_counts()
    return {s.lower(): int(c.get(s, 0)) for s in SEVERITIES}


def _part(r) -> dict:
    return {"row_id": int(r.row_id), "rm_code": r.rm_code, "rm_name": r.rm_name,
            "qty_needed": int(r.qty_needed), "qty_usable": int(r.qty_usable), "stage": r.stage, "owner": r.owner,
            "days_in_stage": int(r.days_in_stage), "root_cause": r.root_cause, "severity": r.severity,
            "vendor": None if pd.isna(r.vendor) else r.vendor, "po_id": None if pd.isna(r.po_id) else r.po_id}


def _builds(rows: pd.DataFrame) -> list:
    out = []
    for (so, fg, bd), g in rows.groupby(BUILD, sort=False):
        f = g.iloc[0]
        out.append({"key": f"{so}|{fg}|{bd}", "fg_code": fg, "fg_name": f.fg_name, "build_date": bd,
                    "planned_qty": int(f.planned_qty), "plan_dates": int(f.plan_dates), "value": None if pd.isna(f.value_at_risk) else float(f.value_at_risk),
                    "rows": len(g), **_sev(g), "worst": int(g.sev_rank.min()),
                    "parts": [_part(r) for r in g.sort_values(["sev_rank", "days_in_stage"], ascending=[True, False]).itertuples()]})
    out.sort(key=lambda b: (b["worst"], b["build_date"], -(b["value"] or 0)))
    return out


def _orders(rows: pd.DataFrame) -> list:
    out = []
    for so, g in rows.groupby("so_id", sort=False):
        f = g.iloc[0]
        out.append({"key": so, "so_id": so, "customer": f.customer, "due_date": f.so_due_date, "so_value": float(f.so_value),
                    "value": _money(g), "rows": len(g), **_sev(g), "worst": int(g.sev_rank.min()),
                    "no_value_builds": int(g[g.value_at_risk.isna()].drop_duplicates(BUILD).shape[0]),
                    "children": _builds(g)})
    out.sort(key=lambda o: (o["worst"], -o["value"]))
    return out


def tree(rows: pd.DataFrame, group: str) -> list:
    """Top level = customer (the brief's tree) or owner / supplier / stage, then order -> build -> part."""
    col = {"customer": "customer", "owner": "owner", "supplier": "vendor", "stage": "stage"}[group]
    key = rows[col].fillna("No supplier yet")
    out = []
    for k, g in rows.groupby(key, sort=False):
        out.append({"key": k, "value": _money(g), "rows": len(g), **_sev(g), "orders": int(g.so_id.nunique()),
                    "children": _orders(g)})
    if group == "stage":
        out.sort(key=lambda x: STAGES.index(x["key"]) if x["key"] in STAGES else 99)
    else:
        out.sort(key=lambda x: (-x["critical"], -x["value"]) if group != "customer" else -x["value"])
    return out


def call_first(rows: pd.DataFrame) -> list:
    """Which supplier to call first: most Critical rows, then value of builds touched, then longest wait."""
    out = []
    for v, g in rows[rows.vendor.notna()].groupby("vendor"):
        out.append({"vendor": v, "rows": len(g), **_sev(g), "value": _money(g), "longest_wait": int(g.days_in_stage.max()),
                    "pos": sorted(g.po_id.dropna().unique().tolist()),
                    "owners": sorted(g.owner.unique().tolist())})
    out.sort(key=lambda x: (-x["critical"], -x["value"], -x["longest_wait"], x["vendor"]))
    return out


def facet(d: pd.DataFrame, f: dict, col: str, order: list | None = None) -> list:
    """Counts per value of `col`, under every filter EXCEPT the one on `col` (so the strip still shows all)."""
    rows = _filter(d, f, skip=col)
    vals = order or sorted(d[col].dropna().unique().tolist())
    out = []
    for v in vals:
        g = rows[rows[col] == v]
        out.append({"key": v, "rows": len(g), **_sev(g), "value": _money(g), "builds": int(g.drop_duplicates(BUILD).shape[0])})
    return out


def view(d: pd.DataFrame, f: dict, group: str = "customer") -> dict:
    rows = _filter(d, f)
    all_builds = d.drop_duplicates(BUILD)
    return {
        "as_of": "2026-12-15",
        "all": {"rows": len(d), "builds": len(all_builds), "orders": int(d.so_id.nunique()), "value": _money(d),
                "value_if_rows_added": float(d.value_at_risk.fillna(0).sum()),
                "no_value_builds": int(all_builds.value_at_risk.isna().sum()),
                "no_value_rows": int(d.value_at_risk.isna().sum())},
        "shown": {"rows": len(rows), "builds": int(rows.drop_duplicates(BUILD).shape[0]), "orders": int(rows.so_id.nunique()),
                  "value": _money(rows), **_sev(rows)},
        "stages": facet(d, f, "stage", STAGES),
        "owners": facet(d, f, "owner"),
        "customers": sorted(facet(d, f, "customer"), key=lambda x: -x["value"]),
        # the CEO view always shows the whole inbox, whatever is filtered below it
        "customers_all": sorted(facet(d, {}, "customer"), key=lambda x: -x["value"]),
        "owners_all": sorted(facet(d, {}, "owner"), key=lambda x: (-x["rows"], x["key"])),
        "options": {k: sorted(d[k].dropna().unique().tolist()) if k not in ("stage", "severity") else (STAGES if k == "stage" else SEVERITIES)
                    for k in FILTERS},
        "call_first": call_first(rows),
        "tree": tree(rows, group),
    }
