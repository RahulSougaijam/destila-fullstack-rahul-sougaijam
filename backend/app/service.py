"""Cache and background work.

Startup (in a background thread, so the API answers immediately):
  1. wait for Postgres, create schemas
  2. load the CSVs into schema raw (skipped if the same data is already there)
  3. read raw -> engine loader (same cleaning + flags as the tested CSV path)
  4. precompute the agreed runs, most-used first, then the November back-test

While any of that is still running, endpoints answer HTTP 202 with "Working it out..." instead of
an error or a blank page. Any as-of date not precomputed is computed on request (one calculation per
key even if several people ask at once).
"""
from __future__ import annotations

import logging
import os
import threading
import time
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor

import pandas as pd

from . import db, inbox, store
from .engine import config
from .engine.backtest import compare
from .engine.loader import prepare
from .engine.run import Run
from .engine.score import add_what_if, chase_list

log = logging.getLogger("destila")

TODAY = pd.Timestamp("2026-12-15")          # "today" in the data
EARLIEST_AS_OF = pd.Timestamp("2026-10-05")  # first stock snapshot (assumption A16)
MONTHS = [  # month picker
    {"month": "2026-10", "label": "October 2026"},
    {"month": "2026-11", "label": "November 2026"},
    {"month": "2026-12", "label": "December 2026"},
    {"month": "2027-01", "label": "January 2027 (draft plan)"},
]
PRECOMPUTE = [  # most likely to be opened first
    ("2026-12-15", "2026-12"), ("2026-12-14", "2026-12"),
    ("2026-12-15", "2027-01"), ("2026-12-14", "2027-01"),
    ("2026-12-15", "2026-11"), ("2026-12-15", "2026-10"),
    ("2026-12-01", "2026-12"), ("2026-11-01", "2026-11"),
    ("2026-10-05", "2026-10"),   # earliest honest October forecast: first stock record is 5 Oct
]
# Weekly dates for the trend line, plus "yesterday". Worked out in the background AFTER the app is ready,
# so they never delay startup; the trend line fills in as they finish.
TREND = [
    ("2026-12-08", "2026-12"), ("2026-12-01", "2027-01"), ("2026-12-08", "2027-01"),
    ("2026-11-08", "2026-11"), ("2026-11-15", "2026-11"), ("2026-11-22", "2026-11"), ("2026-11-29", "2026-11"),
    ("2026-10-12", "2026-10"), ("2026-10-19", "2026-10"), ("2026-10-26", "2026-10"),
]
FORECAST_FROM = {"2026-10": "2026-10-05", "2026-11": "2026-11-01", "2026-12": "2026-12-01", "2027-01": "2026-12-15"}
MONTH_NAME = {"2026-10": "October", "2026-11": "November", "2026-12": "December", "2027-01": "January"}
BACKTEST = ("2026-11-01", "2026-11")
# Back-test runs shown on "Can we trust this number?": run 1 compared two ways of treating needs with no PO,
# run 2 is the one decided attempt with the learned delay (see 03_BACKTEST.md).
BACKTEST_RUNS = [
    ("Run 1", "zero"), ("Run 1", "raise_today"), ("Run 2", "learned_delay"),
]
WORKING = "Working it out..."


class NotReady(Exception):
    def __init__(self, message: str, progress: dict | None = None):
        super().__init__(message)
        self.message = message
        self.progress = progress or {}


