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
"""

from __future__ import annotations

import logging
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone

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


class RunTracker:
    def __init__(self, run_id: str, full: bool):
        self.run_id = run_id
        self.full = full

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
        self._write("""INSERT OR REPLACE INTO run_log (run_id, started_at, status, full_run)
                       VALUES (?, ?, 'running', ?)""", [self.run_id, _now(), self.full])

    def finish(self, status: str, rows_extracted: int | None = None, rows_loaded: int | None = None,
               rows_quarantined: int | None = None, error: str | None = None) -> None:
        self._write("""UPDATE run_log SET ended_at = ?, status = ?, rows_extracted = ?, rows_loaded = ?,
                              rows_quarantined = ?, error = ?
                       WHERE run_id = ?""",
                    [_now(), status, rows_extracted, rows_loaded, rows_quarantined, error, self.run_id])

    @contextmanager
    def stage(self, name: str):
        """Record one stage: 'running' on entry, then 'success', or 'failed' with the error (re-raised)."""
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
        self._write("""UPDATE run_stage SET status = ?, ended_at = ?, rows = ?, detail = ?
                       WHERE run_id = ? AND stage = ?""", [status, _now(), rows, detail, self.run_id, name])


def error_text(exc: BaseException) -> str:
    """'Type: message', as stored in run_log.error and run_stage.detail."""
    return f"{type(exc).__name__}: {exc}"
