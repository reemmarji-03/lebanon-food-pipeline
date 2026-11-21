"""Extract WFP food prices for Lebanon.

File (CSV) located through the HDX CKAN API (package_show, dataset id
wfp-food-prices-for-lebanon), never a hard-coded URL. The dataset holds two CSVs:
- "Lebanon - Food Prices": one row per market, commodity, unit, price type and month
- "Lebanon - Markets": market list with governorate, district and coordinates (feeds seeds/map_market.csv)

Both are saved untouched to data/raw/wfp/<date>/ with a manifest line each.

Incremental: a file is downloaded again only when HDX reports a new `last_modified` for it
(see common.extract_hdx_files). The month watermark and 3-month overlap are applied later,
when staging loads the file (see src/extract/watermark.py). `--full` forces a download.

Run:  python -m src.extract.wfp [--full]
"""

from __future__ import annotations

import argparse
import logging

from src.extract import common

DATASET_ID = "wfp-food-prices-for-lebanon"
SOURCE = "wfp"
# HDX resource name keyword -> name of the raw file we save
FILES = {"price": "prices.csv", "market": "markets.csv"}


def extract(full: bool = False) -> int:
    """Download the WFP CSVs that changed on HDX. Returns the number of records saved."""
    return common.extract_hdx_files(SOURCE, DATASET_ID, FILES, required=("prices.csv",), full=full)


def main() -> None:
    parser = argparse.ArgumentParser(description="Extract WFP food prices for Lebanon from HDX")
    parser.add_argument("--full", action="store_true", help="download even if HDX reports no change")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    print(f"WFP: {extract(full=args.full)} records saved")


if __name__ == "__main__":
    main()
