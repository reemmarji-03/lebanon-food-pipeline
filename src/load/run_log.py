"""Run bookkeeping: one run_log row per pipeline run and one run_stage row per stage.

    tracker = RunTracker(run_id, full=False)
    tracker.start()                          # run_log row, status 'running'
    with tracker.stage("extract") as st:     # run_stage row 'running' -> 'success' or 'failed'
        ...
        st.rows, st.detail = 123, "wfp 10, rtp_fx 20"
    tracker.finish("success", rows_extracted=..., rows_loaded=..., rows_quarantined=...)

Each write opens a short connection and closes it, so no connection is held while a stage runs
(DuckDB allows one writer at a time; the stages open their own).

Bookkeeping must never break the data run: a failed write is logged as a warning and the pipeline
carries on. The stage context manager still re-raises the stage's own error.

Live status file: every change is also written to logs/run_status.json (run id, process id, status, current
stages). The dashboard's Pipeline tab reads it while a run is going, because DuckDB lets no other process
open the warehouse while the pipeline writes to it. The file is replaced atomically (temp file + rename),
so a reader never sees half a file. It describes the latest run only; run_log / run_stage keep the history.
"""

from __future__ import annotations

import json
import logging
import os
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from src.extract import common
from src.load import load

log = logging.getLogger(__name__)


def _now() -> datetime:
    """UTC time without tz info (DuckDB TIMESTAMP)."""
    return datetime.now(timezone.utc).replace(tzinfo=None)


@dataclass
class StageResult:
    """What a stage reports back: its main count and a one-line summary."""
    rows: int | None = None
    detail: str | None = None


def status_path() -> Path:
    """logs/run_status.json (follows common.LOGS, so tests can move it)."""
    return Path(common.LOGS) / "run_status.json"


class RunTracker:
    def __init__(self, run_id: str, full: bool, log_file: str | None = None):
        self.run_id = run_id
        self.full = full
        self.status = {"run_id": run_id, "pid": os.getpid(), "full_run": full, "status": "running",
                       "started_at": None, "ended_at": None, "error": None, "log_file": log_file, "stages": []}

    def _publish(self, **changes) -> None:
        """Update logs/run_status.json; like _write, a failure is only a warning."""
        self.status.update(changes)
        try:
            path = status_path()
            path.parent.mkdir(parents=True, exist_ok=True)
            tmp = path.with_suffix(".tmp")
            tmp.write_text(json.dumps(self.status, default=str, indent=1), encoding="utf-8")
            os.replace(tmp, path)
        except Exception as exc:  # noqa: BLE001 - bookkeeping must not stop the pipeline
            log.warning("run status file not written (%s: %s)", type(exc).__name__, exc)

    def _stage_entry(self, name: str) -> dict:
        for entry in self.status["stages"]:
            if entry["stage"] == name:
                return entry
        entry = {"stage": name}
        self.status["stages"].append(entry)
        return entry

    def _write(self, sql: str, params: list) -> None:
        try:
            con = load.connect()
            try:
                load.apply_schema(con)
                con.execute(sql, params)
            finally:
                con.close()
        except Exception as exc:  # noqa: BLE001 - bookkeeping must not stop the pipeline
            log.warning("run_log not written (%s: %s)", type(exc).__name__, exc)

    def start(self) -> None:
        self._publish(started_at=_now())
        self._write("""INSERT OR REPLACE INTO run_log (run_id, started_at, status, full_run)
                       VALUES (?, ?, 'running', ?)""", [self.run_id, _now(), self.full])

    def finish(self, status: str, rows_extracted: int | None = None, rows_loaded: int | None = None,
               rows_quarantined: int | None = None, error: str | None = None) -> None:
        self._publish(status=status, ended_at=_now(), error=error, rows_extracted=rows_extracted,
                      rows_loaded=rows_loaded, rows_quarantined=rows_quarantined)
        self._write("""UPDATE run_log SET ended_at = ?, status = ?, rows_extracted = ?, rows_loaded = ?,
                              rows_quarantined = ?, error = ?
                       WHERE run_id = ?""",
                    [_now(), status, rows_extracted, rows_loaded, rows_quarantined, error, self.run_id])

    @contextmanager
    def stage(self, name: str):
        """Record one stage: 'running' on entry, then 'success', or 'failed' with the error (re-raised)."""
        self._stage_entry(name).update(status="running", started_at=_now(), ended_at=None, rows=None, detail=None)
        self._publish()
        self._write("""INSERT OR REPLACE INTO run_stage (run_id, stage, status, started_at)
                       VALUES (?, ?, 'running', ?)""", [self.run_id, name, _now()])
        result = StageResult()
        try:
            yield result
        except BaseException as exc:
            self._end_stage(name, "failed", result.rows, error_text(exc))
            raise
        self._end_stage(name, "success", result.rows, result.detail)

    def _end_stage(self, name: str, status: str, rows: int | None, detail: str | None) -> None:
        self._stage_entry(name).update(status=status, ended_at=_now(), rows=rows, detail=detail)
        self._publish()
        self._write("""UPDATE run_stage SET status = ?, ended_at = ?, rows = ?, detail = ?
                       WHERE run_id = ? AND stage = ?""", [status, _now(), rows, detail, self.run_id, name])


def error_text(exc: BaseException) -> str:
    """'Type: message', as stored in run_log.error and run_stage.detail."""
    return f"{type(exc).__name__}: {exc}"
