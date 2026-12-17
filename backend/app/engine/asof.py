"""The leakage gate.

known_at(tables, as_of) returns ONLY what a planner could have known at the start of day `as_of`.
Every engine calculation receives the output of this function, never the raw tables.

What is removed or rewritten:
  - sales orders created on/after as_of
  - POs created on/after as_of; approvals on/after as_of are blanked (PO counts as unapproved)
  - purchase_order_lines.qty_received is DROPPED: it is a "current state" column (as of 15 Dec)
    and would leak future deliveries. Received qty is always re-derived from receipts.
  - receipts with GRN date on/after as_of; gate dates on/after as_of are blanked
  - quality checks on/after as_of (and checks of receipts that are not known yet)
  - builds on/after as_of
  - stock snapshots dated after as_of (a snapshot dated D is the stock at the START of D,
    verified: snapshot(D1) = snapshot(D0) + passes in [D0, D1) - builds in [D0, D1))
The production plan and BOM have no publish dates; the plan for month M is assumed known
from the first day of M (drafts: whenever they exist). This is the one assumption we cannot test.
"""
from __future__ import annotations

import pandas as pd

from .loader import Tables


def known_at(t: Tables, as_of) -> Tables:
    as_of = pd.Timestamp(as_of).normalize()
    k = t.copy()

    k.so = k.so[k.so.created_at < as_of]
    k.sol = k.sol[k.sol.so_id.isin(k.so.so_id)]

    k.po = k.po[k.po.created_at < as_of].copy()
    k.po.loc[k.po.approved_at >= as_of, "approved_at"] = pd.NaT
    k.po["status"] = k.po.approved_at.notna().map({True: "approved", False: "draft"})

    k.pol = k.pol[k.pol.po_id.isin(k.po.po_id)].drop(columns=["qty_received"], errors="ignore")

    k.receipts = k.receipts[(k.receipts.grn_date < as_of) & k.receipts.po_line_id.isin(k.pol.po_line_id)].copy()
    k.receipts.loc[k.receipts.gate_date >= as_of, "gate_date"] = pd.NaT

    k.qc = k.qc[(k.qc.checked_at < as_of) & k.qc.receipt_id.isin(k.receipts.receipt_id)]

    k.actuals = k.actuals[k.actuals.build_date < as_of]
    k.inv = k.inv[k.inv.snapshot_date <= as_of]
    return k
