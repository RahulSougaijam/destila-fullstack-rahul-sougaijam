"""Database + API tests against a real Postgres (TEST_DATABASE_URL). Skipped if Postgres or data is missing.

Key checks:
  * loading through Postgres gives exactly the same engine input as loading the CSVs
  * while results are still being worked out, endpoints answer 202 "Working it out..." (never an error or blank)
  * numbers agree: day/order/product rollups add up to the headline; causes add up to value at risk
"""
import os
import threading
import time

import pandas as pd
import psycopg
import pytest
from fastapi.testclient import TestClient

from app import db
from app.engine.loader import load, prepare
from app.main import create_app
from app.service import Service

DATA = os.environ.get("DATA_DIR", os.path.join(os.path.dirname(__file__), "..", "..", "data", "tables"))
ADMIN_URL = os.environ.get("TEST_DATABASE_URL", "postgresql://postgres@localhost:5433/postgres")


def _db_available():
    try:
        with psycopg.connect(ADMIN_URL, autocommit=True, connect_timeout=3) as c:
            c.execute("SELECT 1")
        return os.path.exists(DATA)
    except Exception:
        return False


pytestmark = pytest.mark.skipif(not _db_available(), reason="no Postgres at TEST_DATABASE_URL or no data pack")


def _fresh_db(name: str) -> str:
    with psycopg.connect(ADMIN_URL, autocommit=True) as c:
        c.execute(f"DROP DATABASE IF EXISTS {name} WITH (FORCE)")
        c.execute(f"CREATE DATABASE {name}")
    return ADMIN_URL.rsplit("/", 1)[0] + f"/{name}"


@pytest.fixture(scope="module")
def db_url():
    return _fresh_db("destila_test")


def test_postgres_load_matches_csv_load(db_url):
    with db.connect(db_url) as c:
        db.init_schema(c)
        h1 = db.load_raw(c, DATA)
        from_db = prepare(db.read_raw(c))
        t0 = time.time()
        h2 = db.load_raw(c, DATA)                     # same data again: skipped
        assert h1 == h2 and time.time() - t0 < 2
    from_csv = load(DATA)
    for name in ["so", "sol", "plan", "actuals", "products", "bom", "po", "pol", "receipts", "qc", "inv",
                 "customers", "vendors", "people"]:
        pd.testing.assert_frame_equal(getattr(from_db, name).reset_index(drop=True),
                                      getattr(from_csv, name).reset_index(drop=True), check_dtype=True, obj=name)
    assert [f.code for f in from_db.flags] == [f.code for f in from_csv.flags]


def _get_ready(client, url, timeout=180):
    t0 = time.time()
    while time.time() - t0 < timeout:
        r = client.get(url)
        if r.status_code != 202:
            return r
        time.sleep(0.5)
    raise AssertionError(f"{url} still working after {timeout}s")


def _wait_startup(client, timeout=300):
    """Wait until every startup run is done (tests that check startup-wide state call this themselves)."""
    t0 = time.time()
    while time.time() - t0 < timeout:
        r = client.get("/api/status")
        if r.status_code == 200 and r.json()["state"] in ("ready", "error"):
            return r.json()
        time.sleep(0.5)
    raise AssertionError(f"startup still running after {timeout}s")


@pytest.fixture(scope="module")
def client(db_url):
    # The REAL startup list (all runs), not a shortcut: a finished-month run once crashed only at startup.
    # No hold: every test can run on its own (or with -k); each one waits for the result it needs.
    svc = Service(DATA, db_url, trend=[("2026-12-08", "2026-12")])   # one background trend date
    with TestClient(create_app(svc)) as c:
        yield c


@pytest.fixture
def held_client():
    """Its own service and empty database, with calculation held, so "working it out" can be seen."""
    hold = threading.Event()
    svc = Service(DATA, _fresh_db("destila_test_hold"), hold=hold, precompute=[("2026-12-15", "2026-12")], trend=[])
    with TestClient(create_app(svc)) as c:
        c.hold = hold
        yield c
        hold.set()


