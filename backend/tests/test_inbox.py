"""Value Chain Inbox: money once per build, counts that add up, filters, search, 'call first'."""
import os

import pandas as pd
import pytest

from app import inbox

DATA = os.environ.get("DATA_DIR", os.path.join(os.path.dirname(__file__), "..", "..", "data", "tables"))


@pytest.fixture(scope="module")
def d():
    return inbox.prepare(pd.read_csv(inbox.path(DATA), dtype=str).fillna(""))


def test_money_is_counted_once_per_build_not_per_row(d):
    v = inbox.view(d, {})
    assert v["all"]["rows"] == 518 and v["all"]["builds"] == 99 and v["all"]["orders"] == 46
    assert v["all"]["value"] == pytest.approx(347_967_769)            # Rs 34.8 cr
    assert v["all"]["value_if_rows_added"] == pytest.approx(1_797_181_034)   # what adding rows would wrongly say
    assert v["all"]["no_value_builds"] == 1 and v["all"]["no_value_rows"] == 12


def test_counts_add_up(d):
    v = inbox.view(d, {})
    assert sum(s["rows"] for s in v["stages"]) == 518
    assert sum(o["rows"] for o in v["owners"]) == 518
    assert sum(c["value"] for c in v["customers"]) == pytest.approx(v["all"]["value"])   # customers don't overlap
    assert sum(t["value"] for t in v["tree"]) == pytest.approx(v["all"]["value"])
    assert [s["key"] for s in v["stages"]] == inbox.STAGES                    # brief's order
    sev = v["shown"]
    assert (sev["critical"], sev["warning"], sev["watch"]) == (90, 123, 305)


def test_tree_levels_add_up(d):
    for cust in inbox.view(d, {})["tree"]:
        assert cust["rows"] == sum(o["rows"] for o in cust["children"])
        assert cust["value"] == pytest.approx(sum(o["value"] for o in cust["children"]))
        for o in cust["children"]:
            assert o["rows"] == sum(b["rows"] for b in o["children"]) == sum(len(b["parts"]) for b in o["children"])
            assert o["value"] == pytest.approx(sum(b["value"] or 0 for b in o["children"]))


def test_filters_and_search_narrow_and_strips_keep_every_stage(d):
    v = inbox.view(d, {"owner": "Rohan Mehta"})
    assert v["shown"]["rows"] == 137
    assert len(v["stages"]) == 7                                       # empty stages still shown, with 0
    assert next(o for o in v["owners"] if o["key"] == "Manish Gupta")["rows"] == 123   # owner strip ignores its own filter
    s = inbox.view(d, {"q": "po-4785"})
    assert s["shown"]["rows"] >= 1 and all(p["po_id"] == "PO-4785" for t in s["tree"] for o in t["children"]
                                           for b in o["children"] for p in b["parts"])
    assert inbox.view(d, {"q": "nothing matches this"})["shown"]["rows"] == 0


def test_call_first_puts_most_critical_supplier_first(d):
    cf = inbox.view(d, {"owner": "Rohan Mehta"})["call_first"]
    assert cf[0]["vendor"] == "Sunrise Glass Works" and cf[0]["critical"] == 5
    keys = [(-x["critical"], -x["value"]) for x in cf]
    assert keys == sorted(keys)


def test_severity_follows_days_to_build(d):
    days = (pd.to_datetime(d.build_date) - pd.Timestamp("2026-12-15")).dt.days
    assert (d.severity[days <= 7] == "Critical").all()
    assert (d.severity[(days >= 8) & (days <= 21)] == "Warning").all()
    assert (d.severity[days >= 22] == "Watch").all()


def test_whole_view_is_valid_json_with_blanks_as_null(d):
    import json
    v = inbox.view(d, {})
    json.dumps(v, allow_nan=False)                 # a NaN anywhere would fail (blank supplier / PO once did)
    parts = [p for t in v["tree"] for o in t["children"] for b in o["children"] for p in b["parts"]]
    assert sum(p["vendor"] is None for p in parts) == 105
    assert sum(c["value"] for c in v["customers_all"]) == pytest.approx(v["all"]["value"])


def test_rolled_up_builds_are_marked_and_totals_unchanged(d):
    """The file puts each order and product's remaining quantity on its next build date: 80 of 99 builds cover
    more than one plan date (labelled "from <date> ... still to build"). Totals and severity stay as the file has them."""
    from app.engine.loader import load
    p = inbox.prepare(pd.read_csv(inbox.path(DATA), dtype=str).fillna(""), plan=load(DATA).plan)
    builds = p.drop_duplicates(inbox.BUILD)
    assert len(builds) == 99 and (builds.plan_dates > 1).sum() == 80
    so168 = builds[(builds.so_id == "SO-168") & (builds.fg_code == "CH-90-BS")].iloc[0]
    assert so168.planned_qty == 300 and so168.plan_dates == 3          # 50 on 16 Dec, 100 on 22 Dec, 150 on 23 Dec
    assert inbox.view(p, {})["all"] == inbox.view(d, {})["all"]           # same totals with or without the plan
    assert (p.severity == d.severity).all()
