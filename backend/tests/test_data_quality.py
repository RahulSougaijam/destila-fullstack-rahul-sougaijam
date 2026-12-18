from app import data_quality


def test_every_known_problem_has_plain_words_and_no_file_names():
    for code, (affects, what, did) in data_quality.PLAIN.items():
        for text in (what, did):
            assert ".csv" not in text and "pack" not in text.lower(), code
        assert affects in (True, False)


def test_summary_counts_add_up_and_fill_in_numbers():
    flags = [
        {"code": "duplicate_po_line", "ref": "PO-1-1", "message": "PO line PO-1-1 appears twice", "handling": ""},
        {"code": "duplicate_po_line", "ref": "PO-2-1", "message": "PO line PO-2-1 appears twice", "handling": ""},
        {"code": "gate_date_missing", "ref": "346 rows", "message": "346 deliveries have no gate date.", "handling": ""},
        {"code": "plan_on_cancelled_order", "ref": "x", "message": "2026-12 final plans 300 x CH-60-AB for SO-113, but", "handling": ""},
        {"code": "over_received", "ref": "x", "message": "7 PO lines received slightly more than ordered.", "handling": ""},
        {"code": "brand_new_code", "ref": "x", "message": "Something new", "handling": "Did something"},
    ]
    s = data_quality.summary(flags)
    assert s["total"] == 6 and s["affect_score"] == 4 and s["no_effect"] == 1 and s["not_sure"] == 1   # unknown code: not sure
    assert s["total"] == s["affect_score"] + s["no_effect"] + s["not_sure"]
    text = {g["code"]: g["what"] for g in s["groups"]}
    assert text["duplicate_po_line"].startswith("2 purchase order lines")
    assert text["gate_date_missing"].startswith("346 deliveries")
    assert "300 units" in text["plan_on_cancelled_order"] and "SO-113" in text["plan_on_cancelled_order"]
    assert text["brand_new_code"] == "Something new"                                  # never hidden


def test_every_flag_the_engine_can_raise_has_plain_words():
    # a code without plain words lands in "not sure"; the 15 Nov run once showed 32 problems = 21 + 10 because of one
    import pathlib, re
    engine = pathlib.Path(data_quality.__file__).parent / "engine"
    codes = {c for p in engine.glob("*.py") for c in re.findall(r'Flag\("([a-z_]+)"', p.read_text(encoding="utf-8"))}
    assert codes and not codes - set(data_quality.PLAIN), sorted(codes - set(data_quality.PLAIN))


def test_clipped_stock_counts_and_only_changes_the_number_for_an_orders_own_stock():
    shared = {"code": "stock_clipped_at_zero", "ref": "SHARED RM-SCR-0408", "message": "Stock for SHARED RM-SCR-0408 worked out at -17,282", "handling": "Set to 0."}
    own = {**shared, "ref": "SO-101 RM-MTR-BLDC", "message": "Stock for SO-101 RM-MTR-BLDC worked out at -5"}
    other = {"code": "over_received", "ref": "x", "message": "7 PO lines received slightly more than ordered.", "handling": ""}
    s = data_quality.summary([shared, other])
    assert (s["total"], s["affect_score"], s["no_effect"], s["not_sure"]) == (2, 0, 2, 0)
    s = data_quality.summary([shared, own, other])
    assert (s["total"], s["affect_score"], s["no_effect"], s["not_sure"]) == (3, 2, 1, 0)
