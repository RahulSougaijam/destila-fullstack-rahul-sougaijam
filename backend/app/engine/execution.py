"""Execution factor: when every part WAS in stores in time, how much of the plan line got built?

Learned only from COMPLETE months that ended before as_of (for the 1 Nov back-test: October only).
Uses only known_at(as_of) data, so later months cannot leak in.

A line counts as "parts ready by day D" if, for every tracked part, the order's cumulative
quality-passed quantity before D covers the cumulative need of that order's plan lines up to
and including this line (lines in build-date order). Shared-pool parts are not tracked.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

from .allocate import allocate_builds
from .stock import passes_by_day

FAR = pd.Timestamp("2099-01-01")


@dataclass
class ExecFactor:
    by_plan_date: float       # factor for "built by planned date"
    in_month: float           # factor for "built within the month"
    months_used: list
    lines_ready_plan_date: int
    lines_ready_month_end: int
    note: str


def ready_dates(k, plan_alloc: pd.DataFrame, shared: set) -> pd.Series:
    """Ex-post date from which all tracked parts of each final plan line were in stores."""
    passes = passes_by_day(k)
    lines = plan_alloc[(plan_alloc.plan_status == "final") & ~plan_alloc.excluded] \
        .sort_values(["build_date", "plan_line_id"])
    L = lines.merge(k.bom[["fg_code", "rm_code", "qty_per_fg"]], on="fg_code")
    L = L[~L.rm_code.isin(shared)].copy()
    L["need"] = L.planned_qty * L.qty_per_fg
    L["cum"] = L.groupby(["so_id", "rm_code"]).need.cumsum()
    cum_pass = {key: g.groupby("day").qty_passed.sum().cumsum()
                for key, g in passes.groupby(["so_id", "rm_code"])}
    out = []
    for row in L.itertuples(index=False):
        x = cum_pass.get((row.so_id, row.rm_code))
        if x is None:
            out.append((row.plan_line_id, FAR))
            continue
        ok = x[x >= row.cum - 1e-9]
        out.append((row.plan_line_id, ok.index[0] + pd.Timedelta(days=1) if len(ok) else FAR))
    d = pd.DataFrame(out, columns=["plan_line_id", "ready"])
    return d.groupby("plan_line_id").ready.max()


def execution_factor(k, as_of, shared: set) -> ExecFactor:
    as_of = pd.Timestamp(as_of).normalize()
    alloc = allocate_builds(k.plan, k.actuals)
    month_end = alloc.build_date + pd.offsets.MonthEnd(0)
    complete = alloc[(alloc.plan_status == "final") & ~alloc.excluded & (month_end < as_of)]
    months = sorted(complete.month.unique())
    if complete.empty:
        return ExecFactor(1.0, 1.0, [], 0, 0, "No complete month before this date; factor set to 1.0.")
    rd = ready_dates(k, alloc, shared)
    c = complete.join(rd, on="plan_line_id")
    c["ready"] = c.ready.fillna(FAR)
    a = c.ready <= c.build_date
    b = c.ready <= c.build_date + pd.offsets.MonthEnd(0)

    def share(mask, col):
        den = c.loc[mask, "planned_qty"].sum()
        return float(c.loc[mask, col].sum() / den) if den else 1.0

    return ExecFactor(share(a, "built_by_plan_date"), share(b, "built_in_month"), months,
                      int(a.sum()), int(b.sum()),
                      f"Learned from {', '.join(months)}: of lines whose parts were all in stores in time, "
                      f"this share was actually built.")


def execution_factor_replay(k, as_of, shared: set) -> ExecFactor:
    """Fixes #17-19: learn the factor with the SAME allocation the simulation uses.

    For each complete month M before as_of: start from stock at the first day of M, feed in the
    quality passes that ACTUALLY happened during M, let backlog + M's lines take parts in build-date
    order with partial builds allowed, and compare what could have been built with what was built.
    """
    from .asof import known_at
    from .stock import stock_at
    as_of = pd.Timestamp(as_of).normalize()
    alloc_now = allocate_builds(k.plan, k.actuals)
    fin = alloc_now[(alloc_now.plan_status == "final") & ~alloc_now.excluded]
    months = sorted(m for m in fin.month.unique() if pd.Timestamp(m + "-01") + pd.offsets.MonthEnd(0) < as_of)
    if not months:
        return ExecFactor(1.0, 1.0, [], 0, 0, "No complete month before this date; factor set to 1.0.")
    bom = k.bom[~k.bom.rm_code.isin(shared)]
    parts_of = {fg: list(zip(g.rm_code, g.qty_per_fg)) for fg, g in bom.groupby("fg_code")}
    passes = passes_by_day(k)
    num_m = den_m = num_d = den_d = 0.0
    n_ready_m = n_ready_d = 0
    for m in months:
        ms = pd.Timestamp(m + "-01")
        me = ms + pd.offsets.MonthEnd(0)
        km = known_at(k, ms)
        stock = stock_at(km, ms, shared=shared).qty
        start = allocate_builds(km.plan, km.actuals)
        q = start[(start.plan_status == "final") & ~start.excluded & (start.remaining > 0)
                  & (start.build_date <= me)].sort_values(["build_date", "plan_line_id"])
        arr = passes[(passes.day >= ms) & (passes.day <= me)].assign(usable=lambda x: x.day + pd.Timedelta(days=1))
        arr = {key: g[["usable", "qty_passed"]].values for key, g in arr.groupby(["so_id", "rm_code"])}

        def avail(key, D):
            a = arr.get(key)
            extra = float(a[a[:, 0] <= D, 1].sum()) if a is not None else 0.0
            return stock.get(key, 0.0) + extra

        out = {}
        for mode in ("month", "date"):
            used, b_of = {}, {}
            for row in q.itertuples(index=False):
                scored = row.month == m
                D = me if mode == "month" else (row.build_date if scored else ms)
                parts = parts_of.get(row.fg_code, [])
                fr = [(avail((row.so_id, rm), D) - used.get((row.so_id, rm), 0.0)) / qq for rm, qq in parts]
                b = max(0.0, min([row.remaining] + fr)) if parts else float(row.remaining)
                for rm, qq in parts:
                    used[(row.so_id, rm)] = used.get((row.so_id, rm), 0.0) + b * qq
                if scored:
                    b_of[row.plan_line_id] = b
            out[mode] = b_of
        actual = alloc_now.set_index("plan_line_id")
        for pid, b in out["month"].items():
            bd = min(out["date"][pid], b)
            num_m += actual.loc[pid, "built_in_month"]
            den_m += b
            num_d += actual.loc[pid, "built_by_plan_date"]
            den_d += bd
            n_ready_m += b > 0
            n_ready_d += bd > 0
    f_m = min(1.0, num_m / den_m) if den_m else 1.0
    f_d = min(1.0, num_d / den_d) if den_d else 1.0
    return ExecFactor(f_d, f_m, months, int(n_ready_d), int(n_ready_m),
                      f"Learned from {', '.join(months)} by replaying each month with the parts that actually "
                      f"arrived: built / could-have-been-built (raw {num_m / den_m if den_m else 1:.3f} in month, "
                      f"{num_d / den_d if den_d else 1:.3f} by date; capped at 1).")
