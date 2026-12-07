"""Idempotency check: a fingerprint of every warehouse table, so two runs can be compared.

fingerprint = (row count, sum of the hash of every whole row). Any inserted, deleted or changed row,
including a changed run_id or loaded_at, changes it. Rows are summed, so row order does not matter.

Left out on purpose:
    run_log, run_stage           grow by one row per run (and per stage) by design
    data_test_result             grows by one row per data test per run by design
    quarantine.run_id,           refreshed when a re-run finds the same problem again: they record the
    quarantine.quarantined_at    last run that saw it (src/quality/quarantine.py), the rows stay the same

Staging tables (stg_*, valid_*) are not in the default list: an incremental run stages only the overlap
window, so they legitimately differ from a full run's. Pass `tables` to include them.

Run:  python -m src.quality.idempotency     prints the fingerprints of data/warehouse.duckdb
"""

from __future__ import annotations

from src.load import load

GROWS_BY_DESIGN = {"run_log", "run_stage", "data_test_result"}
VOLATILE_COLUMNS = {"quarantine": ["run_id", "quarantined_at"]}
TABLES = [t for t in load.TABLES if t not in GROWS_BY_DESIGN]


def fingerprint(con, tables: list[str] | None = None) -> dict[str, tuple[int, int]]:
    """{table: (rows, checksum)} for each table (default: the warehouse model, TABLES)."""
    out = {}
    for table in tables or TABLES:
        exclude = VOLATILE_COLUMNS.get(table)
        cols = f"* EXCLUDE ({', '.join(exclude)})" if exclude else "*"
        rows, checksum = con.execute(
            f"SELECT count(*), coalesce(sum(hash(r)), 0)::HUGEINT FROM (SELECT {cols} FROM {table}) r").fetchone()
        out[table] = (rows, int(checksum))
    return out


def differences(before: dict, after: dict) -> list[str]:
    """Human-readable list of the tables whose fingerprint changed; empty = idempotent."""
    return [f"{t}: {before.get(t)} -> {after.get(t)}" for t in sorted(set(before) | set(after))
            if before.get(t) != after.get(t)]


def main() -> None:
    con = load.connect()
    try:
        for table, (rows, checksum) in fingerprint(con).items():
            print(f"  {table:<28} {rows:>8} rows  {checksum:>22}")
    finally:
        con.close()


if __name__ == "__main__":
    main()
