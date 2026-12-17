"""Hand-made scenarios with answers worked out on paper (see tests/factory.py for the world)."""
import numpy as np
import pandas as pd
import pytest

from app.engine.score import add_what_if, rollup, score
from tests.factory import open_r2_po, world

AS_OF = "2026-12-15"


def run(t, **kw):
    return score(t, AS_OF, "2026-12", **kw)


def test_all_parts_in_stock_scores_100():
    res = run(world(r2_stock=40))                # A and B need 20 x R2 each
    h = res["headline"]
    assert h["score_month"] == pytest.approx(1.0)
    assert h["score_date"] == pytest.approx(1.0)
    assert h["planned_value"] == pytest.approx(20 * 1000)
    assert res["chase"].empty


def test_stock_for_one_line_only_and_no_po_scores_50_and_asks_for_a_po():
    res = run(world(r2_stock=20))                # only line A (20 Dec) can be built
    h = res["headline"]
    assert h["score_month"] == pytest.approx(0.5)
    lines = res["lines"].set_index("plan_line_id")
    assert lines.loc["PL-1", "exp_units_month"] == pytest.approx(10)    # earlier date gets the stock
    assert lines.loc["PL-2", "exp_units_month"] == pytest.approx(0)
    assert lines.loc["PL-2", "main_blocker"] == "R2"
    top = res["chase"].iloc[0]
    assert top.kind == "no_po" and "Raise a PO for 20 Part two for S1" in top.action
    assert top.owner == "Purchase Head"
    assert top.value == pytest.approx(10 * 1000)                       # the whole of line B


def test_open_po_from_fast_supplier_arrives_in_time():
    # supplier always takes 5 days; PO approved 10 Dec (age 5) -> delivered 15 Dec, checked 16 Dec,
    # usable 17 Dec: before both 22 Dec and month end. Only doubt: the open PO itself is one
    # censored line in 21, leaving 1/21 "never" mass.
    res = run(world(r2_stock=20, lead=5, open_po=open_r2_po()))
    p = 20 / 21
    assert res["headline"]["score_month"] == pytest.approx(0.5 + 0.5 * p, abs=0.03)
    assert res["headline"]["score_date"] == pytest.approx(0.5 + 0.5 * p, abs=0.03)


def test_open_po_from_slow_supplier_misses_the_month():
    # supplier always takes 20 days -> delivered 30 Dec, checked 31 Dec, usable 1 Jan: too late
    res = run(world(r2_stock=20, lead=20, open_po=open_r2_po()))
    assert res["headline"]["score_month"] == pytest.approx(0.5)
    top = res["chase"].iloc[0]
    assert top.kind == "with_supplier" and top.po_id == "PO-OPEN" and top.owner == "Buyer One"
    assert top.p_in_time == pytest.approx(0.0)


def test_what_if_part_arrives_tomorrow():
    t = world(r2_stock=20, lead=20, open_po=open_r2_po())
    res = run(t)
    c = add_what_if(res["run"], res["headline"], res["chase"], candidates=1)
    assert c.iloc[0].gain_pts == pytest.approx(50.0)           # line B becomes buildable


def test_backlog_takes_parts_first_but_is_not_in_december_score():
    plan = [["PL-N", "2026-11 final", "final", "2026-11-20", "S1", "F1", 10],
            ["PL-1", "2026-12 final", "final", "2026-12-20", "S1", "F1", 10],
            ["PL-2", "2026-12 final", "final", "2026-12-22", "S1", "F1", 10]]
    res = run(world(r2_stock=40, plan=plan))       # 40 x R2 = two lines' worth; November line goes first
    h = res["headline"]
    assert h["planned_units"] == 20                # denominator: December only
    assert h["score_month"] == pytest.approx(0.5)


def test_december_build_that_pays_november_backlog_does_not_count_for_december():
    plan = [["PL-N", "2026-11 final", "final", "2026-11-20", "S1", "F1", 10],
            ["PL-1", "2026-12 final", "final", "2026-12-20", "S1", "F1", 10],
            ["PL-2", "2026-12 final", "final", "2026-12-22", "S1", "F1", 10]]
    res = run(world(r2_stock=40, plan=plan, actuals=[["2026-12-01", "S1", "F1", 10]]))
    h = res["headline"]
    assert h["built_units_so_far_in_month"] == 0   # the 10 built on 1 Dec paid the November line
    assert h["score_month"] == pytest.approx(1.0)  # backlog cleared, stock now covers both lines


