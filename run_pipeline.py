"""One command for the whole pipeline: extract -> transform -> test -> load.

Usage:
    python run_pipeline.py            incremental run (watermarks + overlap windows)
    python run_pipeline.py --full     full extraction of every source

Every run writes a log file to logs/ (and, once loading exists, one row to run_log:
start, end, status, rows extracted, loaded, quarantined).

Implemented so far: stage 1, extract; stage 2, staging (src/transform/staging.py); stage 3, data tests
(src/quality/tests.py), which stop the run before loading when a stop-severity test fails; stage 4, load
(dimensions, ind_year, fact_price; src/load/load.py). Each source runs even if an earlier one failed, because raw
files already saved are useful on their own; the run then exits with status 1 so nothing downstream
(and no watermark) runs on incomplete data.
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
from src.quality import tests
from src.transform import staging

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
        return tests.run_all(con, run_id)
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


def run_watermark() -> dict[str, str]:
    """Stage 5: move each source's watermark up to what the load just wrote. Called only after run_load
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


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Lebanese food price pipeline")
    parser.add_argument("--full", action="store_true", help="full extraction instead of incremental")
    args = parser.parse_args(argv)
    log_path = setup_logging()
    run_id = log_path.stem.removeprefix("pipeline_")     # same id as the log file and run_log (D: run_id)
    log.info("pipeline start (full=%s), log file %s", args.full, log_path.relative_to(common.ROOT))

    results = run_extract(full=args.full)
    log.info("\n%s", summarise(results))
    failed = [s for s, r in results.items() if r["status"] == "failed"]
    if failed:
        log.error("extract failed for %s: stopping before transform", ", ".join(failed))
        return 1

    try:
        counts = run_transform(full=args.full)
    except Exception:
        log.exception("transform failed: stopping before tests and load")
        return 1
    log.info("staging: %s", ", ".join(f"{t} {n}" for t, n in counts.items()))

    try:
        checked = run_tests(run_id)
    except Exception:
        log.exception("data tests failed to run: stopping before load")
        return 1
    for source, a in checked["accounting"].items():
        log.info("%s: %d rows in = %d passed + %d quarantined", source, a["rows_in"], a["rows_passed"],
                 a["rows_quarantined"])
    if checked["stop"]:
        failed = [r.test_id for r in checked["results"] if r.severity == tests.STOP and not r.passed]
        log.error("stop-severity test failed (%s): nothing loaded", ", ".join(failed))
        return 1

    try:
        loaded = run_load(run_id)
    except load.FactCheckFailed as exc:
        log.error("stop-severity fact test failed (%s): facts not written", exc)
        return 1
    except Exception:
        log.exception("load failed")
        return 1
    log.info("dimensions: %s", ", ".join(f"{t} {n}" for t, n in loaded["dimensions"].items()))
    for table, c in loaded["facts"].items():
        log.info("%s: %d candidates -> %d inserted, %d updated, %d unchanged",
                 table, c["candidates"], c["inserted"], c["updated"], c["unchanged"])

    try:
        saved = run_watermark()
    except Exception:
        log.exception("watermark not saved: data is loaded, the next run re-reads a longer window")
        return 1
    log.info("watermarks: %s", ", ".join(f"{s} {v}" for s, v in sorted(saved.items())))

    # still to come: BR4-BR8 and the mart (Karim), run_log row (feat/pipeline-full)
    log.info("pipeline done")
    return 0


if __name__ == "__main__":
    sys.exit(main())
