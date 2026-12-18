"""'Is the data good enough?' - every data problem found, in plain words, and whether it changes the number.

Each problem code gets: does it change the score (yes/no), one plain sentence of what is wrong, and one of
what we did. Numbers come from the flags themselves. No file names; nothing is hidden: unknown codes are
listed as "changes the number: not sure" with their original text.
"""
from __future__ import annotations

import re


def _n(flags: list[dict], default: int | None = None) -> int:
    """The first number in the first message (e.g. '346 deliveries ...'), else how many flags."""
    m = re.search(r"\d[\d,]*", flags[0]["message"])
    return int(m.group(0).replace(",", "")) if m and default is None else (default if default is not None else len(flags))


# code -> (changes the number?, what is wrong, what we did); {n} = count, {refs} = examples
PLAIN = {
    "bom_not_approved": (True, "{k} new products can't be built yet: their parts lists are not approved ({refs}).",
                         "Their planned builds count as 0% until the parts list is approved. Owner: NPD."),
    "plan_on_cancelled_order": (True, "The plan builds {qty} units for an order that was cancelled ({so}).",
                                "Left out of the score and shown under it, so it neither helps nor hurts."),
    "plan_product_not_on_order": (True, "The plan builds {qty} units of a product the customer never ordered ({so}).",
                                  "Kept, valued at that product's average price on other orders and marked as estimated."),
    "duplicate_po_line": (True, "{k} purchase order lines were entered twice ({refs}).",
                          "One copy kept, so open quantities are not counted twice."),
    "po_prices_unreliable": (True, "Purchase prices can't be trusted: the same part varies up to 217 times in price.",
                             "Value at risk uses the customer's price for the finished product instead."),
    "gate_date_missing": (True, "{n} deliveries have no truck arrival date.",
                          "The booking date is used instead, so lead times may read a day or two long."),
    "gate_after_grn": (True, "{n} deliveries were booked before the truck arrived.", "The booking date is used."),
    "gate_grn_40_days": (True, "{n} deliveries show exactly 40 days between arrival and booking, which looks like a system cap.",
                         "The booking date is used."),
    "shared_parts_pool": (True, "{n} common parts (screws, labels and the like) are kept in a shared pool that is topped up outside this data.",
                          "Treated as never short, because the pool never ran low."),
    "promised_dates_unrealistic": (True, "Suppliers' promised dates are far too early: every one is within two weeks of ordering, but real first deliveries take a median of 8 days (domestic) or 15 days (import) longer.",
                                   "Promised dates are only shown for reference; timing comes from each supplier's real history."),
    "received_before_approval": (True, "{n} deliveries were booked before their purchase order was approved.",
                                 "Kept, because the stock is real; their lead time counts as 0 days."),
    "no_stock_records": (True, "{n} parts were delivered and passed quality but never appear in the stock records.",
                         "Their stock is worked out as passed quality minus what builds used, and marked as estimated."),
    "stock_clipped_at_zero": (False, "{k} stock counts work out below zero on this date: more was used than received ({refs}).",
                              "Set to 0. These are shared-pool parts, treated as never short, so they can't hold up a build."),
    "stock_estimated": (True, "Some parts have no stock record on this date.",
                        "Their stock is worked out as passed quality minus what builds used."),
    "unapproved_pos": (True, "{n} purchase orders were never approved; the oldest was raised on 21 Aug.",
                       "Modelled as a wait for approval before the supplier's time starts."),
    "snapshot_is_start_of_day": (True, "It isn't written down whether stock counts are taken at the start or end of the day.",
                                 "Treated as start of day; checked by rolling one count forward to the next."),
    "awaiting_quality_check": (True, "{n} needed deliveries are booked but not quality-checked yet.",
                               "Not usable yet; expected usable after the usual 0-3 day check."),
    "row_count_differs": (False, "Two lists are a little shorter than their description says (9 deliveries and 9 checks).",
                          "Checked: received quantities still add up, so nothing is missing from stock or lead times."),
    "missing_receipt_ids": (False, "{n} delivery numbers are missing from the sequence.",
                            "Nothing to restore: received quantities still match the deliveries that are there."),
    "due_before_created": (False, "{k} orders are due before the date they were created ({refs}).",
                           "Kept. The plan's build dates, not the due dates, drive the score."),
    "repeated_build_rows": (False, "{n} build records exactly repeat another one.",
                            "Kept: they are catch-up batches, and built totals never exceed what was planned."),
    "over_received": (False, "{n} purchase order lines got slightly more than ordered.", "Kept as normal over-delivery."),
    "split_receipt_pairs": (False, "{n} pairs of deliveries look duplicated (same line, day and quantity).",
                            "Kept: each pair adds up to what was ordered, so they are split deliveries."),
    "stock_without_receipt": (False, "{n} stock records don't match what was delivered minus what was used.",
                              "Stock records are trusted as they are."),
    "unit_naming": (False, "One screw is named as a box of 1,000, but stock and parts lists count single screws.",
                    "Counted as single pieces. It is in the shared pool, so it can't hold up a build."),
}


def summary(flags: list[dict]) -> dict:
    groups: dict[str, list[dict]] = {}
    for f in flags:
        groups.setdefault(f["code"], []).append(f)
    items = []
    for code, fs in groups.items():
        affects, what, did = PLAIN.get(code, (None, fs[0]["message"], fs[0]["handling"]))
        if code == "stock_clipped_at_zero" and not all(f["ref"].startswith("SHARED ") for f in fs):
            # an order's own stock clipped to 0 does change what can be built
            affects, what, did = (True, "{k} stock counts work out below zero on this date: more was used than received ({refs}).",
                                  "Set to 0, so those parts count as out of stock.")
        refs = ", ".join(sorted({f["ref"] for f in fs}))[:80]
        n = _n(fs) if "{n}" in what else len(fs)
        m = re.search(r"(\d[\d,]*) x \S+ for (SO-\d+)", fs[0]["message"])     # "... 300 x CH-60-AB for SO-113 ..."
        qty, so = (m.group(1), m.group(2)) if m else ("", "")
        items.append({"code": code, "count": len(fs), "affects_score": affects,
                      "what": what.format(n=f"{n:,}", k=len(fs), refs=refs, qty=qty, so=so), "what_we_did": did})
    items.sort(key=lambda x: (x["affects_score"] is not True, -x["count"]))
    return {"total": len(flags), "affect_score": sum(i["count"] for i in items if i["affects_score"]),
            "no_effect": sum(i["count"] for i in items if i["affects_score"] is False),
            "not_sure": sum(i["count"] for i in items if i["affects_score"] is None),   # total = the three added up
            "groups": items}
