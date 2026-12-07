"""One command for the whole pipeline: extract -> staging -> tests -> load -> mart -> watermark.

Usage:
    python run_pipeline.py            incremental run (watermarks + overlap windows)
    python run_pipeline.py --full     full extraction of every source
    python run_pipeline.py --skip-extract   no download: rerun the other stages on the raw files on disk
    python run_pipeline.py --sources worldbank   download only these sources (comma-separated)

Stages, in order; the run stops at the first one that fails and exits with status 1:
    1 extract    src/extract/*: every source runs even if an earlier one failed (raw files already saved
                 are useful on their own), but any failure stops the run before staging
    2 staging    src/transform/staging.py: stg_* tables
    3 tests      src/quality/tests.py: quarantine, valid_wfp / valid_ipc; a failed stop test stops the run
    4 load       src/load/load.py: dimensions, ind_year, both facts (fact stop tests T1, T5, T15)
    5 mart       src/transform/marts.py: basket index, IPC shares and the affordability mart (BR4-BR8),
                 rebuilt from the fact tables
    6 watermark  src/extract/watermark.py: reached only when 1-5 succeeded

Every run writes logs/pipeline_<run_id>.log, one run_log row (start, end, status, rows extracted, loaded,
quarantined, error) and one run_stage row per stage reached (src/load/run_log.py).
Row accounting: rows staged = rows loaded + rows quarantined, checked by the tests stage and stored in run_log.
"""

from __future__ import annotations

import argparse
import logging
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

from src.extract import common, hapi_ipc, rtp_fx, watermark, wfp, worldbank
from src.load import load
from src.load.run_log import RunTracker, error_text
from src.quality import alerts, tests
from src.transform import marts, staging

log = logging.getLogger("pipeline")

# Order matters only for readability of the log: the sources are independent.
SOURCES = ["wfp", "rtp_fx", "worldbank", "hapi_ipc"]


def setup_logging(log_dir: Path | None = None) -> Path:
    """Log to the console and to logs/pipeline_<UTC time>.log. Returns the log file path."""
    log_dir = log_dir or common.LOGS
    log_dir.mkdir(parents=True, exist_ok=True)
    path = log_dir / f"pipeline_{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')}.log"
    fmt = logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s")
    root = logging.getLogger()
    root.setLevel(logging.INFO)
    for handler in (logging.StreamHandler(), logging.FileHandler(path, encoding="utf-8")):
        handler.setFormatter(fmt)
        root.addHandler(handler)
    return path


def _extractor(source: str, full: bool):
    """The call that extracts one source. HAPI is the only one filtered at the API by its watermark;
    WFP and RTP apply theirs when staging, and World Bank is always a full reload."""
    if source == "wfp":
        return lambda: wfp.extract(full=full)
    if source == "rtp_fx":
        return lambda: rtp_fx.extract(full=full)
    if source == "worldbank":
        return lambda: worldbank.extract()
    if source == "hapi_ipc":
        start = None if full else watermark.read("hapi_ipc")
        return lambda: hapi_ipc.extract(full=full, start_date=start)
    raise ValueError(f"unknown source {source}")


def run_extract(full: bool = False, sources: list[str] | None = None) -> dict[str, dict]:
    """Run every extractor; one failure does not stop the others.

    Returns {source: {"status": "ok" | "failed", "records": int, "seconds": float, "error": str | None}}.
    """
    results = {}
    for source in sources or SOURCES:
        started = time.monotonic()
        log.info("extract %s: start (full=%s)", source, full)
        try:
            records = _extractor(source, full)()
            results[source] = {"status": "ok", "records": records, "error": None}
            log.info("extract %s: %d records", source, records)
        except Exception as exc:  # noqa: BLE001 - logged with traceback and reported in the summary
            results[source] = {"status": "failed", "records": 0, "error": f"{type(exc).__name__}: {exc}"}
            log.exception("extract %s: failed", source)
        results[source]["seconds"] = round(time.monotonic() - started, 1)
    return results


def run_transform(full: bool = False) -> dict[str, int]:
    """Stage 2: rebuild the stg_* tables in the warehouse from the latest raw files.

    Incremental runs pass the saved watermarks so WFP and RTP stage only their overlap window; --full
    stages all.
    """
    con = load.connect()
    try:
        load.apply_schema(con)
        return staging.build_all(con, watermarks={} if full else watermark.read_all())
    finally:
        con.close()


