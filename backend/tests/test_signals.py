"""Early-warning signals: they only use data known on the as-of date, and they count open lines fairly."""
import os

import pandas as pd
import pytest

from app import signals
from app.engine.loader import load

DATA = os.environ.get("DATA_DIR", os.path.join(os.path.dirname(__file__), "..", "..", "data", "tables"))
pytestmark = pytest.mark.skipif(not os.path.exists(DATA), reason="data pack not present")


@pytest.fixture(scope="module")
def tables():
    return load(DATA)


def test_slowing_ignores_everything_after_the_as_of_date(tables):
    as_of = pd.Timestamp("2026-12-01")
    before = signals.supplier_slowing(tables, "2026-12-01")
    t = tables
    saved = (t.po.copy(), t.receipts.copy())
    try:
        # POs raised after the as-of date, back-dated approvals and instant deliveries: seen, they would
        # make every supplier look fast in the recent window
        later = t.po.created_at >= as_of
        t.po.loc[later, "approved_at"] = as_of - pd.Timedelta(days=30)
        lines = t.pol[t.pol.po_id.isin(t.po[later].po_id)].po_line_id
        t.receipts.loc[t.receipts.po_line_id.isin(lines), "grn_date"] = as_of - pd.Timedelta(days=29)
        assert signals.supplier_slowing(t, "2026-12-01") == before
    finally:
        t.po, t.receipts = saved


def test_slowing_flags_a_real_drop_and_counts_open_lines(tables):
    out = {x["supplier"]: x for x in signals.supplier_slowing(tables, "2026-12-15")}
    assert "Shree Ram Glass Processors" in out                     # 67% -> 27% delivered within 10 days
    x = out["Shree Ram Glass Processors"]
    assert x["older_share"] - x["recent_share"] >= signals.MIN_DROP
    assert x["recent_lines"] >= signals.MIN_RECENT                 # open lines are in the count, not dropped
