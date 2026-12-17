"""Usable stock at the start of the as-of day.

Method (as agreed):
  1. Take the latest real snapshot dated on/before as_of (snapshots are start-of-day).
  2. Roll forward: + quantity that passed quality check in [snapshot day, as_of)
                   - parts used by builds in [snapshot day, as_of)  (built qty x BOM qty).
  3. Only parts that have NO record in any known snapshot are rebuilt from scratch:
     passed quality - used, over all known history. Marked "stock estimated".
"Usable" = passed incoming quality check (stores hold only passed stock).
Order-specific stock is keyed by (so_id, rm_code); shared parts use so_id = "SHARED".
"""
from __future__ import annotations

from dataclasses import dataclass

import pandas as pd

SHARED = "SHARED"


@dataclass
class StockResult:
    qty: dict                 # (so_id, rm_code) -> usable qty (>= 0)
    snapshot_date: pd.Timestamp | None
    estimated_parts: set      # parts rebuilt from receipts (no stock records)
    clipped: list             # (so_id, rm_code, raw_value) where roll-forward went negative
    shared_parts: set


def passes_by_day(k) -> pd.DataFrame:
    """Quality-passed quantity with its order and part (one row per receipt)."""
    x = k.receipts.merge(k.qc[["receipt_id", "checked_at", "qty_passed"]], on="receipt_id") \
        .merge(k.pol[["po_line_id", "po_id", "rm_code"]], on="po_line_id") \
        .merge(k.po[["po_id", "so_id"]], on="po_id")
    x["day"] = x.checked_at.dt.normalize()
    return x


def consumption(k) -> pd.DataFrame:
    c = k.actuals.merge(k.bom[["fg_code", "rm_code", "qty_per_fg"]], on="fg_code")
    c["used"] = c.built_qty * c.qty_per_fg
    return c


def stock_at(k, as_of, shared: set | None = None) -> StockResult:
    as_of = pd.Timestamp(as_of).normalize()
    inv = k.inv[k.inv.snapshot_date <= as_of]
    if shared is None:
        shared = set(k.inv.loc[k.inv.so_id.isna(), "rm_code"])
    passes = passes_by_day(k)
    passes = passes[passes.day < as_of]
    used = consumption(k)
    used = used[used.build_date < as_of]
    used = used.assign(key_so=used.so_id.where(~used.rm_code.isin(shared), SHARED))

    snap_date = inv.snapshot_date.max() if len(inv) else None
    qty: dict = {}
    if snap_date is not None:
        s = inv[inv.snapshot_date == snap_date]
        for row in s.itertuples(index=False):
            qty[(row.so_id if isinstance(row.so_id, str) else SHARED, row.rm_code)] = float(row.qty_usable)
        win_p = passes[passes.day >= snap_date]
        win_u = used[used.build_date >= snap_date]
    else:
        win_p, win_u = passes.iloc[0:0], used.iloc[0:0]

    in_records = set(inv.rm_code)
    estimated = (set(passes.rm_code) | set(used.rm_code)) - in_records - shared

    # roll forward parts that have records
    for (s, rm), v in win_p[~win_p.rm_code.isin(estimated)].groupby(["so_id", "rm_code"]).qty_passed.sum().items():
        qty[(s, rm)] = qty.get((s, rm), 0.0) + v
    for (s, rm), v in win_u[~win_u.rm_code.isin(estimated)].groupby(["key_so", "rm_code"]).used.sum().items():
        qty[(s, rm)] = qty.get((s, rm), 0.0) - v
    # rebuild parts with no records at all
    for (s, rm), v in passes[passes.rm_code.isin(estimated)].groupby(["so_id", "rm_code"]).qty_passed.sum().items():
        qty[(s, rm)] = qty.get((s, rm), 0.0) + v
    for (s, rm), v in used[used.rm_code.isin(estimated)].groupby(["key_so", "rm_code"]).used.sum().items():
        qty[(s, rm)] = qty.get((s, rm), 0.0) - v

    clipped = [(s, rm, v) for (s, rm), v in qty.items() if v < 0]
    qty = {key: max(v, 0.0) for key, v in qty.items()}
    return StockResult(qty, snap_date, estimated, clipped, shared)