def test_while_working_it_out_the_api_says_so_instead_of_failing(held_client):
    client = held_client
    # health answers at once, even during startup
    assert client.get("/api/health").json() == {"ok": True}
    # the calculation is held, so the result cannot be ready yet: friendly 202, not 4xx/5xx or empty
    for url in ("/api/score", "/api/days", "/api/chase", "/api/lines", "/api/since-yesterday"):
        r = client.get(url)
        assert r.status_code == 202, (url, r.status_code, r.text)
        body = r.json()
        assert body["status"] == "working" and body["message"] == "Working it out..."
        assert "state" in body["progress"]
    st = client.get("/api/status").json()
    assert st["state"] in ("starting", "loading", "precomputing") and st["message"] == "Working it out..."
    client.hold.set()                                    # let it finish
    r = _get_ready(client, "/api/score")
    assert r.status_code == 200
    _get_ready(client, "/api/status")
    t0 = time.time()
    while client.get("/api/status").json()["state"] != "ready" and time.time() - t0 < 180:
        time.sleep(0.5)
    assert client.get("/api/status").json()["state"] == "ready"


def test_numbers_agree_everywhere(client):
    h = _get_ready(client, "/api/score").json()
    head = h["headline"]
    for path, key in (("/api/days", "days"), ("/api/orders", "orders"), ("/api/products", "products"),
                      ("/api/customers", "customers")):
        rows = _get_ready(client, path).json()[key]
        assert sum(x["exp_value_month"] for x in rows) == pytest.approx(head["exp_value_month"], rel=1e-9), path
        assert sum(x["planned_value"] for x in rows) == pytest.approx(head["planned_value"], rel=1e-9), path
    assert sum(c["value"] for c in h["causes"]) == pytest.approx(head["value_at_risk_month"], rel=1e-9)
    assert [c["label"] for c in h["causes"]][:6] == ["Waiting on supplier", "Awaiting PO approval", "No PO raised",
                                                     "PO raised for too little", "BOM not approved", "In quality check"]
    # the engine run directly gives the same headline
    from app.engine.score import score
    direct = score(load(DATA), "2026-12-15", "2026-12")["headline"]
    assert head["score_month"] == pytest.approx(direct["score_month"], abs=1e-12)


def test_chase_is_ranked_by_score_gain_and_what_if_moves_the_score(client):
    items = _get_ready(client, "/api/chase?limit=40").json()["items"]
    gains = [i["gain_pts"] for i in items if i["gain_pts"] is not None]
    assert gains == sorted(gains, reverse=True) and len(gains) >= 10
    top = next(i for i in items if i["kind"] == "with_supplier")
    r = client.post("/api/what-if", json={"as_of": "2026-12-15", "month": "2026-12",
                                          "changes": [{"po_id": top["po_id"], "usable_on": "2026-12-16"}]})
    assert r.status_code == 200, r.text
    assert r.json()["change_pts_month"] > 0


def test_drill_down_line_to_parts_to_sources(client):
    lines = _get_ready(client, "/api/lines?day=2026-12-21").json()["lines"]
    assert lines
    pl = next((x for x in lines if x["main_blocker"]), lines[0])
    d = _get_ready(client, f"/api/lines/{pl['plan_line_id']}/parts").json()
    assert d["line"]["plan_line_id"] == pl["plan_line_id"] and d["parts"]
    assert any(p["sources"] for p in d["parts"] if not p["shared_pool"]) or not pl["main_blocker"]


def test_startup_finishes_every_run_with_no_error(client):
    st = _wait_startup(client)
    from app.service import PRECOMPUTE
    assert st["state"] == "ready" and st["error"] is None and st["done"] == st["total"] == len(PRECOMPUTE) == 9


def test_finished_months_show_the_actual_result_and_nothing_to_chase(client):
    for month in ("2026-10", "2026-11"):
        h = _get_ready(client, f"/api/score?month={month}").json()
        assert h["headline"]["final"] is True
        assert [c["cause"] for c in h["causes"] if c["value"]] == ["not_built"]
        assert _get_ready(client, f"/api/chase?month={month}").json()["items"] == []


def test_date_not_precomputed_is_worked_out_on_request(client):
    r = client.get("/api/score?as_of=2026-12-10")        # not in the startup list
    assert r.status_code in (200, 202)
    r = _get_ready(client, "/api/score?as_of=2026-12-10")
    assert r.status_code == 200 and r.json()["as_of"] == "2026-12-10"
    b = _get_ready(client, "/api/since-yesterday").json()
    assert b["yesterday"] == "2026-12-14" and 0 <= b["score_month"]["yesterday"] <= 1


def test_bad_input_gets_plain_words_not_a_crash(client):
    r = client.get("/api/score?month=2026-13")
    assert r.status_code == 400 and "Unknown month" in r.json()["message"]
    r = client.get("/api/score?as_of=2027-05-01")
    assert r.status_code == 400 and "Pick a date between" in r.json()["message"]


