"""Match builds to plan lines.

Builds have no plan line id, so each (order, product) build is matched to that order+product's
plan lines oldest planned date first. Consequence (intended): a December build of an order that
still has unbuilt October/November lines pays off that backlog first and does NOT count for December.
"""
from __future__ import annotations

import pandas as pd


def allocate_builds(plan: pd.DataFrame, actuals: pd.DataFrame) -> pd.DataFrame:
    """Return plan with columns built, built_in_month, built_by_plan_date (all from actuals given)."""
    p = plan.sort_values(["so_id", "fg_code", "build_date", "plan_line_id"]).copy()
    p["built"] = 0
    p["built_in_month"] = 0
    p["built_by_plan_date"] = 0
    acts = actuals.sort_values("build_date")
    groups = {key: g[["build_date", "built_qty"]].values.tolist()
              for key, g in acts.groupby(["so_id", "fg_code"])}
    built, in_month, by_date = [], [], []
    queues = {k: [[d, q] for d, q in v] for k, v in groups.items()}
    for row in p.itertuples(index=False):
        q = queues.get((row.so_id, row.fg_code), [])
        need = 0 if row.excluded else row.planned_qty
        got = inm = ond = 0
        for a in q:
            if need == 0:
                break
            if a[1] == 0:
                continue
            take = min(need, a[1])
            a[1] -= take
            need -= take
            got += take
            if a[0].strftime("%Y-%m") == row.month:
                inm += take
            if a[0] <= row.build_date:
                ond += take
        built.append(got)
        in_month.append(inm)
        by_date.append(ond)
    p["built"] = built
    p["built_in_month"] = in_month
    p["built_by_plan_date"] = by_date
    p["remaining"] = (p.planned_qty - p.built).where(~p.excluded, 0)
    return p.sort_index()


def unallocated_builds(plan: pd.DataFrame, actuals: pd.DataFrame) -> int:
    """Units built that no plan line can absorb (should be 0; tested)."""
    alloc = allocate_builds(plan, actuals)
    return int(actuals.built_qty.sum() - alloc.built.sum())
