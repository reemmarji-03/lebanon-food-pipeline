"""Markdown summary of the latest pipeline run (run_log + run_stage).

The daily GitHub Actions workflow (.github/workflows/daily.yml) appends it to the job page, so each scheduled
run shows its status, row counts and every stage reached without downloading the logs:

    python -m src.load.run_summary >> "$GITHUB_STEP_SUMMARY"

It also works locally (prints to the terminal). Read-only: it never writes to the warehouse.
"""

from __future__ import annotations

import sys

from src.extract import common
from src.load import load

STAGE_ICON = {"success": "✅", "failed": "❌", "running": "⏳"}


def _cell(value) -> str:
    """Table cell text: empty for NULL, pipes escaped, one line."""
    if value is None:
        return ""
    return str(value).replace("|", "\\|").replace("\n", " ")


def latest_run_markdown(con) -> str:
    """Markdown for the most recent run in run_log, or a short note when there is none."""
    run = con.execute("""SELECT run_id, status, full_run, started_at, ended_at, rows_extracted, rows_loaded,
                                rows_quarantined, error
                         FROM run_log ORDER BY started_at DESC LIMIT 1""").fetchone()
    if run is None:
        return "## Pipeline run\n\nNo run recorded in `run_log`.\n"
    run_id, status, full, started, ended, extracted, loaded, quarantined, error = run
    seconds = round((ended - started).total_seconds()) if ended else None
    lines = [
        f"## Pipeline run `{run_id}`: {STAGE_ICON.get(status, '')} {status}",
        "",
        f"- Mode: {'full' if full else 'incremental'}",
        f"- Duration: {seconds} s" if seconds is not None else "- Duration: still running",
        f"- Rows extracted: {_cell(extracted)} · loaded: {_cell(loaded)} · quarantined: {_cell(quarantined)}",
    ]
    if error:
        lines.append(f"- Error: `{_cell(error)}`")
    stages = con.execute("""SELECT stage, status, rows, detail, ended_at - started_at
                            FROM run_stage WHERE run_id = ? ORDER BY started_at""", [run_id]).fetchall()
    if stages:
        lines += ["", "| Stage | Status | Rows | Seconds | Detail |", "| --- | --- | --- | --- | --- |"]
        for stage, st, rows, detail, took in stages:
            secs = round(took.total_seconds(), 1) if took is not None else ""
            lines.append(f"| {stage} | {STAGE_ICON.get(st, '')} {st} | {_cell(rows)} | {secs} | {_cell(detail)} |")
    return "\n".join(lines) + "\n"


def main() -> int:
    if not common.WAREHOUSE.exists():
        print("## Pipeline run\n\nNo warehouse file: the pipeline did not get far enough to create it.")
        return 0
    con = load.open_db(common.WAREHOUSE, read_only=True)
    try:
        print(latest_run_markdown(con))
    finally:
        con.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