def test_flow_by_customer_agrees_with_other_screens(client):
    f = _get_ready(client, "/api/flow").json()
    cust = _get_ready(client, "/api/customers").json()["customers"]
    orders = _get_ready(client, "/api/orders").json()["orders"]
    assert [c["name"] for c in f["customers"]] == [c["key"] for c in cust]
    for c in f["customers"]:
        assert c["value_at_risk"] == pytest.approx(sum(o["value_at_risk"] for o in c["orders"]), rel=1e-9)
    assert sum(len(c["orders"]) for c in f["customers"]) == len(orders) == 30        # every order reachable
    sup_total = sum(s["value"] for s in f["suppliers"])
    assert sup_total == pytest.approx(f["held_back_by_suppliers"], rel=1e-9)
    assert sum(sum(s["customers"].values()) for s in f["suppliers"]) == pytest.approx(sup_total, rel=1e-9)
    h = _get_ready(client, "/api/score").json()
    by_cause = {c["cause"]: c["value"] for c in h["causes"]}
    parts_total = sum(v for k, v in by_cause.items() if k in ("supplier", "approval", "no_po", "no_po_topup", "quality_check"))
    assert sup_total == pytest.approx(parts_total, rel=1e-9)   # flow = the part-related causes, nothing else


def test_january_start_now_filter(client):
    r = _get_ready(client, "/api/chase?month=2027-01&kinds=awaiting_approval,no_po&limit=500").json()
    assert r["items"] and {i["kind"] for i in r["items"]} <= {"awaiting_approval", "no_po"}
    assert r["total"]["actions"] == len(r["items"])
    boms = _get_ready(client, "/api/chase?month=2027-01&kinds=bom").json()["items"]
    assert sorted(b["action"].split(" for ")[1].split(" ")[0] for b in boms) == ["CH-90-BC", "HB-4B-BR"]
    assert all(b["owner"] == "Tarun Joshi" for b in boms)


def test_not_precomputed_date_says_what_it_is_working_out(client):
    _wait_startup(client)                             # otherwise the startup progress is shown, not this date
    r = client.get("/api/score?as_of=2026-12-03")
    if r.status_code == 202:                          # first ask: must not show the startup "8 of 8 ready" text
        p = r.json()["progress"]
        assert p["state"] == "computing" and p["detail"] == "Working out December as of 3 Dec…"
    r = client.get("/api/since-yesterday?as_of=2026-12-04")
    if r.status_code == 202:                          # both days are started at once and both are named
        assert "4 Dec" in r.json()["progress"]["detail"]
    assert _get_ready(client, "/api/since-yesterday?as_of=2026-12-04").json()["yesterday"] == "2026-12-03"


def test_order_drill_down_has_lines_parts_po_supplier_and_owner(client):
    d = _get_ready(client, "/api/orders/SO-168").json()
    assert d["order"]["key"] == "SO-168" and d["lines"]
    short = [p for ln in d["lines"] for p in ln["parts"] if p["short"]]
    assert short, "SO-168 should have short parts"
    src = [s for p in short for s in p["sources"]]
    assert any(s["po_id"] == "PO-4785" and s["owner"] for s in src)
    assert all(s["supplier"]["vendor_name"] for s in src if s["vendor_id"])
    # totals agree with the orders list
    row = next(o for o in _get_ready(client, "/api/orders").json()["orders"] if o["key"] == "SO-168")
    assert d["order"]["exp_value_month"] == pytest.approx(row["exp_value_month"])
    assert sum(ln["exp_value_month"] for ln in d["lines"]) == pytest.approx(row["exp_value_month"])


def test_basket_what_if_recomputes_and_lists_orders_touched(client):
    items = _get_ready(client, "/api/chase?limit=3").json()["items"]
    keys = [i["key"] for i in items]
    r = client.post("/api/what-if", json={"as_of": "2026-12-15", "month": "2026-12", "actions": keys})
    assert r.status_code == 200, r.text
    b = r.json()
    assert b["what_if"]["score_month"] > b["base"]["score_month"]
    assert b["orders"] and all(o["after"] >= o["before"] - 1e-9 for o in b["orders"])
    assert b["individual_gains_sum_pts"] == pytest.approx(sum(i["gain_pts"] for i in items))
    # one action alone equals its chase-list gain (same futures, same definition)
    one = client.post("/api/what-if", json={"actions": [keys[0]]}).json()
    assert one["change_pts_month"] == pytest.approx(items[0]["gain_pts"], abs=1e-9)


