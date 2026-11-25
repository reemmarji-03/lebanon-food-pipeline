"""Quarantine writer.

Columns of the quarantine table (src/load/schema.sql): source, natural_key, test_id, reason,
raw_values (the row as staged, JSON), run_id, quarantined_at. Nothing is deleted silently.

Rows are written with INSERT OR REPLACE on (source, natural_key, test_id): a re-run that finds the
same problem refreshes the row (new run_id and time) instead of adding a copy. A row whose run_id is
the current run was quarantined by this run; older run_ids are history (problems since fixed).
"""

from __future__ import annotations

import json
import math
from datetime import date, datetime

import pandas as pd


def _plain(value):
    """A JSON-safe version of one staged value (NaN/NA -> null, dates -> ISO text)."""
    if value is None or value is pd.NA or value is pd.NaT:
        return None
    if isinstance(value, float) and math.isnan(value):
        return None
    if isinstance(value, (date, datetime, pd.Timestamp)):
        return value.isoformat()
    if hasattr(value, "item"):                       # numpy scalars
        return value.item()
    return value


def raw_json(row: pd.Series) -> str:
    return json.dumps({k: _plain(v) for k, v in row.items()}, ensure_ascii=False)


def write(con, source: str, rows: pd.DataFrame, test_id: str, reason, run_id: str) -> int:
    """Quarantine `rows` (they must have a natural_key column) for one test.

    `reason` is one string for every row, or a Series aligned with `rows`. Returns rows written.
    """
    if rows.empty:
        return 0
    reasons = reason if isinstance(reason, pd.Series) else pd.Series(reason, index=rows.index)
    out = pd.DataFrame({
        "source": source,
        "natural_key": rows["natural_key"].astype(str).values,
        "test_id": test_id,
        "reason": reasons.astype(str).values,
        "raw_values": [raw_json(r) for _, r in rows.iterrows()],
        "run_id": run_id,
    }).drop_duplicates(["source", "natural_key", "test_id"], keep="first")
    con.register("_q_rows", out)
    try:
        con.execute("""
            INSERT OR REPLACE INTO quarantine (source, natural_key, test_id, reason, raw_values, run_id, quarantined_at)
            SELECT source, natural_key, test_id, reason, CAST(raw_values AS JSON), run_id, current_timestamp
            FROM _q_rows""")
    finally:
        con.unregister("_q_rows")
    return len(out)


def keys_this_run(con, source: str, run_id: str) -> set[str]:
    """Natural keys of `source` quarantined by this run (any test)."""
    rows = con.execute("SELECT DISTINCT natural_key FROM quarantine WHERE source = ? AND run_id = ?",
                       [source, run_id]).fetchall()
    return {r[0] for r in rows}