def run_tests(run_id: str) -> dict:
    """Stage 3: data tests on the staging tables; quarantine written, valid_wfp / valid_ipc built."""
    con = load.connect()
    try:
        checked = tests.run_all(con, run_id)
        tests.save_results(con, run_id, checked["results"])     # kept also when a stop test ends the run
        return checked
    finally:
        con.close()


def run_load(run_id: str) -> dict:
    """Stage 4: dimensions from the seeds, ind_year from staging, then the facts.

    The fact load runs the stop tests T1/T5 on its candidate rows and raises load.FactCheckFailed,
    writing nothing to the fact, if one fails.
    """
    con = load.connect()
    try:
        load.apply_schema(con)
        dims = load.load_dimensions(con)
        dims["ind_year"] = load.load_ind_year(con)
        return {"dimensions": dims, "facts": load.load_facts(con, run_id)}
    finally:
        con.close()


def run_mart() -> dict[str, int]:
    """Stage 5: rebuild the marts (BR4-BR8) from the fact tables, which hold every month loaded."""
    con = load.connect()
    try:
        return marts.build(con)
    finally:
        con.close()


def run_watermark() -> dict[str, str]:
    """Stage 6: move each source's watermark up to what the load just wrote. Called only after run_load
    returned without error, so a failed run never moves a watermark (concepts, section 4)."""
    con = load.connect()
    try:
        values = watermark.loaded_values(con)
    finally:
        con.close()
    return watermark.advance(values)


def summarise(results: dict[str, dict]) -> str:
    """One line per source plus a total, for the end of the log."""
    lines = [f"  {s:<10} {r['status']:<7} {r['records']:>7} records  {r['seconds']:>6.1f} s"
             + (f"  {r['error']}" if r["error"] else "") for s, r in results.items()]
    total = sum(r["records"] for r in results.values())
    return "\n".join(["Extract summary:", *lines, f"  {'total':<10} {'':<7} {total:>7} records"])


class StageFailed(RuntimeError):
    """A stage finished but its result means the run must stop (failed extract, failed stop test)."""