def test_forecast_check_and_backtest_runs(client):
    _wait_startup(client)                             # "December is not over" (400) needs the data loaded and runs done
    f = _get_ready(client, "/api/forecast-check?month=2026-11").json()
    assert f["forecast_as_of"] == "2026-11-01" and f["actual"] > f["predicted"]
    assert f["points_off"] == pytest.approx((f["actual"] - f["predicted"]) * 100)
    o = _get_ready(client, "/api/forecast-check?month=2026-10").json()
    assert o["forecast_as_of"] == "2026-10-05" and o["note"]
    assert client.get("/api/forecast-check?month=2026-12").status_code == 400     # December is not over
    b = _get_ready(client, "/api/backtest").json()
    names = {(x["run_name"], x["mode"]) for x in b["runs"]}
    assert names == {("Run 1", "zero"), ("Run 1", "raise_today"), ("Run 2", "learned_delay")}
    nov = {x["mode"]: x for x in b["runs"] if x["as_of"] == "2026-11-01" and x["measure"] == "month"}
    assert nov["learned_delay"]["predicted"] == pytest.approx(f["predicted"], abs=1e-9)   # same number everywhere


def test_single_points_of_failure_are_suppliers(client):
    f = _get_ready(client, "/api/flow").json()
    assert f["single_points"] and all(x["orders"] >= 0.25 * f["orders_in_plan"] for x in f["single_points"])
    top = f["single_points"][0]
    assert top["supplier"] == "Patel Precision Parts" and top["orders"] == 13


def test_trend_lists_every_worked_out_date_in_order(client):
    t0 = time.time()
    while time.time() - t0 < 180:
        tr = _get_ready(client, "/api/trend?month=2026-12").json()
        if not tr["still_working_out"]:
            break
        time.sleep(1)
    dates = [p["as_of"] for p in tr["points"]]
    assert {"2026-12-01", "2026-12-08", "2026-12-14", "2026-12-15"} <= set(dates)
    assert dates == sorted(dates)
    today = _get_ready(client, "/api/score").json()["headline"]["score_month"]
    assert tr["points"][-1]["score_month"] == pytest.approx(today)        # same number as the top of the page


def test_no_po_is_split_into_top_ups_and_never_ordered(client):
    """A need on an (order, part) that already has a PO is a top-up ("ordered too little"), not a missing PO."""
    h = _get_ready(client, "/api/score?month=2026-12&as_of=2026-12-15").json()
    by = {c["cause"]: c["value"] for c in h["causes"]}
    assert by["no_po_topup"] > 0 and by["no_po"] > 0
    items = _get_ready(client, "/api/chase?month=2026-12&as_of=2026-12-15&kinds=no_po&limit=500").json()["items"]
    top = [i for i in items if i["action"].startswith("Raise a top-up PO")]
    new = [i for i in items if i["action"].startswith("Raise a PO")]
    assert top and new and len(top) + len(new) == len(items)
    assert all(i["why"].startswith("Ordered too little: PO-") for i in top)


def test_trend_stops_at_the_as_of_date(client):
    """Viewing an earlier date must not plot scores worked out on later dates."""
    _get_ready(client, "/api/score?month=2026-12&as_of=2026-12-10")          # make sure 10 Dec exists
    full = _get_ready(client, "/api/trend?month=2026-12").json()
    assert any(p["as_of"] > "2026-12-10" for p in full["points"])              # later dates exist...
    tr = _get_ready(client, "/api/trend?month=2026-12&as_of=2026-12-10").json()
    dates = [p["as_of"] for p in tr["points"]]
    assert dates and max(dates) == "2026-12-10"                                 # ...but are not shown
    assert all(a <= "2026-12-10" for a in tr["still_working_out"])


def test_november_gap_note_only_once_november_is_known(client):
    before = _get_ready(client, "/api/score?month=2026-12&as_of=2026-11-15").json()
    after = _get_ready(client, "/api/score?month=2026-12&as_of=2026-12-15").json()
    assert before["backtest_note"] is None
    assert after["backtest_note"] is not None


def test_did_it_work_counts_only_what_the_data_shows(client):
    r = _get_ready(client, "/api/did-it-work?month=2026-12").json()
    assert 0 < r["done"] < r["actions"]
    for i in r["items"]:
        if i["done_on"]:
            assert "2026-12-01" <= i["done_on"] < "2026-12-15"
        assert i["back_on_track"] in (None, True, False)
    top = r["items"][0]
    # 1 Dec #1 was approving PO-4785; on 15 Dec it is still unapproved, so it must not count as done
    if "PO-4785" in top["action"]:
        assert top["done_on"] is None and top["what_happened"] == "still not approved"
    assert client.get("/api/did-it-work?month=2027-01").status_code == 400


