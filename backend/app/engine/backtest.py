"""Back-test helpers shared by scripts/backtest.py and the API (which stores the result at startup)."""
from __future__ import annotations

import numpy as np
import pandas as pd

from .allocate import allocate_builds

BINS = np.linspace(0, 1, 11)


def calibration(pred: pd.Series, actual: pd.Series, weight: pd.Series):
    """Value-weighted calibration error over 10 bands of predicted share, plus line-level error and the table."""
    band = np.clip(np.digitize(pred, BINS[1:-1]), 0, 9)
    df = pd.DataFrame({"band": band, "p": pred, "a": actual, "w": weight})
    rows = []
    for b, g in df.groupby("band"):
        w = g.w.sum()
        rows.append({"band": f"{BINS[b]:.0%}-{BINS[b + 1]:.0%}", "lines": len(g), "value_cr": w / 1e7,
                     "predicted": (g.p * g.w).sum() / w, "actual": (g.a * g.w).sum() / w})
    t = pd.DataFrame(rows)
    ece = float((t.value_cr * (t.predicted - t.actual).abs()).sum() / t.value_cr.sum())
    mae = float((df.w * (df.p - df.a).abs()).sum() / df.w.sum())
    return ece, mae, t


def outcomes(tables, month: str) -> pd.DataFrame:
    """Actual result per final plan line of `month`, using ALL builds in the data."""
    a = allocate_builds(tables.plan, tables.actuals)
    return a[(a.month == month) & (a.plan_status == "final") & ~a.excluded].set_index("plan_line_id")


def compare(tables, lines: pd.DataFrame, month: str, line_filter=None) -> dict:
    """Predicted (from a scored run's lines) vs actual, value-weighted, for both measures."""
    L = lines.set_index("plan_line_id") if "plan_line_id" in lines.columns else lines
    act = outcomes(tables, month)
    L = L.join(act[["built_in_month", "built_by_plan_date"]].add_prefix("act_"))
    if line_filter is not None:
        L = L[line_filter(L)]
    w = L.planned_value
    out = {"lines": len(L), "planned_value": float(w.sum())}
    for kind, pcol, acol in (("month", "exp_units_month", "act_built_in_month"),
                             ("date", "exp_units_date", "act_built_by_plan_date")):
        p = L[pcol] / L.planned_qty
        a = L[acol] / L.planned_qty
        ece, mae, table = calibration(p, a, w)
        out[kind] = {"predicted": float((p * w).sum() / w.sum()), "actual": float((a * w).sum() / w.sum()),
                     "ece": ece, "line_mae": mae, "table": table.to_dict("records")}
    out["_lines"] = L
    return out