def test_unapproved_bom_scores_zero_and_goes_to_npd():
    res = run(world(r2_stock=40, bom_status="pending"))
    assert res["headline"]["score_month"] == pytest.approx(0.0)
    top = res["chase"].iloc[0]
    assert top.kind == "bom" and top.owner == "NPD Head"


def test_cancelled_order_is_left_out_of_the_denominator():
    plan = [["PL-1", "2026-12 final", "final", "2026-12-20", "S1", "F1", 10],
            ["PL-X", "2026-12 final", "final", "2026-12-21", "X1", "F1", 10]]
    t = world(r2_stock=40, plan=plan, extra_so=[["X1", "C1", "2026-09-02 10:00", "2026-12-31", "P03", "cancelled"]])
    res = run(t)
    assert res["headline"]["planned_units"] == 10
    assert any(f.code == "plan_on_cancelled_order" for f in t.flags)


def test_product_missing_from_order_gets_estimated_price():
    plan = [["PL-1", "2026-12 final", "final", "2026-12-20", "S1", "F1", 10],
            ["PL-E", "2026-12 final", "final", "2026-12-21", "H1", "F9", 10]]
    t = world(plan=plan)
    p = t.plan.set_index("plan_line_id")
    assert not p.loc["PL-1", "price_estimated"]
    # F9 is ordered nowhere -> no price to average; stays unknown (NaN) but flagged
    assert p.loc["PL-E", "price_estimated"]


def test_delivery_dated_after_as_of_changes_nothing():
    # slow supplier: without the future delivery, line B misses the month (score 0.5)
    base = run(world(r2_stock=20, lead=20, open_po=open_r2_po()))["headline"]["score_month"]
    # same world, plus the PO actually delivered and passed on 16 Dec (the future, as seen on 15 Dec)
    t = world(r2_stock=20, lead=20, open_po=open_r2_po(),
              extra_receipts=[["GRN-00098", "PO-OPEN-1", "2026-12-16", "2026-12-16", 20]],
              extra_qc=[["GRN-00098", "2026-12-16 12:00", 20, 0, "P14"]])
    res = run(t)
    assert "GRN-00098" not in set(res["run"].k.receipts.receipt_id)
    assert res["headline"]["score_month"] == base == pytest.approx(0.5)


def test_totals_add_up_at_every_level():
    res = run(world(r2_stock=20, lead=20, open_po=open_r2_po()))
    L, h = res["lines"], res["headline"]
    for by in (["build_date"], ["so_id"], ["fg_code"]):
        r = rollup(L, by)
        assert r.exp_value_month.sum() == pytest.approx(h["exp_value_month"])
        assert r.planned_value.sum() == pytest.approx(h["planned_value"])


def test_same_inputs_same_numbers():
    a = run(world(r2_stock=20, lead=5, open_po=open_r2_po()))["headline"]["score_month"]
    b = run(world(r2_stock=20, lead=5, open_po=open_r2_po()))["headline"]["score_month"]
    assert a == b


def test_value_at_risk_splits_exactly_into_parts_and_execution_and_chase_blame_adds_up():
    res = run(world(r2_stock=20, lead=20, open_po=open_r2_po()))
    h = res["headline"]
    assert h["value_at_risk_month"] == pytest.approx(h["value_at_risk_parts"] + h["value_at_risk_execution"])
    assert sum(res["blame"].values()) == pytest.approx(h["value_at_risk_parts"])


def test_on_time_never_exceeds_in_month_for_any_line():
    res = run(world(r2_stock=20, lead=5, open_po=open_r2_po()))
    L = res["lines"]
    assert (L.exp_units_date <= L.exp_units_month + 1e-9).all()


def test_approve_today_what_if_uses_normal_supplier_time():
    # Unapproved PO raised 9 Dec. Every past approval was same-day, so waiting 6 days is longer than
    # anything on record -> counted as not arriving (score 0.5, confidence "none").
    # What-if "approved today": supplier takes 5 days -> delivered 20 Dec, checked 21 Dec, usable 22 Dec
    # (day 7): in time for month end -> line B fully recoverable = +50 points.
    res = run(world(r2_stock=20, lead=5, open_po=open_r2_po(approved=None)))
    assert res["headline"]["score_month"] == pytest.approx(0.5)
    c = add_what_if(res["run"], res["headline"], res["chase"], candidates=5)
    top = c.iloc[0]
    assert top.kind == "awaiting_approval" and top.confidence_code == "none"
    assert "approved today" in top.what_if
    assert top.gain_pts == pytest.approx(50.0)
    src = [s for s in res["run"].sources if s.po_id == "PO-OPEN"]
    assert all(set(np.unique(s.alt)) == {7} for s in src)


