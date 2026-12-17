"""Postgres access.

Schema `raw`: the 14 CSV files stored exactly as text (no keys, no constraints: the data is messy on
purpose and is cleaned by the tested engine loader). A `_row` column keeps the file's row order.
Schema `app`: scoring results (one `score_run` row per cached run) + data flags + back-test + meta.
"""
from __future__ import annotations

import csv
import hashlib
import io
import os
import time

import pandas as pd
import psycopg

from .engine.loader import TABLE_FILES

DATABASE_URL = os.environ.get("DATABASE_URL", "postgresql://postgres:postgres@localhost:5432/destila")

APP_SCHEMA = """
CREATE SCHEMA IF NOT EXISTS app;
CREATE TABLE IF NOT EXISTS app.meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS app.score_run (
    run_id        SERIAL PRIMARY KEY,
    as_of         DATE NOT NULL,
    month         TEXT NOT NULL,
    engine_version TEXT NOT NULL,
    data_hash     TEXT NOT NULL,
    uncovered_mode TEXT NOT NULL,
    n_sims        INT NOT NULL,
    seed          INT NOT NULL,
    seconds       REAL NOT NULL,
    created_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (as_of, month, engine_version, data_hash)
);
CREATE TABLE IF NOT EXISTS app.run_headline (
    run_id INT PRIMARY KEY REFERENCES app.score_run ON DELETE CASCADE,
    headline JSONB NOT NULL
);
CREATE TABLE IF NOT EXISTS app.run_line (
    run_id INT REFERENCES app.score_run ON DELETE CASCADE,
    plan_line_id TEXT, so_id TEXT, customer TEXT, fg_code TEXT, fg_name TEXT, build_date DATE,
    planned_qty INT, unit_price DOUBLE PRECISION, price_estimated BOOLEAN, planned_value DOUBLE PRECISION,
    built_in_month INT, built_by_plan_date INT, remaining INT,
    exp_units_month DOUBLE PRECISION, exp_units_date DOUBLE PRECISION,
    exp_value_month DOUBLE PRECISION, exp_value_date DOUBLE PRECISION,
    p_parts_ready_month DOUBLE PRECISION, main_blocker TEXT, main_blocker_name TEXT,
    value_lost_parts DOUBLE PRECISION, value_lost_execution DOUBLE PRECISION,
    PRIMARY KEY (run_id, plan_line_id)
);
CREATE TABLE IF NOT EXISTS app.run_part (
    run_id INT REFERENCES app.score_run ON DELETE CASCADE,
    plan_line_id TEXT, rm_code TEXT, rm_name TEXT, qty_per_unit DOUBLE PRECISION, need DOUBLE PRECISION,
    order_stock DOUBLE PRECISION, order_open_qty DOUBLE PRECISION, order_missing_qty DOUBLE PRECISION,
    blocks_share DOUBLE PRECISION, shared_pool BOOLEAN,
    PRIMARY KEY (run_id, plan_line_id, rm_code)
);
CREATE TABLE IF NOT EXISTS app.run_source (
    run_id INT REFERENCES app.score_run ON DELETE CASCADE,
    sid TEXT, kind TEXT, so_id TEXT, rm_code TEXT, rm_name TEXT, po_id TEXT, vendor_id TEXT, vendor_name TEXT,
    owner TEXT, qty DOUBLE PRECISION, p_by_month_end DOUBLE PRECISION, likely_usable_date DATE,
    confidence TEXT, holds_back DOUBLE PRECISION, detail JSONB,
    PRIMARY KEY (run_id, sid)
);
CREATE TABLE IF NOT EXISTS app.run_cause (
    run_id INT REFERENCES app.score_run ON DELETE CASCADE,
    cause TEXT, label TEXT, value DOUBLE PRECISION, sort_order INT,
    PRIMARY KEY (run_id, cause)
);
CREATE TABLE IF NOT EXISTS app.run_chase (
    run_id INT REFERENCES app.score_run ON DELETE CASCADE,
    rank INT, key TEXT, kind TEXT, action TEXT, owner TEXT, so_id TEXT, po_id TEXT, supplier TEXT, parts TEXT,
    gain_pts DOUBLE PRECISION, gain_value DOUBLE PRECISION, holds_back DOUBLE PRECISION,
    p_in_time DOUBLE PRECISION, confidence TEXT, why TEXT, what_if TEXT,
    PRIMARY KEY (run_id, key)
);
-- added in engine 1.2 (ALTER keeps databases created by earlier versions working)
ALTER TABLE app.run_chase ADD COLUMN IF NOT EXISTS need_date DATE;
ALTER TABLE app.run_chase ADD COLUMN IF NOT EXISTS decide_by DATE;
ALTER TABLE app.run_chase ADD COLUMN IF NOT EXISTS deadline TEXT;
ALTER TABLE app.run_chase ADD COLUMN IF NOT EXISTS if_done_today DATE;
ALTER TABLE app.run_chase ADD COLUMN IF NOT EXISTS supplier_orders INT;
ALTER TABLE app.run_chase ADD COLUMN IF NOT EXISTS sids TEXT;
ALTER TABLE app.run_chase ADD COLUMN IF NOT EXISTS wait_cost DOUBLE PRECISION;
CREATE TABLE IF NOT EXISTS app.run_order (
    run_id INT REFERENCES app.score_run ON DELETE CASCADE,
    so_id TEXT, customer TEXT, due_date DATE, last_plan_date DATE,
    ready_p50 DATE, ready_p80 DATE, act_p50 DATE, act_p80 DATE,
    PRIMARY KEY (run_id, so_id)
);
CREATE TABLE IF NOT EXISTS app.backtest_run (
    run_name TEXT, as_of DATE, month TEXT, mode TEXT, measure TEXT, lines INT,
    predicted DOUBLE PRECISION, actual DOUBLE PRECISION, calibration_error DOUBLE PRECISION,
    p10 DOUBLE PRECISION, p90 DOUBLE PRECISION, engine_version TEXT, data_hash TEXT,
    PRIMARY KEY (run_name, as_of, month, mode, measure, engine_version, data_hash)
);
CREATE TABLE IF NOT EXISTS app.data_flag (
    flag_id SERIAL PRIMARY KEY, code TEXT, source_table TEXT, ref TEXT, message TEXT, handling TEXT,
    as_of DATE, data_hash TEXT
);
CREATE TABLE IF NOT EXISTS app.backtest_result (
    as_of DATE, month TEXT, measure TEXT, predicted DOUBLE PRECISION, actual DOUBLE PRECISION,
    engine_version TEXT, data_hash TEXT,
    PRIMARY KEY (as_of, month, measure, engine_version, data_hash)
);
"""


