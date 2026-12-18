"""A10 sensitivity: how much do the judgement calls move the score and the back-test?

Varies the minimum history for a supplier's own curve (P6: lines still open / later delivered) and the
number of simulated futures. Nothing in the app changes; settings are patched for this script only.

Usage:  python -m scripts.sensitivity
"""
from __future__ import annotations

import os
import time

from app.engine import survival
from scripts.backtest import evaluate
from app.engine.loader import load
from app.engine.score import score

DATA = os.environ.get("DATA_DIR", os.path.join(os.path.dirname(__file__), "..", "..", "data", "tables"))
SETTINGS = [  # (label, min open, min delivered, simulated futures)
    ("in use: 15 / 5, 500 futures", 15, 5, 500),
    ("looser: 10 / 3", 10, 3, 500),
    ("stricter: 25 / 8", 25, 8, 500),
    ("250 futures", 15, 5, 250),
    ("1,000 futures", 15, 5, 1000),
]


def main():
    t = load(DATA)
    print("| Setting | Dec as of 15 Dec | Nov as of 1 Nov: said vs built | Oct as of 5 Oct: said vs built |")
    print("|---|---|---|---|")
    for label, at_risk, events, n in SETTINGS:
        survival.MIN_AT_RISK, survival.MIN_EVENTS = at_risk, events
        t0 = time.time()
        dec = score(t, "2026-12-15", "2026-12", n=n)["headline"]["score_month"]
        cells = []
        for as_of, month in (("2026-11-01", "2026-11"), ("2026-10-05", "2026-10")):
            r = evaluate(t, as_of, month, "learned_delay")
            p, a = r["month"]["predicted"], r["month"]["actual"]
            cells.append(f"{p:.1%} vs {a:.1%} ({(a - p) * 100:+.1f} pts)")
        print(f"| {label} | {dec:.1%} | {cells[0]} | {cells[1]} |   [{time.time() - t0:.0f}s]", flush=True)


if __name__ == "__main__":
    main()