def run_stages(tracker: RunTracker, run_id: str, full: bool, totals: dict[str, int],
               skip_extract: bool = False, sources: list[str] | None = None) -> None:
    """Run stages 1-6 in order, each recorded in run_stage. Raises at the first stage that fails.

    Fills `totals` with the run_log counts as they become known (rows_extracted, rows_loaded,
    rows_quarantined), so a failed run still records what it got through.
    skip_extract: stage 1 downloads nothing and the run uses the raw files already listed in the manifest
    (offline demos, the CI end-to-end run). The extract stage is still recorded, with 0 rows.
    sources: extract only these sources; the others keep their raw files from earlier runs (None = all).
    """

    with tracker.stage("extract") as st:
        if skip_extract:
            totals["rows_extracted"] = st.rows = 0
            st.detail = "skipped (--skip-extract): using the raw files already on disk"
            log.info("extract skipped: using the raw files listed in %s", common.MANIFEST.name)
            if not common.MANIFEST.exists():
                raise StageFailed("--skip-extract but there is no raw data yet: run without it first")
        else:
            results = run_extract(full=full, sources=sources)
            log.info("\n%s", summarise(results))
            totals["rows_extracted"] = st.rows = sum(r["records"] for r in results.values())
            st.detail = ", ".join(f"{s} {r['records'] if r['status'] == 'ok' else 'failed'}"
                                  for s, r in results.items())
            failed = [s for s, r in results.items() if r["status"] == "failed"]
            if failed:
                raise StageFailed(f"extract failed for {', '.join(failed)}: "
                                  + "; ".join(results[s]["error"] for s in failed))

    with tracker.stage("staging") as st:
        counts = run_transform(full=full)
        st.rows = sum(counts.values())
        st.detail = ", ".join(f"{t} {n}" for t, n in counts.items())
        log.info("staging: %s", st.detail)

    with tracker.stage("tests") as st:
        checked = run_tests(run_id)
        acc = checked["accounting"]
        for source, a in acc.items():
            log.info("%s: %d rows in = %d passed + %d quarantined", source, a["rows_in"], a["rows_passed"],
                     a["rows_quarantined"])
        totals["rows_loaded"] = sum(a["rows_passed"] for a in acc.values())
        totals["rows_quarantined"] = sum(a["rows_quarantined"] for a in acc.values())
        st.rows = sum(a["rows_in"] for a in acc.values())
        if st.rows != totals["rows_loaded"] + totals["rows_quarantined"]:
            raise StageFailed(f"row accounting broken: {st.rows} in != {totals['rows_loaded']} passed + "
                              f"{totals['rows_quarantined']} quarantined")
        st.detail = f"{totals['rows_loaded']} passed, {totals['rows_quarantined']} quarantined"
        if checked["stop"]:
            failed = [r.test_id for r in checked["results"] if r.severity == tests.STOP and not r.passed]
            raise StageFailed(f"stop-severity test failed ({', '.join(failed)}): nothing loaded")

    with tracker.stage("load") as st:
        loaded = run_load(run_id)
        log.info("dimensions: %s", ", ".join(f"{t} {n}" for t, n in loaded["dimensions"].items()))
        for table, c in loaded["facts"].items():
            log.info("%s: %d candidates -> %d inserted, %d updated, %d unchanged",
                     table, c["candidates"], c["inserted"], c["updated"], c["unchanged"])
        st.rows = sum(c["inserted"] + c["updated"] for c in loaded["facts"].values())    # rows written
        st.detail = "; ".join(f"{t} +{c['inserted']} ~{c['updated']} ={c['unchanged']}"
                              for t, c in loaded["facts"].items())

    with tracker.stage("mart") as st:
        built = run_mart()
        st.rows = sum(built.values())
        st.detail = ", ".join(f"{t} {n}" for t, n in built.items())
        log.info("marts: %s", st.detail)

    with tracker.stage("watermark") as st:
        saved = run_watermark()
        st.rows = len(saved)
        st.detail = ", ".join(f"{s} {v}" for s, v in sorted(saved.items()))
        log.info("watermarks: %s", st.detail)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Lebanese food price pipeline")
    parser.add_argument("--full", action="store_true", help="full extraction instead of incremental")
    parser.add_argument("--skip-extract", action="store_true",
                        help="download nothing; run the other stages on the raw files already on disk")
    parser.add_argument("--sources", type=lambda s: [x.strip() for x in s.split(",") if x.strip()],
                        help=f"extract only these sources (comma-separated, from {','.join(SOURCES)}); "
                             "the others keep their raw files from earlier runs")
    args = parser.parse_args(argv)
    unknown = sorted(set(args.sources or []) - set(SOURCES))
    if unknown:
        parser.error(f"unknown source(s) {unknown}; choose from {SOURCES}")
    log_path = setup_logging()
    run_id = log_path.stem.removeprefix("pipeline_")     # same id as the log file, run_log and run_stage
    shown = log_path.relative_to(common.ROOT) if log_path.is_relative_to(common.ROOT) else log_path
    log.info("pipeline start (full=%s%s), log file %s", args.full,
             ", skip-extract" if args.skip_extract else "", shown)

    tracker = RunTracker(run_id, args.full, log_file=str(log_path))
    tracker.start()
    totals: dict[str, int] = {}
    try:
        run_stages(tracker, run_id, args.full, totals, args.skip_extract, args.sources)
    except (StageFailed, load.FactCheckFailed) as exc:
        log.error("run failed: %s", exc)
        tracker.finish("failed", **totals, error=error_text(exc))
        alerts.after_run(run_id)
        return 1
    except BaseException as exc:      # also Ctrl+C: the run must not stay 'running' in run_log
        log.exception("run failed")
        tracker.finish("failed", **totals, error=error_text(exc))
        alerts.after_run(run_id)
        if not isinstance(exc, Exception):
            raise
        return 1
    tracker.finish("success", **totals)
    log.info("pipeline done: %s", ", ".join(f"{k} {v}" for k, v in totals.items()))
    alerts.after_run(run_id)
    return 0


if __name__ == "__main__":
    sys.exit(main())
