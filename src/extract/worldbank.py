"""Extract World Bank indicators for Lebanon through the Indicators API (JSON).

Indicators (plan, D8):
- FP.CPI.TOTL.ZG  inflation, consumer prices (annual %)
- PA.NUS.FCRF     official exchange rate (LCU per USD, period average): context only, never used to convert

Pagination: the API returns [metadata, records]; metadata holds `page`, `pages`, `per_page`, `total`.
We request page 1, read `pages`, and loop until the last page. Each page is saved untouched as its
own raw file, so a failure halfway loses nothing already fetched.

Full reload every run: the data is small (one value per year) and revised values replace old ones
when loading.

Run:  python -m src.extract.worldbank
"""

from __future__ import annotations

import os

import argparse
import logging
import time

from src.extract import common

# WORLDBANK_API_URL is unset in normal use; the "source down" failure drill points it at a closed port.
API = os.getenv("WORLDBANK_API_URL") or "https://api.worldbank.org/v2/country/LBN/indicator"
INDICATORS = {"FP.CPI.TOTL.ZG": "cpi_inflation_pct", "PA.NUS.FCRF": "official_fx_lcu_per_usd"}
SOURCE = "worldbank"
PER_PAGE = 50   # small on purpose: about 66 years per indicator means 2 pages, so paging is exercised
PAUSE_SECONDS = 0.5

log = logging.getLogger(__name__)


def fetch_indicator(code: str, per_page: int = PER_PAGE) -> int:
    """Fetch every page of one indicator, saving each page raw. Returns the number of records."""
    url = f"{API}/{code}"
    page, pages, total = 1, 1, 0
    while page <= pages:
        response = common.get(url, params={"format": "json", "per_page": per_page, "page": page})
        body = response.json()
        if not isinstance(body, list) or len(body) < 2:
            # errors come back as [{"message": [...]}] with HTTP 200
            raise RuntimeError(f"World Bank API error for {code}: {body}")
        meta, records = body[0], body[1] or []
        pages = int(meta.get("pages") or 1)
        common.save_raw(SOURCE, f"LBN_{code}_p{page}.json", response.content, response.url, len(records))
        total += len(records)
        log.info("%s page %d/%d: %d records", code, page, pages, len(records))
        page += 1
        if page <= pages:
            common._sleep(PAUSE_SECONDS)  # politeness between pages
    return total


def extract(full: bool = True) -> int:
    """Fetch all indicators (always a full reload). Returns the number of records saved."""
    return sum(fetch_indicator(code) for code in INDICATORS)


def main() -> None:
    argparse.ArgumentParser(description="Extract World Bank indicators for Lebanon").parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    print(f"World Bank: {extract()} records saved")


if __name__ == "__main__":
    main()
