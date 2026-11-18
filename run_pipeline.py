"""One command for the whole pipeline: extract -> transform -> test -> load.

Usage:
    python run_pipeline.py            incremental run (watermarks + overlap windows)
    python run_pipeline.py --full     full extraction of every source

Every run writes a log file to logs/ and one row to run_log
(start, end, status, rows extracted, loaded, quarantined).
"""
import argparse
import logging


def main() -> None:
    parser = argparse.ArgumentParser(description="Lebanese food price pipeline")
    parser.add_argument("--full", action="store_true", help="full extraction instead of incremental")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    logging.info("Pipeline skeleton (full=%s): stages not implemented yet.", args.full)
    # 1. extract   src/extract/{wfp,worldbank,rtp_fx,hapi_ipc}.py  -> data/raw/ + manifest
    # 2. transform src/transform/stg_*.py, rules.py, marts.py       -> staging tables
    # 3. test      src/quality/tests.py                              -> quarantine, row accounting
    # 4. load      src/load/load.py                                  -> DuckDB warehouse
    # 5. watermark saved only after a successful load


if __name__ == "__main__":
    main()
