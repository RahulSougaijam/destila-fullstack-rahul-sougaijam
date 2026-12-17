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
    assert s["total"] == 6 and s["affect_score"] == 4 and s["no_effect"] == 1        # unknown code: neither
    text = {g["code"]: g["what"] for g in s["groups"]}
    assert text["duplicate_po_line"].startswith("2 purchase order lines")
    assert text["gate_date_missing"].startswith("346 deliveries")
    assert "300 units" in text["plan_on_cancelled_order"] and "SO-113" in text["plan_on_cancelled_order"]
    assert text["brand_new_code"] == "Something new"                                  # never hidden