def test_did_it_work_uses_only_data_known_on_the_as_of_date(client):
    # on or before the list's own date there is nothing to check: no later data may leak in
    for as_of in ("2026-11-15", "2026-12-01"):
        r = client.get(f"/api/did-it-work?month=2026-12&as_of={as_of}")
        assert r.status_code == 200
        r = r.json()
        assert r["status"] == "too_early" and "items" not in r
        assert r["message"] == "Not enough time has passed to check this yet."

    full = _get_ready(client, "/api/did-it-work?month=2026-12&as_of=2026-12-15").json()
    part = _get_ready(client, "/api/did-it-work?month=2026-12&as_of=2026-12-08").json()
    assert part["status"] == "checked" and part["as_of"] == "2026-12-08" and not part["final"]
    assert part["to"] == "2026-12-08"
    for i in part["items"]:
        if i["done_on"]:
            assert "2026-12-01" <= i["done_on"] < "2026-12-08"      # nothing dated on/after the as-of date
    assert part["done"] <= full["done"]                               # less time, never more done
    # an action the full check saw done only on/after 8 Dec must not count as done on 8 Dec
    late = {i["key"] for i in full["items"] if i["done_on"] and i["done_on"] >= "2026-12-08"}
    assert all(i["done_on"] is None for i in part["items"] if i["key"] in late)

    nov = _get_ready(client, "/api/did-it-work?month=2026-11&as_of=2026-11-15").json()
    assert nov["status"] == "checked" and not nov["final"]
    assert all(i["done_on"] is None or i["done_on"] < "2026-11-15" for i in nov["items"])
    assert _get_ready(client, "/api/did-it-work?month=2026-11&as_of=2026-12-15").json()["final"]


def test_waiting_cost_is_never_more_than_the_gain(client):
    items = _get_ready(client, "/api/chase?limit=40").json()["items"]
    costed = [i for i in items if i["wait_cost"] is not None]
    assert costed
    for i in costed:
        assert 0 <= i["wait_cost"] <= i["gain_value"] + 1


def test_what_if_by_date_moves_the_month_and_names_the_orders(client):
    order = _get_ready(client, "/api/orders/SO-168").json()
    po = next(s["po_id"] for l in order["lines"] for p in l["parts"] for s in p["sources"] if s["po_id"])
    early = client.post("/api/what-if", json={"changes": [{"po_id": po, "usable_on": "2026-12-16"}]}).json()
    late = client.post("/api/what-if", json={"changes": [{"po_id": po, "usable_on": "2027-01-05"}]}).json()
    assert early["change_pts_month"] >= late["change_pts_month"] >= -0.01      # arriving earlier never helps less
    assert any(o["so_id"] == "SO-168" for o in early["orders"])
    # a whole part for an order
    part = next(p["rm_code"] for l in order["lines"] for p in l["parts"] if p["short"])
    r = client.post("/api/what-if", json={"changes": [{"so_id": "SO-168", "rm_code": part, "usable_on": "2026-12-16"}]})
    assert r.status_code == 200 and r.json()["sources_changed"]
    bad = client.post("/api/what-if", json={"changes": [{"po_id": po, "usable_on": "2026-12-01"}]})
    assert bad.status_code == 400                                               # before the as-of date


def test_data_problems_are_all_listed_in_plain_words(client):
    d = _get_ready(client, "/api/flags?as_of=2026-12-15").json()
    s = d["summary"]
    assert s["total"] == len(d["flags"])
    assert s["affect_score"] + s["no_effect"] == s["total"]                     # every problem is sorted, none hidden
    for g in s["groups"]:
        assert ".csv" not in g["what"] and "pack" not in g["what"].lower()


def test_inbox_endpoint_and_forecast_badges(client):
    v = _get_ready(client, "/api/inbox").json()
    assert v["all"]["rows"] == 518
    one = _get_ready(client, "/api/inbox?owner=Manish%20Gupta&stage=PO%20awaiting%20approval").json()
    assert one["shown"]["rows"] == 46                                     # every approval waits on Manish
    assert client.get("/api/inbox?group=nonsense").status_code == 400
    f = v["forecast"]
    assert "2026-12|SO-168|RM-MTR-BLDC" in f                              # PO-4785's part, in our engine
    assert 0 <= f["2026-12|SO-168|RM-MTR-BLDC"]["chance"] <= 1
