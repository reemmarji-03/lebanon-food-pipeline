"""Extract the World Bank Real Time Prices exchange-rate file for Lebanon.

HDX dataset lebanon-real-time-prices (CC BY, updated every 14 days) has three CSVs: food, energy
and currency prices. We use only "Real Time Currency Prices for Lebanon": one row per market and
month (plus a "Market Average" national row), with the column `exchange_rate_unofficial` (LBP per USD).
It is the market rate used for every USD conversion (plan, D5 and BR2). The file also carries wage
columns (e.g. wage_non_qualified_labour) that may help the optional minimum-wage addition.

Saved untouched to data/raw/rtp/<date>/currency.csv; downloaded again only when HDX reports a change.

Run:  python -m src.extract.rtp_fx [--full]
"""

from __future__ import annotations

import argparse
import logging

from src.extract import common

DATASET_ID = "lebanon-real-time-prices"
SOURCE = "rtp"
FILES = {"currency": "currency.csv"}


def extract(full: bool = False) -> int:
    """Download the RTP currency CSV if it changed on HDX. Returns the number of records saved."""
    return common.extract_hdx_files(SOURCE, DATASET_ID, FILES, required=("currency.csv",), full=full)


def main() -> None:
    parser = argparse.ArgumentParser(description="Extract the RTP exchange-rate file for Lebanon from HDX")
    parser.add_argument("--full", action="store_true", help="download even if HDX reports no change")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    print(f"RTP exchange rate: {extract(full=args.full)} records saved")


if __name__ == "__main__":
    main()