def connect(url: str | None = None, autocommit: bool = True) -> psycopg.Connection:
    return psycopg.connect(url or DATABASE_URL, autocommit=autocommit)


def wait_for_db(url: str | None = None, timeout: float = 60.0) -> None:
    """Postgres can take a few seconds to accept connections after its container starts."""
    t0 = time.time()
    while True:
        try:
            with connect(url) as c:
                c.execute("SELECT 1")
            return
        except psycopg.OperationalError:
            if time.time() - t0 > timeout:
                raise
            time.sleep(1)


def init_schema(conn) -> None:
    conn.execute(APP_SCHEMA)
    conn.execute("CREATE SCHEMA IF NOT EXISTS raw")


def files_hash(data_dir: str) -> str:
    """Fingerprint of the 14 CSV files: if the data changes, every cached run is recalculated."""
    h = hashlib.sha256()
    for name in TABLE_FILES:
        with open(os.path.join(data_dir, f"{name}.csv"), "rb") as f:
            h.update(name.encode())
            h.update(f.read())
    return h.hexdigest()[:16]


def get_meta(conn, key: str):
    row = conn.execute("SELECT value FROM app.meta WHERE key = %s", (key,)).fetchone()
    return row[0] if row else None


def set_meta(conn, key: str, value: str) -> None:
    conn.execute("INSERT INTO app.meta (key, value) VALUES (%s, %s) "
                 "ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value", (key, value))


