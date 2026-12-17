"""A tiny hand-made factory so every expected answer can be worked out on paper.

Default world (as of 2026-12-15):
  Order S1 (customer C1), product F1 at Rs 1,000. BOM of F1: 1 x R1, 2 x R2, 1 x R9 (R9 = shared pool).
  December plan: line A on 20 Dec (10 units), line B on 22 Dec (10 units).
  Stock on 15 Dec: S1/R1 = 20, S1/R2 = `r2_stock`, shared R9 = 1,000.
  Supplier V1 (domestic) history: `n_hist` PO lines for order H1, each fully received exactly
  `lead` days after approval, quality-checked 1 day after delivery.
"""
from __future__ import annotations

import pandas as pd

from app.engine.loader import prepare

COLS = {
    "sales_orders": "so_id,customer_id,created_at,due_date,salesperson_id,status",
    "sales_order_lines": "so_line_id,so_id,fg_code,qty,unit_price",
    "production_plan": "plan_line_id,plan_version,plan_status,build_date,so_id,fg_code,planned_qty",
    "production_actuals": "build_date,so_id,fg_code,built_qty",
    "products": "product_code,name,type,category,uom",
    "bom": "fg_code,rm_code,qty_per_fg,bom_version,bom_status",
    "purchase_orders": "po_id,vendor_id,buyer_id,so_id,created_at,approved_at,currency,status",
    "purchase_order_lines": "po_line_id,po_id,rm_code,qty,unit_price,promised_date,qty_received",
    "receipts": "receipt_id,po_line_id,gate_date,grn_date,qty",
    "quality_checks": "receipt_id,checked_at,qty_passed,qty_rejected,checked_by",
    "inventory_snapshots": "snapshot_date,rm_code,so_id,qty_usable",
    "customers": "customer_id,name,segment",
    "vendors": "vendor_id,name,country,lane",
    "people": "person_id,name,department,role",
}


def _df(name, rows):
    cols = COLS[name].split(",")
    return pd.DataFrame([[("" if v is None else str(v)) for v in r] for r in rows], columns=cols, dtype=str)


def world(r2_stock=40, r1_stock=20, lead=5, n_hist=20, open_po=None, plan=None, actuals=(), extra_so=(), bom_status="approved",
          extra_receipts=(), extra_qc=()):
    d = pd.Timestamp("2026-09-01")
    so = [["S1", "C1", "2026-09-01 10:00", "2026-12-31", "P03", "confirmed"],
          ["H1", "C1", "2026-08-01 10:00", "2026-10-31", "P03", "confirmed"], *extra_so]
    sol = [["S1-L1", "S1", "F1", 100, 1000.0], ["H1-L1", "H1", "F1", 10, 1000.0]]
    plan = plan or [["PL-1", "2026-12 final", "final", "2026-12-20", "S1", "F1", 10],
                    ["PL-2", "2026-12 final", "final", "2026-12-22", "S1", "F1", 10]]
    po, pol, rc, qc = [], [], [], []
    for i in range(n_hist):
        pid, lid, gid = f"PO-{i+1}", f"PO-{i+1}-1", f"GRN-{i+1:05d}"
        grn = d + pd.Timedelta(days=lead)
        po.append([pid, "V1", "P08", "H1", "2026-09-01 09:00", "2026-09-01 10:00", "INR", "approved"])
        pol.append([lid, pid, "R2", 10, 5.0, "2026-09-03", 10])
        rc.append([gid, lid, grn.date(), grn.date(), 10])
        qc.append([gid, f"{(grn + pd.Timedelta(days=1)).date()} 10:00", 10, 0, "P14"])
    for op in (open_po if isinstance(open_po, list) else [open_po] if open_po else []):
        po.append(op["po"])
        pol.append(op["line"])
    rc += list(extra_receipts)
    qc += list(extra_qc)
    inv = [["2026-12-15", "R1", "S1", r1_stock], ["2026-12-15", "R2", "S1", r2_stock], ["2026-12-15", "R9", None, 1000]]
    raw = {
        "sales_orders": _df("sales_orders", so),
        "sales_order_lines": _df("sales_order_lines", sol),
        "production_plan": _df("production_plan", plan),
        "production_actuals": _df("production_actuals", list(actuals)),
        "products": _df("products", [["F1", "Product one", "FG", "Chimney", "pcs"], ["R1", "Part one", "RM", "x", "pcs"],
                                     ["R2", "Part two", "RM", "x", "pcs"], ["R9", "Screw", "RM", "x", "pcs"]]),
        "bom": _df("bom", [["F1", "R1", 1, 1, bom_status], ["F1", "R2", 2, 1, bom_status], ["F1", "R9", 1, 1, bom_status]]),
        "purchase_orders": _df("purchase_orders", po),
        "purchase_order_lines": _df("purchase_order_lines", pol),
        "receipts": _df("receipts", rc),
        "quality_checks": _df("quality_checks", qc),
        "inventory_snapshots": _df("inventory_snapshots", inv),
        "customers": _df("customers", [["C1", "Cust one", "Retail"]]),
        "vendors": _df("vendors", [["V1", "Vendor one", "India", "Domestic"]]),
        "people": _df("people", [["P07", "Purchase Head", "Procurement", "Purchase head"],
                                 ["P08", "Buyer One", "Procurement", "Buyer"],
                                 ["P11", "NPD Head", "NPD", "NPD head"], ["P14", "QC Person", "Quality", "IQC inspector"]]),
    }
    return prepare(raw)


def open_r2_po(approved="2026-12-10 10:00", qty=20):
    return {"po": ["PO-OPEN", "V1", "P08", "S1", "2026-12-09 10:00", approved, "INR", "approved" if approved else "draft"],
            "line": ["PO-OPEN-1", "PO-OPEN", "R2", qty, 5.0, "2026-12-12", 0]}


def open_po_for(part, po_id, qty, approved=None, created="2026-12-09 10:00"):
    """An open PO for order S1 from supplier V1 (unapproved unless `approved` is given)."""
    return {"po": [po_id, "V1", "P08", "S1", created, approved, "INR", "approved" if approved else "draft"],
            "line": [f"{po_id}-1", po_id, part, qty, 5.0, "2026-12-12", 0]}
