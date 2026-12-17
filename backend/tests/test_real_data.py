"""Checks on the real data pack (skipped if data/ is not present, since data is not in git)."""
import os

import numpy as np
import pandas as pd
import pytest

from app.engine.allocate import unallocated_builds
from app.engine.asof import known_at
from app.engine.loader import load
from app.engine.score import rollup, score
from app.engine.stock import SHARED, stock_at

DATA = os.environ.get("DATA_DIR", os.path.join(os.path.dirname(__file__), "..", "..", "data", "tables"))
pytestmark = pytest.mark.skipif(not os.path.exists(DATA), reason="data pack not present")


@pytest.fixture(scope="module")
def tables():
    return load(DATA)


def test_every_build_matches_a_plan_line(tables):
    assert unallocated_builds(tables.plan, tables.actuals) == 0


def test_roll_forward_reproduces_the_real_2_nov_snapshot(tables):
    """Our 1-Nov method (26 Oct snapshot + movements) rolled to 2 Nov must equal the real 2 Nov snapshot
    for order-specific parts. Known exception: SO-154 RM-TCH-0001 (stock appears with no receipt)."""
    k = known_at(tables, "2026-11-02")
    k.inv = k.inv[k.inv.snapshot_date < "2026-11-02"]          # hide the real 2 Nov snapshot
    est = stock_at(k, "2026-11-02")
    real = tables.inv[(tables.inv.snapshot_date == "2026-11-02") & tables.inv.so_id.notna()]
    real = {(r.so_id, r.rm_code): r.qty_usable for r in real.itertuples()}
    keys = {kk for kk in set(real) | {x for x in est.qty if x[0] != SHARED}} - {("SO-154", "RM-TCH-0001")}
    keys = {kk for kk in keys if kk[1] not in est.estimated_parts}
    bad = [kk for kk in keys if abs(est.qty.get(kk, 0) - real.get(kk, 0)) > 1e-6]
    assert bad == []


def _poison(t, as_of):
    """Corrupt everything dated on/after as_of, plus the current-state qty_received column."""
    a = pd.Timestamp(as_of)
    p = t.copy()
    p.receipts.loc[p.receipts.grn_date >= a, "qty"] *= 100
    p.qc.loc[p.qc.checked_at >= a, "qty_passed"] = 0
    p.actuals.loc[p.actuals.build_date >= a, "built_qty"] *= 7
    p.po.loc[p.po.approved_at >= a, "approved_at"] = a + pd.Timedelta(days=1)
    p.pol["qty_received"] = 0
    late_pos = p.po.loc[p.po.created_at >= a, "po_id"]
    p.pol.loc[p.pol.po_id.isin(late_pos), "qty"] *= 50
    p.inv.loc[p.inv.snapshot_date > a, "qty_usable"] = 0
    # widened (#37): orders created later, their lines and prices, and plans for later months
    late_so = p.so.loc[p.so.created_at >= a, "so_id"]
    p.sol.loc[p.sol.so_id.isin(late_so), "unit_price"] *= 100
    p.sol.loc[p.sol.so_id.isin(late_so), "qty"] *= 3
    p.so.loc[p.so.so_id.isin(late_so), "status"] = "cancelled"
    later = p.plan.build_date > (a + pd.offsets.MonthEnd(0))   # months AFTER the scored month
    p.plan.loc[later, "planned_qty"] *= 10
    p.plan.loc[later & p.plan.unit_price.notna(), "unit_price"] *= 100
    return p


def test_no_leakage_into_the_1_nov_backtest(tables):
    """If anything dated after 1 Nov reached the maths, corrupting it would change the result."""
    a = score(tables, "2026-11-01", "2026-11", n=200)
    b = score(_poison(tables, "2026-11-01"), "2026-11-01", "2026-11", n=200)
    assert a["headline"]["score_month"] == b["headline"]["score_month"]
    assert a["headline"]["score_date"] == b["headline"]["score_date"]
    assert list(a["chase"].key.head(20)) == list(b["chase"].key.head(20))
    la = a["lines"].set_index("plan_line_id")[["exp_units_month", "exp_units_date", "planned_value"]]
    lb = b["lines"].set_index("plan_line_id")[["exp_units_month", "exp_units_date", "planned_value"]]
    pd.testing.assert_frame_equal(la, lb)                  # every line, not just the total
    assert a["exec"].months_used == ["2026-10"]


def test_leakage_test_would_catch_a_leak(tables):
    """Guard against a test that cannot fail: with the future NOT filtered out, poisoning must change the result."""
    import app.engine.run as run_mod
    real = run_mod.known_at
    run_mod.known_at = lambda t, a: t.copy()               # switch the gate off
    try:
        a = score(tables, "2026-11-01", "2026-11", n=100)
        b = score(_poison(tables, "2026-11-01"), "2026-11-01", "2026-11", n=100)
    finally:
        run_mod.known_at = real
    assert a["headline"]["score_month"] != b["headline"]["score_month"]


def test_december_totals_add_up(tables):
    res = score(tables, "2026-12-15", "2026-12", n=200)
    L, h = res["lines"], res["headline"]
    for by in (["build_date"], ["so_id"], ["fg_code"]):
        r = rollup(L, by)
        assert r.exp_value_month.sum() == pytest.approx(h["exp_value_month"])
        assert r.exp_units_date.sum() == pytest.approx(h["exp_units_date"])
    assert 0 <= h["score_date"] <= h["score_month"] <= 1
    # cancelled SO-113 is out of the denominator; SO-128 CH-60-BB is in with an estimated price
    assert "SO-113" not in set(L.so_id)
    est = L[(L.so_id == "SO-128") & (L.fg_code == "CH-60-BB")]
    assert len(est) == 4 and est.price_estimated.all() and est.unit_price.notna().all()


def test_december_value_at_risk_adds_up(tables):
    res = score(tables, "2026-12-15", "2026-12", n=200)
    h, L = res["headline"], res["lines"]
    assert h["value_at_risk_month"] == pytest.approx(h["value_at_risk_parts"] + h["value_at_risk_execution"], rel=1e-9)
    assert sum(res["blame"].values()) == pytest.approx(h["value_at_risk_parts"], rel=1e-9)
    assert (L.exp_units_date <= L.exp_units_month + 1e-9).all()


@pytest.mark.parametrize("month", ["2026-10", "2026-11"])
def test_finished_month_scores_exactly_what_was_built(tables, month):
    """A month that is over must show the actual result (bug found in step 4: today's stock counted as in time)."""
    from app.engine.backtest import outcomes
    res = score(tables, "2026-12-15", month, n=100)
    o = outcomes(tables, month)
    actual = (o.built_in_month * o.unit_price).sum() / (o.planned_qty * o.unit_price).sum()
    h = res["headline"]
    assert h["final"] is True
    assert h["score_month"] == pytest.approx(actual, abs=1e-12)
    assert h["value_at_risk_month"] == pytest.approx(h["value_not_built"], rel=1e-9)
    assert res["chase"].empty                      # nothing left to chase for a month that is over