def load_raw(conn, data_dir: str) -> str:
    """(Re)load all CSVs into schema raw as text, in file order. Returns the data fingerprint."""
    digest = files_hash(data_dir)
    if get_meta(conn, "raw_data_hash") == digest:
        return digest                                   # already loaded, same data
    with conn.transaction():
        for name in TABLE_FILES:
            path = os.path.join(data_dir, f"{name}.csv")
            with open(path, newline="", encoding="utf-8") as f:
                header = next(csv.reader(f))
            cols = ", ".join(f'"{c}" TEXT' for c in header)
            conn.execute(f'DROP TABLE IF EXISTS raw."{name}"')
            conn.execute(f'CREATE TABLE raw."{name}" (_row SERIAL PRIMARY KEY, {cols})')
            collist = ", ".join(f'"{c}"' for c in header)
            # FORCE_NOT_NULL keeps empty fields as '' (exactly as the CSV), never NULL
            with conn.cursor() as cur:
                with cur.copy(f'COPY raw."{name}" ({collist}) FROM STDIN '
                              f'WITH (FORMAT csv, HEADER true, FORCE_NOT_NULL ({collist}))') as cp:
                    with open(path, "rb") as f:
                        cp.write(f.read())
        set_meta(conn, "raw_data_hash", digest)
    return digest


def load_one(conn, path: str, name: str) -> None:
    """Load one extra CSV (the bonus inbox) into raw.<name> as text, only if the file changed."""
    with open(path, "rb") as f:
        digest = hashlib.sha256(f.read()).hexdigest()[:16]
    if get_meta(conn, f"{name}_hash") == digest and conn.execute(
            "SELECT to_regclass(%s)", (f"raw.{name}",)).fetchone()[0]:
        return
    with conn.transaction():
        with open(path, newline="", encoding="utf-8") as f:
            header = next(csv.reader(f))
        cols = ", ".join(f'"{c}" TEXT' for c in header)
        collist = ", ".join(f'"{c}"' for c in header)
        conn.execute(f'DROP TABLE IF EXISTS raw."{name}"')
        conn.execute(f'CREATE TABLE raw."{name}" (_row SERIAL PRIMARY KEY, {cols})')
        with conn.cursor() as cur:
            with cur.copy(f'COPY raw."{name}" ({collist}) FROM STDIN WITH (FORMAT csv, HEADER true, FORCE_NOT_NULL ({collist}))') as cp:
                with open(path, "rb") as f:
                    cp.write(f.read())
        set_meta(conn, f"{name}_hash", digest)


def read_one(conn, name: str) -> pd.DataFrame:
    with conn.cursor() as cur:
        cur.execute(f'SELECT * FROM raw."{name}" ORDER BY _row')
        cols = [d.name for d in cur.description]
        rows = cur.fetchall()
    return pd.DataFrame(rows, columns=cols).drop(columns="_row").fillna("").astype(str)


def read_raw(conn) -> dict[str, pd.DataFrame]:
    """Same shape as engine.loader.read_csv_dir: every column text, file order, blanks as ''."""
    out = {}
    for name in TABLE_FILES:
        with conn.cursor() as cur:
            cur.execute(f'SELECT * FROM raw."{name}" ORDER BY _row')
            cols = [d.name for d in cur.description]
            rows = cur.fetchall()
        df = pd.DataFrame(rows, columns=cols).drop(columns="_row")
        out[name] = df.fillna("").astype(str)
    return out


def copy_df(conn, table: str, df: pd.DataFrame) -> None:
    """Fast bulk insert of a DataFrame (columns must match the table's column names)."""
    if df.empty:
        return
    cols = ", ".join(f'"{c}"' for c in df.columns)
    buf = io.StringIO()
    df.to_csv(buf, index=False, header=False, na_rep="\\N")
    buf.seek(0)
    with conn.cursor() as cur:
        with cur.copy(f"COPY {table} ({cols}) FROM STDIN WITH (FORMAT csv, NULL '\\N')") as cp:
            cp.write(buf.read())