class Service:
    def __init__(self, data_dir: str, db_url: str | None = None, precompute=PRECOMPUTE, hold: threading.Event | None = None,
                 trend=TREND):
        self.data_dir = data_dir
        self.db_url = db_url
        self.precompute = list(precompute)
        self.trend = list(trend)
        self.trend_done = False
        self.hold = hold                     # tests only: computing waits until this is set
        self.state = "starting"
        self.detail = "Starting up"
        self.error: str | None = None
        self.tables = None
        self.inbox = None
        self.data_hash: str | None = None
        self.done: set = set()
        self._locks: dict = {}
        self._locks_guard = threading.Lock()
        self._pending: dict = {}
        self._runs: OrderedDict = OrderedDict()      # in-memory Run objects for what-if (small LRU)
        self._pool = ThreadPoolExecutor(max_workers=2, thread_name_prefix="score")

    # ------------------------------------------------------------------ lifecycle
    def start(self):
        threading.Thread(target=self._startup, name="startup", daemon=True).start()

    def _startup(self):
        try:
            self.state, self.detail = "loading", "Connecting to the database"
            db.wait_for_db(self.db_url)
            with db.connect(self.db_url) as conn:
                db.init_schema(conn)
                self.detail = "Loading the factory data"
                self.data_hash = db.load_raw(conn, self.data_dir)
                self.tables = prepare(db.read_raw(conn))
                self.inbox = None                     # bonus: Value Chain Inbox, if the file is there
                ip = inbox.path(self.data_dir)
                if os.path.exists(ip):
                    db.load_one(conn, ip, "value_chain_inbox")
                    self.inbox = inbox.prepare(db.read_one(conn, "value_chain_inbox"))
                self._save_load_flags(conn)
            self.state = "precomputing"
            for i, (as_of, month) in enumerate(self.precompute):
                self.detail = f"Working out {month} as of {as_of} ({i + 1} of {len(self.precompute)})"
                self.ensure(as_of, month)
            if BACKTEST in self.precompute:
                self.detail = "Checking last back-test"
                self._save_backtest()
                self.detail = "Running the back-test runs"
                self._save_backtest_runs()
            self.state, self.detail = "ready", "Ready"
        except Exception as e:                       # shown on /api/status, never a blank page
            log.exception("startup failed")
            self.state, self.error = "error", f"{type(e).__name__}: {e}"
            self.detail = "Startup failed - see the API log"
            return
        # background: trend line dates. The app is already usable; a failure here only leaves a gap in the line.
        for as_of, month in self.trend:
            try:
                self.ensure(as_of, month)
            except Exception:
                log.exception("trend date %s %s failed", as_of, month)
        self.trend_done = True

    def progress(self) -> dict:
        return {"state": self.state, "detail": self.detail, "done": len(self.done & set(self.precompute)),
                "total": len(self.precompute), "error": self.error}

    def _save_load_flags(self, conn):
        conn.execute("DELETE FROM app.data_flag WHERE as_of IS NULL AND data_hash=%s", (self.data_hash,))
        for f in self.tables.flags:
            conn.execute("INSERT INTO app.data_flag (code, source_table, ref, message, handling, as_of, data_hash) "
                         "VALUES (%s,%s,%s,%s,%s,NULL,%s)", (f.code, f.table, f.ref, f.message, f.handling, self.data_hash))

    # ------------------------------------------------------------------ runs
    def _lock(self, key):
        with self._locks_guard:
            return self._locks.setdefault(key, threading.Lock())

    def validate(self, as_of: str, month: str) -> tuple[str, str]:
        try:
            a = pd.Timestamp(as_of).normalize()
        except Exception:
            raise ValueError(f"'{as_of}' is not a date. Use YYYY-MM-DD.")
        if a < EARLIEST_AS_OF or a > TODAY:
            raise ValueError(f"Pick a date between {EARLIEST_AS_OF.date()} and {TODAY.date()} (today in the data).")
        if month not in {m["month"] for m in MONTHS}:
            raise ValueError(f"Unknown month '{month}'. Choose one of: {', '.join(m['month'] for m in MONTHS)}.")
        return a.date().isoformat(), month

    def ensure(self, as_of: str, month: str) -> int:
        """Return the run id, computing (and storing) it if needed. Blocks."""
        key = (as_of, month)
        with self._lock(key):
            with db.connect(self.db_url) as conn:
                rid = store.find_run(conn, as_of, month, self.data_hash)
            if rid is None:
                if self.hold is not None:
                    self.hold.wait()
                rid = self._compute(as_of, month)
            self.done.add(key)
            return rid

    def _compute(self, as_of: str, month: str) -> int:
        t0 = time.time()
        run = Run(self.tables, as_of, month)
        res = run.simulate()
        chase = add_what_if(run, res["headline"], chase_list(run, res["blame"]))
        rows = store.result_rows(run, res, chase)
        with db.connect(self.db_url) as conn:
            rid = store.save_run(conn, as_of, month, self.data_hash, run, rows, time.time() - t0)
        self._remember(as_of, month, run, res["headline"], res["lines"])
        log.info("computed %s %s in %.1fs", as_of, month, time.time() - t0)
        return rid

    def run_id(self, as_of: str, month: str) -> int:
        """Non-blocking: the run id if ready; otherwise start it (once) and raise NotReady."""
        if self.state == "error":                    # never "working" forever after a failed start
            raise RuntimeError(f"The app could not start: {self.error}")
        if self.tables is None:
            raise NotReady(WORKING, self.progress())
        key = (as_of, month)
        with db.connect(self.db_url) as conn:
            rid = store.find_run(conn, as_of, month, self.data_hash)
        if rid is not None:
            return rid
        with self._locks_guard:
            fut = self._pending.get(key)
            if fut is None or fut.done():
                fut = self._pool.submit(self.ensure, as_of, month)
                self._pending[key] = fut
        if fut.done() and fut.exception() is None:
            return fut.result()
        if fut.done() and fut.exception() is not None:
            raise RuntimeError(f"Could not work out {month} as of {as_of}: {fut.exception()}")
        raise NotReady(WORKING, self._on_request_progress(as_of, month))

    def _on_request_progress(self, as_of: str, month: str, also: str | None = None) -> dict:
        """Progress for a date that was not worked out in advance: say exactly what is happening."""
        if self.state != "ready":
            return {**self.progress(), "working_on": {"as_of": as_of, "month": month}}
        d = pd.Timestamp(as_of)
        detail = (f"Working out {MONTH_NAME.get(month, month)} as of {d.day} {d.strftime('%b')}"
                  f"{also or ''}. This takes about 10–20 seconds the first time; after that it is instant.")
        return {"state": "computing", "detail": detail, "done": None, "total": None, "error": None,
                "working_on": {"as_of": as_of, "month": month}}

    def run_ids(self, pairs: list) -> list:
        """Start every missing run at once (e.g. today AND yesterday), then report."""
        ids, missing = [], []
        for a, m in pairs:
            try:
                ids.append(self.run_id(a, m))
            except NotReady:
                missing.append((a, m))
                ids.append(None)
        if missing:
            (a, m) = missing[0]
            extra = "" if len(missing) == 1 else " and " + ", ".join(
                f"{pd.Timestamp(x).day} {pd.Timestamp(x).strftime('%b')}" for x, _ in missing[1:]) + " to compare with the day before"
            raise NotReady(WORKING, self._on_request_progress(a, m, extra))
        return ids

    # ------------------------------------------------------------------ what-if
    def _remember(self, as_of, month, run, headline, lines):
        self._runs[(as_of, month)] = (run, headline, lines)
        self._runs.move_to_end((as_of, month))
        while len(self._runs) > 6:
            self._runs.popitem(last=False)

    def live_run(self, as_of: str, month: str):
        """The in-memory simulation for what-ifs. Rebuilt (same seed -> same futures) if not in memory."""
        item = self._runs.get((as_of, month))
        if item is None:
            run = Run(self.tables, as_of, month)
            res = run.simulate(attribute=False)
            self._remember(as_of, month, run, res["headline"], res["lines"])
            item = (run, res["headline"], res["lines"])
        return item

    # ------------------------------------------------------------------ back-test
    def _save_backtest(self):
        as_of, month = BACKTEST
        run, _, _ = self.live_run(as_of, month)
        res = run.simulate(attribute=False)
        c = compare(self.tables, res["lines"], month)
        with db.connect(self.db_url) as conn:
            for measure in ("month", "date"):
                conn.execute(
                    "INSERT INTO app.backtest_result VALUES (%s,%s,%s,%s,%s,%s,%s) "
                    "ON CONFLICT (as_of, month, measure, engine_version, data_hash) DO UPDATE "
                    "SET predicted = EXCLUDED.predicted, actual = EXCLUDED.actual",
                    (as_of, month, measure, c[measure]["predicted"], c[measure]["actual"],
                     config.ENGINE_VERSION, self.data_hash))

    def _save_backtest_runs(self):
        """Run 1 (no-PO = 0% / raise today) and run 2 (learned delay) on 1 Nov (November, complete) and
        1 Dec (lines dated 1-14 Dec, 'built by planned date' only: December is not finished in the data)."""
        with db.connect(self.db_url) as conn:
            conn.execute("DELETE FROM app.backtest_run WHERE engine_version=%s AND data_hash=%s",
                         (config.ENGINE_VERSION, self.data_hash))
            for run_name, mode in BACKTEST_RUNS:
                for as_of, month, measures, flt in (
                        ("2026-11-01", "2026-11", ("month", "date"), None),
                        ("2026-12-01", "2026-12", ("date",), lambda L: L.build_date <= "2026-12-14")):
                    r = Run(self.tables, as_of, month, uncovered_mode=mode)
                    res = r.simulate(attribute=False)
                    c = compare(self.tables, res["lines"], month, flt)
                    h = res["headline"]
                    for m in measures:
                        conn.execute("INSERT INTO app.backtest_run VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
                                     (run_name, as_of, month, mode, m, c["lines"], c[m]["predicted"], c[m]["actual"],
                                      c[m]["ece"], h["score_month_p10"] if (m == "month" and flt is None) else None,
                                      h["score_month_p90"] if (m == "month" and flt is None) else None,
                                      config.ENGINE_VERSION, self.data_hash))
