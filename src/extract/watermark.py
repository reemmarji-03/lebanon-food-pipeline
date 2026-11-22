"""Incremental-extraction watermarks.

One watermark per source in data/state/watermarks.json, e.g. {"hapi_ipc": "2025-04-01"}:
the latest month (WFP, RTP) or analysis start date (IPC) already loaded.

Rule: save() is called only after the load succeeds (concepts, section 4). If the watermark moved
before a failed load, those records would never be fetched again. WFP and RTP re-read a 3-month
overlap window before their watermark when staging (config/basket.yml).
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
