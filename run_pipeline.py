"""One command: extract -> transform -> test -> load, with a run log.

Usage: python run_pipeline.py [--full]
"""
import argparse
import logging


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--full", action="store_true", help="full extraction instead of incremental")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    logging.info("Pipeline skeleton (full=%s): steps not implemented yet.", args.full)
    # TODO: extract (wfp, worldbank, rtp) -> staging -> data tests/quarantine -> load -> run log


if __name__ == "__main__":
    main()
