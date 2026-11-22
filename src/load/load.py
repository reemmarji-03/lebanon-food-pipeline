"""Load the DuckDB warehouse idempotently.

Dimensions and mart_* tables: CREATE OR REPLACE.
fact_price, fact_food_insecurity: INSERT OR REPLACE on their primary keys.
A second run must produce identical tables (tests/test_idempotency.py).

The table definitions live in schema.sql next to this file; apply_schema() runs it, and is safe to
call on every run because every statement is CREATE TABLE IF NOT EXISTS.

Run:  python -m src.load.load     creates data/warehouse.duckdb with every table and prints row counts
"""

from __future__ import annotations

from pathlib import Path

import duckdb

from src.extract import common

SCHEMA = Path(__file__).with_name("schema.sql")

TABLES = [
    "dim_date", "dim_commodity", "dim_geography", "dim_ipc_analysis", "ind_year",
    "fact_price", "fact_food_insecurity", "mart_affordability_vs_ipc", "quarantine", "run_log",
]


def connect(path: Path | str | None = None) -> duckdb.DuckDBPyConnection:
    """Open the warehouse (data/warehouse.duckdb by default), creating the file if needed.

    Pass ":memory:" for a throwaway database in tests.
    """
    path = path or common.WAREHOUSE
    if str(path) != ":memory:":
        Path(path).parent.mkdir(parents=True, exist_ok=True)
    return duckdb.connect(str(path))


def apply_schema(con: duckdb.DuckDBPyConnection) -> list[str]:
    """Create any missing warehouse table; existing tables and their rows are left untouched.

    Returns the warehouse tables present afterwards, in the order of TABLES.
    """
    con.execute(SCHEMA.read_text(encoding="utf-8"))
    present = {row[0] for row in con.execute(
        "SELECT table_name FROM information_schema.tables WHERE table_schema = 'main'").fetchall()}
    missing = [t for t in TABLES if t not in present]
    if missing:
        raise RuntimeError(f"schema.sql did not create: {', '.join(missing)}")
    return [t for t in TABLES if t in present]


def main() -> None:
    """Create data/warehouse.duckdb with every table (empty until the load stage exists)."""
    con = connect()
    for table in apply_schema(con):
        n = con.execute(f"SELECT count(*) FROM {table}").fetchone()[0]
        print(f"  {table:<28} {n:>8} rows")
    con.close()
    print(f"Warehouse ready: {Path(common.WAREHOUSE).relative_to(common.ROOT)}")


def load_dimensions(con) -> None:
    """TODO."""
    raise NotImplementedError


def load_facts(con) -> None:
    """TODO."""
    raise NotImplementedError


if __name__ == "__main__":
    main()