# ---------------------------------------------------------------- decide-by dates
from app.engine.score import _overrides, chase_list, what_if
from tests.factory import open_po_for


@pytest.mark.parametrize("lead,expected", [(5, "2026-12-15"), (3, "2026-12-17")])
def test_decide_by_is_build_date_minus_supplier_time_if_done_today(lead, expected):
    # R2 stock (20) covers line A (20 Dec) only, so the PO is first needed for line B on 22 Dec.
    # Approved today, this supplier delivers after `lead` days, checked 1 day later, usable the next day:
    # lead 5 -> day 7 -> decide by 22 Dec - 7 = 15 Dec; lead 3 -> day 5 -> 17 Dec.
    res = run(world(r2_stock=20, lead=lead, open_po=open_r2_po(approved=None)))
    item = res["chase"][res["chase"].kind == "awaiting_approval"].iloc[0]
    assert str(item.need_date) == "2026-12-22"
    assert str(item.decide_by) == expected
    if expected == "2026-12-15":
        assert item.deadline == "Approve by 15 Dec or S1 slips"


def test_decide_by_in_the_past_says_what_happens_if_done_today():
    # lead 9: approved today -> usable day 11 (26 Dec), after the 22 Dec build; deadline was 11 Dec
    res = run(world(r2_stock=20, lead=9, open_po=open_r2_po(approved=None)))
    item = res["chase"][res["chase"].kind == "awaiting_approval"].iloc[0]
    assert str(item.decide_by) == "2026-12-11"
    assert item.deadline == "Was due 11 Dec; done today, likely in stores 26 Dec, after S1's 22 Dec build"


# ---------------------------------------------------------------- basket: gains overlap, recompute together
def test_basket_is_recomputed_together_not_added_up():
    # Line B (22 Dec, 10 units) is short of BOTH parts: R1 (stock covers line A only) and R2 (same).
    # Each part is on its own unapproved PO. Approving only one PO adds nothing (B still misses the other
    # part); approving both makes B buildable: +50 points. Adding the single gains would say +0.
    t = world(r2_stock=20, r1_stock=10, lead=5,
              open_po=[open_po_for("R2", "PO-A", 20), open_po_for("R1", "PO-B", 10)])
    res = run(t)
    r, head = res["run"], res["headline"]
    assert head["score_month"] == pytest.approx(0.5)
    ch = chase_list(r, res["blame"]).set_index("po_id")
    ov_a = _overrides(r, "awaiting_approval", ch.loc["PO-A", "sids"])
    ov_b = _overrides(r, "awaiting_approval", ch.loc["PO-B", "sids"])
    alone_a = what_if(r, head, ov_a)["delta_month"] * 100
    alone_b = what_if(r, head, ov_b)["delta_month"] * 100
    together = what_if(r, head, {**ov_a, **ov_b})["delta_month"] * 100
    assert alone_a == pytest.approx(0) and alone_b == pytest.approx(0)
    assert together == pytest.approx(50)
    assert together != pytest.approx(alone_a + alone_b)


@pytest.mark.parametrize("lead, cost", [(5, 0), (14, 10000)])
def test_what_waiting_costs_is_today_minus_tomorrow(lead, cost):
    # One unapproved PO for R2 on the 22 Dec line (Rs 10,000 at stake). With 5 days' supplier time,
    # approving tomorrow still lands in December: waiting a day costs nothing. With 14 days it only
    # just makes 31 Dec if approved today, so a day's wait loses the whole line.
    t = world(r2_stock=20, r1_stock=100, lead=lead, open_po=[open_po_for("R2", "PO-A", 20)])
    res = run(t)
    r, head = res["run"], res["headline"]
    ch = add_what_if(r, head, chase_list(r, res["blame"])).set_index("po_id")
    assert ch.loc["PO-A", "gain_value"] == pytest.approx(10000)
    assert ch.loc["PO-A", "wait_cost"] == pytest.approx(cost)
