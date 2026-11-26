"""Incremental-extraction watermarks.

One watermark per source in data/state/watermarks.json, e.g.
    {"hapi_ipc": "2026-09-01", "rtp_fx": "2026-08", "wfp": "2026-08"}
read back from what actually reached the warehouse (loaded_values):
    wfp       latest month in fact_price                                   'YYYY-MM'
    rtp_fx    latest month whose market rate was used in fact_price        'YYYY-MM'
    hapi_ipc  latest *current* IPC analysis start in dim_ipc_analysis      'YYYY-MM-DD'
World Bank has none: it is always reloaded in full.

How each is used on the next incremental run:
    wfp, rtp_fx  staging keeps only months from the watermark minus a 3-month overlap
                 (config/basket.yml), because WFP revises recent months (D15).
    hapi_ipc     HAPI is asked only for analyses starting on or after it. Projections are left out
                 of the watermark on purpose: a projection starts months ahead (Mar 2027), and a new
                 current analysis starting before it would otherwise never be fetched.

Rule: advance() is called only after the load succeeds (concepts, section 4). If the watermark moved
before a failed load, those records would never be fetched again. A watermark never moves backwards.
"""

from __future__ import annotations

import json
from pathlib import Path

from src.extract import common


def _path() -> Path:
    return common.DATA / "state" / "watermarks.json"


def read_all() -> dict[str, str]:
    """Every saved watermark; empty when none has been saved yet."""
    path = _path()
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}


def read(source: str) -> str | None:
    """The source's watermark, or None on the first run (meaning: extract everything)."""
    return read_all().get(source)


def save(source: str, value: str) -> None:
    """Record a source's new watermark. Call only after that source's load has succeeded.

    Written to a temporary file and then renamed, so a crash mid-write cannot leave a corrupt file.
    """
    state = read_all()
    state[source] = value
    path = _path()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(state, indent=2, sort_keys=True), encoding="utf-8")
    tmp.replace(path)


def loaded_values(con) -> dict[str, str]:
    """Watermarks implied by the warehouse after a load. A source with nothing loaded is left out."""
    wfp, rtp = con.execute("""
        SELECT max(date_key), max(date_key) FILTER (WHERE fx_rate_used IS NOT NULL) FROM fact_price
    """).fetchone()
    ipc = con.execute("SELECT max(period_start) FROM dim_ipc_analysis WHERE ipc_type = 'current'").fetchone()[0]
    values = {"wfp": _month(wfp), "rtp_fx": _month(rtp), "hapi_ipc": ipc.isoformat() if ipc else None}
    return {source: value for source, value in values.items() if value}


def _month(date_key: int | None) -> str | None:
    """YYYYMM -> 'YYYY-MM'."""
    return f"{date_key // 100:04d}-{date_key % 100:02d}" if date_key else None


def advance(values: dict[str, str]) -> dict[str, str]:
    """Save each new watermark unless it is older than the saved one; returns what is saved afterwards.

    Within a source the values share one ISO format, so comparing the strings compares the dates.
    """
    saved = read_all()
    for source, value in values.items():
        if saved.get(source) is None or value > saved[source]:
            save(source, value)
    return read_all()
