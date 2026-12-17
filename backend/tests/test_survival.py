import numpy as np
import pytest

from app.engine.config import INF_DAY
from app.engine.survival import conditional_pmf, km_fit, pick_model, sample_conditional


def test_km_without_open_items_is_plain_empirical():
    km = km_fit([1, 2, 3, 4], [True] * 4, horizon=10)
    # S[t] = P(duration > t)
    assert km.S[:5] == pytest.approx([1.0, 0.75, 0.5, 0.25, 0.0])


def test_km_counts_open_items_as_at_least_that_long():
    # textbook case: 1, 2(open), 2, 3
    km = km_fit([1, 2, 2, 3], [True, False, True, True], horizon=10)
    # t=1: 4 at risk, 1 done -> 0.75 ; t=2: 3 at risk, 1 done -> 0.5 ; t=3: 1 at risk, 1 done -> 0
    assert km.S[1] == pytest.approx(0.75)
    assert km.S[2] == pytest.approx(0.5)
    assert km.S[3] == pytest.approx(0.0)


def test_conditional_on_age_only_uses_longer_history():
    km = km_fit(list(range(10)), [True] * 10, horizon=20)      # uniform 0..9
    vals, probs = conditional_pmf(km, 5)
    got = dict(zip(vals, probs))
    for t in range(5, 10):
        assert got[t] == pytest.approx(0.2)                    # "already 5 days old" -> uniform over 5..9
    assert got[INF_DAY] == pytest.approx(0.0)


def test_open_items_beyond_history_become_never_mass():
    km = km_fit([2, 2, 30], [True, True, False], horizon=40)   # one PO open 30 days, never completed
    vals, probs = conditional_pmf(km, 0)
    got = dict(zip(vals, probs))
    assert got[2] == pytest.approx(2 / 3)
    assert got[INF_DAY] == pytest.approx(1 / 3)


def test_age_older_than_everything_has_no_answer():
    km = km_fit([1, 2, 3], [True] * 3, horizon=10)
    assert conditional_pmf(km, 5) is None


def test_fallback_to_lane_when_supplier_history_is_thin():
    thin = km_fit([3] * 5, [True] * 5)          # 5 lines < MIN_AT_RISK
    lane = km_fit([4] * 30, [True] * 30)
    level, km = pick_model([("supplier", thin), ("lane", lane)], age=0)
    assert level == "lane" and km is lane


def test_fallback_when_supplier_has_no_history_at_this_age():
    sup = km_fit([3] * 40, [True] * 40)          # plenty of lines, but none older than 3 days
    lane = km_fit(list(range(60)), [True] * 60)
    level, _ = pick_model([("supplier", sup), ("lane", lane)], age=10)
    assert level == "lane"


def test_no_history_at_all_gives_none():
    km = km_fit([1] * 40, [True] * 40)
    assert pick_model([("all", km)], age=50) == (None, None)


def test_sampling_matches_distribution():
    km = km_fit([2] * 50 + [6] * 50, [True] * 100)
    s = sample_conditional(km, 0, 20000, np.random.default_rng(0))
    assert (s == 2).mean() == pytest.approx(0.5, abs=0.02)
    s = sample_conditional(km, 3, 1000, np.random.default_rng(0))
    assert (s == 6).all()


def test_stale_rule_learns_only_from_before_the_as_of_date():
    # 40 quick deliveries (3 days) make "past every lead time" start around day 4. Four slow waits
    # (approved 1 Jan) are still open well past that; two deliver on day 40, two never do.
    # A fifth delivers only AFTER the as-of date, which must count as "still open", not as delivered.
    import pandas as pd
    from app.engine.models import learn_stale
    from app.engine.survival import km_fit  # noqa: F401
    quick_s = pd.Series(pd.date_range("2026-01-01", periods=40, freq="D"))
    quick_e = quick_s + pd.Timedelta(days=3)
    slow_s = pd.Series(pd.to_datetime(["2026-01-01"] * 5))
    slow_e = pd.Series(pd.to_datetime(["2026-02-10", "2026-02-10", None, None, "2026-04-01"]))
    as_of = pd.Timestamp("2026-03-01")
    km, n = learn_stale(pd.concat([quick_s, slow_s], ignore_index=True), pd.concat([quick_e, slow_e], ignore_index=True),
                        as_of, lambda k, age: k.usable_at(age))
    assert n == 5                                   # the five slow waits, each counted once
    assert int(km.events.sum()) == 2                # the 1 Apr delivery is after the as-of date: still open
