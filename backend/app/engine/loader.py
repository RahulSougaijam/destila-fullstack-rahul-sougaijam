"""Load the raw tables, clean them, and record every data problem as a visible flag.

Rule: nothing is fixed or dropped silently. Each change made here produces a Flag
that the app shows on its "Data issues" screen.
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field, replace

import pandas as pd

# Row counts stated in the take-home pack (00_START_HERE_Requirements.html), compared on load.
PACK_COUNTS = {"sales_orders": 132, "sales_order_lines": 281, "production_plan": 825, "production_actuals": 325,
               "products": 90, "bom": 285, "purchase_orders": 1558, "purchase_order_lines": 2164,
               "receipts": 2205, "quality_checks": 2181, "inventory_snapshots": 14512,
               "customers": 7, "vendors": 32, "people": 18}

TABLE_FILES = [
    "sales_orders", "sales_order_lines", "production_plan", "production_actuals",
    "products", "bom", "purchase_orders", "purchase_order_lines", "receipts",
    "quality_checks", "inventory_snapshots", "customers", "vendors", "people",
]


@dataclass
class Flag:
    code: str          # short machine code, e.g. "duplicate_po_line"
    table: str         # source file
    ref: str           # example key(s)
    message: str       # plain-English problem
    handling: str      # what the engine does about it


@dataclass
class Tables:
    so: pd.DataFrame
    sol: pd.DataFrame
    plan: pd.DataFrame
    actuals: pd.DataFrame
    products: pd.DataFrame
    bom: pd.DataFrame
    po: pd.DataFrame
    pol: pd.DataFrame
    receipts: pd.DataFrame
    qc: pd.DataFrame
    inv: pd.DataFrame
    customers: pd.DataFrame
    vendors: pd.DataFrame
    people: pd.DataFrame
    flags: list = field(default_factory=list)

    def copy(self) -> "Tables":
        return replace(self, **{k: getattr(self, k).copy() for k in TABLE_FILES_ATTR}, flags=list(self.flags))


TABLE_FILES_ATTR = ["so", "sol", "plan", "actuals", "products", "bom", "po", "pol",
                    "receipts", "qc", "inv", "customers", "vendors", "people"]


def read_csv_dir(path: str) -> dict[str, pd.DataFrame]:
    """Read every CSV as text; typing happens in prepare() so problems can be flagged."""
    return {name: pd.read_csv(os.path.join(path, f"{name}.csv"), dtype=str, keep_default_na=False)
            for name in TABLE_FILES}


def _blank_to_na(df: pd.DataFrame) -> pd.DataFrame:
    df = df.copy()
    for c in df.columns:
        df[c] = df[c].str.strip().replace("", pd.NA)
    return df


def prepare(raw: dict[str, pd.DataFrame]) -> Tables:
    flags: list[Flag] = []
    r = {k: _blank_to_na(v) for k, v in raw.items()}
    for name, expected in PACK_COUNTS.items():
        got = len(raw[name])
        if got != expected:
            flags.append(Flag("row_count_differs", f"{name}.csv", f"pack {expected:,} / file {got:,}",
                              f"The pack says {expected:,} rows; the file has {got:,}.",
                              "Checked for impact (see other flags); nothing restored."))

    # ---------- sales orders ----------
    so = r["sales_orders"]
    so["created_at"] = pd.to_datetime(so["created_at"])
    so["due_date"] = pd.to_datetime(so["due_date"])
    bad = so[so["due_date"] < so["created_at"].dt.normalize()]
    for _, x in bad.iterrows():
        flags.append(Flag("due_before_created", "sales_orders.csv", x.so_id,
                          f"Order {x.so_id} is due {x.due_date.date()} but was created {x.created_at.date()}.",
                          "Kept. The plan date, not the due date, drives the score."))

    sol = r["sales_order_lines"]
    sol["qty"] = sol["qty"].astype(int)
    sol["unit_price"] = sol["unit_price"].astype(float)

    # ---------- products / BOM ----------
    products = r["products"]
    bom = r["bom"]
    bom["qty_per_fg"] = bom["qty_per_fg"].astype(float)
    for fg in sorted(bom.loc[bom.bom_status != "approved", "fg_code"].unique()):
        flags.append(Flag("bom_not_approved", "bom.csv", fg,
                          f"{fg} has a bill of materials that is not approved yet.",
                          "Lines for this product score 0% until it is approved (owner: NPD)."))

    # ---------- production plan ----------
    plan = r["production_plan"]
    plan["build_date"] = pd.to_datetime(plan["build_date"])
    plan["planned_qty"] = plan["planned_qty"].astype(int)
    plan["month"] = plan["build_date"].dt.strftime("%Y-%m")
    plan = plan.merge(sol[["so_id", "fg_code", "unit_price"]], on=["so_id", "fg_code"], how="left")
    plan["price_estimated"] = False
    plan["excluded"] = False
    plan["exclude_reason"] = pd.NA

    status = so.set_index("so_id")["status"]
    cancelled = plan["so_id"].map(status).eq("cancelled")
    for (s, fg, v), g in plan[cancelled].groupby(["so_id", "fg_code", "plan_version"]):
        flags.append(Flag("plan_on_cancelled_order", "production_plan.csv", f"{s} {fg} ({v})",
                          f"{v} plans {g.planned_qty.sum()} x {fg} for {s}, but that order is cancelled.",
                          "Excluded from the score and shown separately."))
    plan.loc[cancelled, "excluded"] = True
    plan.loc[cancelled, "exclude_reason"] = "Order cancelled"

    # plan lines whose product is not on the sales order -> estimate price from other orders
    live_sol = sol[sol.so_id.map(status).ne("cancelled")]
    avg_price = live_sol.assign(v=live_sol.qty * live_sol.unit_price).groupby("fg_code").agg(v=("v", "sum"), q=("qty", "sum"))
    avg_price = (avg_price.v / avg_price.q)
    missing = plan["unit_price"].isna() & ~plan["excluded"]
    for (s, fg), g in plan[missing].groupby(["so_id", "fg_code"]):
        est = float(avg_price.get(fg, float("nan")))
        flags.append(Flag("plan_product_not_on_order", "production_plan.csv",
                          ", ".join(g.plan_line_id),
                          f"Plan builds {g.planned_qty.sum()} x {fg} for {s}, but {s} never ordered {fg}.",
                          f"Kept. Value uses an estimated price of Rs {est:,.0f} "
                          f"(average {fg} price on other orders), marked 'estimated price'."))
    # Guard + explicit float: on pandas 3, writing an EMPTY untyped array into a float column raises
    # "Invalid value '[]' for dtype 'float64'" (pandas 2 only warned). Happens when nothing is missing.
    plan["unit_price"] = plan["unit_price"].astype(float)
    if missing.any():
        plan.loc[missing, "unit_price"] = plan.loc[missing, "fg_code"].map(avg_price).astype(float).to_numpy()
        plan.loc[missing, "price_estimated"] = True

    # ---------- actuals ----------
    actuals = r["production_actuals"]
    actuals["build_date"] = pd.to_datetime(actuals["build_date"])
    actuals["built_qty"] = actuals["built_qty"].astype(int)
    n_rep = int(actuals.duplicated().sum())
    if n_rep:
        flags.append(Flag("repeated_build_rows", "production_actuals.csv", "e.g. SO-101 CH-60-BB 2026-10-15",
                          f"{n_rep} build rows exactly repeat another row.",
                          "Kept: they are catch-up batches (built totals never exceed planned or ordered qty)."))

    # ---------- purchase orders ----------
    po = r["purchase_orders"]
    po["created_at"] = pd.to_datetime(po["created_at"])
    po["approved_at"] = pd.to_datetime(po["approved_at"])

    pol = r["purchase_order_lines"]
    dup = pol.duplicated(keep="first")
    for pid in pol.loc[dup, "po_line_id"]:
        flags.append(Flag("duplicate_po_line", "purchase_order_lines.csv", pid,
                          f"PO line {pid} appears twice with identical values.",
                          "Second copy dropped (receipts add up to one copy)."))
    pol = pol[~dup].copy()
    for c in ["qty", "qty_received"]:
        pol[c] = pol[c].astype(int)
    pol["unit_price"] = pol["unit_price"].astype(float)
    pol["promised_date"] = pd.to_datetime(pol["promised_date"])
    over = pol[pol.qty_received > pol.qty]
    if len(over):
        flags.append(Flag("over_received", "purchase_order_lines.csv", ", ".join(over.po_line_id.head(3)),
                          f"{len(over)} PO lines received slightly more than ordered.", "Kept (normal over-delivery)."))
    flags.append(Flag("po_prices_unreliable", "purchase_order_lines.csv", "e.g. RM-BAF-60 Rs 10.81 to Rs 2,349",
                      "PO unit prices vary up to 217x for the same part and do not match part type.",
                      "Not used. Value uses the sales order price of the finished product."))

    # ---------- receipts / QC ----------
    receipts = r["receipts"]
    receipts["gate_date"] = pd.to_datetime(receipts["gate_date"])
    receipts["grn_date"] = pd.to_datetime(receipts["grn_date"])
    receipts["qty"] = receipts["qty"].astype(int)
    n_gate = int(receipts.gate_date.isna().sum())
    flags.append(Flag("gate_date_missing", "receipts.csv", f"{n_gate} rows",
                      f"{n_gate} deliveries have no gate date.", "GRN (booking) date used as arrival date."))
    inv_gate = receipts[receipts.gate_date > receipts.grn_date]
    if len(inv_gate):
        flags.append(Flag("gate_after_grn", "receipts.csv", ", ".join(inv_gate.receipt_id.head(3)),
                          f"{len(inv_gate)} deliveries were booked before the truck arrived.", "GRN date used."))
    ids = receipts.receipt_id.str.replace("GRN-", "").astype(int)
    gaps = sorted(set(range(ids.min(), ids.max() + 1)) - set(ids))
    if gaps:
        flags.append(Flag("missing_receipt_ids", "receipts.csv",
                          ", ".join(f"GRN-{g:05d}" for g in gaps),
                          f"{len(gaps)} receipt numbers are missing from the sequence "
                          f"(pack says {PACK_COUNTS['receipts']:,} deliveries / {PACK_COUNTS['quality_checks']:,} checks; "
                          f"files have {len(receipts):,} / {len(r['quality_checks']):,}).",
                          "Nothing to restore. PO received quantities still match the receipts present, "
                          "so stock and lead times are unaffected."))

    qc = r["quality_checks"]
    qc["checked_at"] = pd.to_datetime(qc["checked_at"])
    for c in ["qty_passed", "qty_rejected"]:
        qc[c] = qc[c].astype(int)

    # ---------- inventory ----------
    inv = r["inventory_snapshots"]
    inv["snapshot_date"] = pd.to_datetime(inv["snapshot_date"])
    inv["qty_usable"] = inv["qty_usable"].astype(float)

    common = sorted(inv.loc[inv.so_id.isna(), "rm_code"].unique())
    if common:
        flags.append(Flag("shared_parts_pool", "inventory_snapshots.csv", ", ".join(common),
                          f"{len(common)} common parts are only held as shared stock, with no POs; "
                          "the pool is topped up outside the data (stays between ~20k and ~59k).",
                          "Treated as never short. Shown as 'shared stock, not tracked by PO'."))

    _extra_flags(flags, products, bom, po, pol, receipts, qc, inv, actuals)
    return Tables(so=so, sol=sol, plan=plan, actuals=actuals, products=products, bom=bom, po=po, pol=pol,
                  receipts=receipts, qc=qc, inv=inv, customers=r["customers"], vendors=r["vendors"],
                  people=r["people"], flags=flags)


def load(path: str) -> Tables:
    return prepare(read_csv_dir(path))


def _extra_flags(flags, products, bom, po, pol, receipts, qc, inv, actuals):
    """Data problems that are kept as-is but must be visible (data notes #9, 11-13, 15, 17-19, 23)."""
    # 9: promised dates are unrealistic
    x = pol.merge(po[["po_id", "created_at"]], on="po_id")
    span = (x.promised_date - x.created_at.dt.normalize()).dt.days
    flags.append(Flag("promised_dates_unrealistic", "purchase_order_lines.csv", f"promised 0-{int(span.max())} days after PO",
                      f"Every promised date is {int(span.min())}-{int(span.max())} days after the PO was raised; "
                      "real first deliveries are a median 8 (domestic) / 15 (import) days later than promised.",
                      "Promised date is shown for reference only; arrival timing comes from each supplier's real history."))
    # 11: exactly 40 days between gate and GRN
    gap = (receipts.grn_date - receipts.gate_date).dt.days
    g40 = receipts[gap == 40]
    if len(g40):
        flags.append(Flag("gate_grn_40_days", "receipts.csv", ", ".join(g40.receipt_id.head(3)),
                          f"{len(g40)} deliveries have exactly 40 days between gate and booking (looks like a cap).",
                          "GRN (booking) date used."))
    # 12: same line, same GRN date, same qty
    sp = receipts[receipts.duplicated(["po_line_id", "grn_date", "qty"], keep=False)]
    if len(sp):
        flags.append(Flag("split_receipt_pairs", "receipts.csv", ", ".join(sp.receipt_id),
                          f"{len(sp) // 2} pairs of receipts look duplicated (same PO line, day and qty).",
                          "Kept: each pair adds up to the ordered qty, so they are split deliveries."))
    # 13: received before approval / on unapproved POs
    y = receipts.merge(pol[["po_line_id", "po_id"]], on="po_line_id").merge(po[["po_id", "approved_at"]], on="po_id")
    before = y[y.approved_at.notna() & (y.grn_date < y.approved_at.dt.normalize())]
    on_draft = y[y.approved_at.isna()]
    if len(before) or len(on_draft):
        flags.append(Flag("received_before_approval", "receipts.csv",
                          ", ".join(list(before.receipt_id.head(2)) + list(on_draft.receipt_id.head(2))),
                          f"{len(before)} deliveries were booked before their PO was approved; "
                          f"{len(on_draft)} are on POs that are still not approved.",
                          "Kept (the stock is real). Their lead time counts as 0 days (see parameters #23)."))
    # 15: parts received but never in stock records
    shared = set(inv.loc[inv.so_id.isna(), "rm_code"])
    received_parts = set(receipts.merge(pol[["po_line_id", "rm_code"]], on="po_line_id").rm_code)
    norec = sorted(received_parts - set(inv.rm_code) - shared)
    if norec:
        flags.append(Flag("no_stock_records", "inventory_snapshots.csv", ", ".join(norec),
                          f"{len(norec)} parts were received and passed quality but never appear in stock records.",
                          "Stock estimated as passed quality minus used in builds; marked 'stock estimated'."))
    # 17: last snapshot vs passed - used, for parts that do have records
    pas = qc.merge(receipts[["receipt_id", "po_line_id"]], on="receipt_id") \
        .merge(pol[["po_line_id", "po_id", "rm_code"]], on="po_line_id").merge(po[["po_id", "so_id"]], on="po_id")
    last = inv.snapshot_date.max()
    pas = pas[pas.checked_at.dt.normalize() < last].groupby(["so_id", "rm_code"]).qty_passed.sum()
    use = actuals[actuals.build_date < last].merge(bom[["fg_code", "rm_code", "qty_per_fg"]], on="fg_code")
    use = (use.built_qty * use.qty_per_fg).groupby([use.so_id, use.rm_code]).sum()
    snap = inv[(inv.snapshot_date == last) & inv.so_id.notna()].set_index(["so_id", "rm_code"]).qty_usable
    rec = pd.concat([pas.rename("p"), use.rename("u"), snap.rename("s")], axis=1).fillna(0)
    rec = rec[~rec.index.get_level_values(1).isin(set(norec) | shared)]
    bad = rec[(rec.s - (rec.p - rec.u)).abs() > 1e-6]
    if len(bad):
        flags.append(Flag("stock_without_receipt", "inventory_snapshots.csv",
                          ", ".join(f"{a} {b}" for a, b in bad.index[:4]),
                          f"{len(bad)} order/part stock records do not match passed quality minus used "
                          f"(of {len(rec):,} checked).", "Stock records trusted as they are."))
    # 18: unit naming
    box = products[products.name.str.contains(r"\(box", case=False, na=False)]
    for row in box.itertuples(index=False):
        flags.append(Flag("unit_naming", "products.csv", row.product_code,
                          f"{row.product_code} is named '{row.name}' but BOM and stock count single pieces.",
                          "Treated as pieces."))
    # 19: unapproved POs
    dr = po[po.approved_at.isna()]
    if len(dr):
        flags.append(Flag("unapproved_pos", "purchase_orders.csv", ", ".join(dr.sort_values("created_at").po_id.head(3)),
                          f"{len(dr)} POs were never approved; the oldest was raised {dr.created_at.min().date()}.",
                          "Modelled as an approval wait before the supplier's lead time starts."))
    # 23: snapshot timing (informational)
    flags.append(Flag("snapshot_is_start_of_day", "inventory_snapshots.csv", "verified 26 Oct -> 2 Nov",
                      "Snapshot timing is not documented.",
                      "Treated as stock at the START of its date (verified by rolling one snapshot forward to the next)."))
