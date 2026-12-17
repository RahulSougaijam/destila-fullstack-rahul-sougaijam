import pandas as pd
import pytest

from app.engine.allocate import allocate_builds
from app.engine.asof import known_at
from app.engine.stock import SHARED, stock_at
from tests.factory import world


def _plan():
    return pd.DataFrame({
        "plan_line_id": ["L1", "L2", "L3"], "so_id": ["S"] * 3, "fg_code": ["F"] * 3,
        "build_date": pd.to_datetime(["2026-10-03", "2026-10-05", "2026-11-02"]),
        "planned_qty": [100, 100, 100], "month": ["2026-10", "2026-10", "2026-11"], "excluded": [False] * 3})


def test_builds_pay_oldest_line_first_and_backlog_does_not_count_for_new_month():
    acts = pd.DataFrame({"build_date": pd.to_datetime(["2026-10-04", "2026-11-02"]),
                         "so_id": ["S", "S"], "fg_code": ["F", "F"], "built_qty": [150, 100]})
    a = allocate_builds(_plan(), acts).set_index("plan_line_id")
    # L1: 100 from 4 Oct (late vs 3 Oct, but in month)
    assert (a.loc["L1", "built"], a.loc["L1", "built_in_month"], a.loc["L1", "built_by_plan_date"]) == (100, 100, 0)
    # L2: 50 from 4 Oct (on time) + 50 from 2 Nov (backlog paid in November -> not in October)
    assert (a.loc["L2", "built"], a.loc["L2", "built_in_month"], a.loc["L2", "built_by_plan_date"]) == (100, 50, 50)
    # L3 (November): only the 50 left over count
    assert (a.loc["L3", "built"], a.loc["L3", "built_in_month"], a.loc["L3", "remaining"]) == (50, 50, 50)


def test_repeated_identical_build_rows_are_both_counted():
    acts = pd.DataFrame({"build_date": pd.to_datetime(["2026-10-05", "2026-10-05"]),
                         "so_id": ["S", "S"], "fg_code": ["F", "F"], "built_qty": [50, 50]})
    a = allocate_builds(_plan(), acts).set_index("plan_line_id")
    assert a.loc["L1", "built"] == 100


def test_excluded_line_takes_nothing():
    p = _plan()
    p.loc[0, "excluded"] = True
    acts = pd.DataFrame({"build_date": pd.to_datetime(["2026-10-04"]), "so_id": ["S"], "fg_code": ["F"], "built_qty": [100]})
    a = allocate_builds(p, acts).set_index("plan_line_id")
    assert a.loc["L1", "built"] == 0 and a.loc["L2", "built"] == 100


def test_stock_uses_snapshot_on_the_as_of_day():
    t = world(r2_stock=40)
    s = stock_at(known_at(t, "2026-12-15"), "2026-12-15")
    assert s.qty[("S1", "R2")] == 40 and s.qty[(SHARED, "R9")] == 1000


def test_stock_rolls_forward_from_earlier_snapshot():
    """Snapshot 15 Dec, as-of 18 Dec: +passes on 16-17 Dec, -parts used by builds on 16-17 Dec."""
    t = world(r2_stock=40, actuals=[["2026-12-16", "S1", "F1", 5]],
              extra_receipts=[["GRN-00099", "PO-1-1", "2026-12-16", "2026-12-16", 7]],
              extra_qc=[["GRN-00099", "2026-12-17 09:00", 6, 1, "P14"]])
    # receipt belongs to PO-1 for order H1, so S1 gets nothing from it
    s = stock_at(known_at(t, "2026-12-18"), "2026-12-18")
    assert s.qty[("S1", "R2")] == 40 - 5 * 2
    assert s.qty[("S1", "R1")] == 20 - 5
    assert s.qty[("H1", "R2")] == 6
    assert s.qty[(SHARED, "R9")] == 1000 - 5


def test_future_snapshot_is_ignored():
    t = world()
    s = stock_at(known_at(t, "2026-12-14"), "2026-12-14")
    assert s.snapshot_date is None


def test_parts_without_any_stock_record_are_rebuilt_from_receipts():
    # history order H1 received R2 but R2/H1 never appears in snapshots -> rebuilt: 20 lines x 10 passed
    t = world(n_hist=20)
    s = stock_at(known_at(t, "2026-12-15"), "2026-12-15")
    assert "R2" not in s.estimated_parts          # R2 has records (for S1) -> rolled forward, not rebuilt
    t.inv = t.inv[t.inv.rm_code != "R2"]
    s = stock_at(known_at(t, "2026-12-15"), "2026-12-15")
    assert "R2" in s.estimated_parts
    assert s.qty[("H1", "R2")] == pytest.approx(200)


def test_loader_handles_plan_with_no_missing_prices():
    """Regression: with no plan line missing a price, the loader used to write an EMPTY untyped array
    into the float price column, which pandas 3 rejects ("Invalid value '[]' for dtype 'float64')."""
    t = world()
    assert t.plan.unit_price.dtype == "float64"
    assert not t.plan.price_estimated.any()


def test_likely_day_when_exactly_half_never_arrive():
    # Regression: the plain median of [5 x250, never x250] is half of "never" and crashed date maths.
    import numpy as np
    from app.engine import config
    from app.store import likely_day
    assert likely_day(np.array([5] * 250 + [config.INF_DAY] * 250)) is None
    assert likely_day(np.array([5] * 251 + [config.INF_DAY] * 249)) == 5
    assert likely_day(np.array([3, 4, 5, 6])) == 5
