"""Extract IPC acute food insecurity for Lebanon from HDX HAPI (JSON API).

Endpoint: /api/v2/food-security-nutrition-poverty/food-security, filtered on location_code=LBN.
Every request must carry `app_identifier` (HAPI_APP_IDENTIFIER in .env); HAPI refuses requests without it.

Pagination: `limit` / `offset`. The response is {"data": [...]} with no total count, so we keep
asking for the next offset until a page comes back with fewer than `limit` rows (an empty page
included). Each page is saved untouched as its own raw file, so a failure halfway loses nothing
already fetched.

Incremental (D15): `start_date` asks HAPI only for analyses starting on or after that date. The
watermark (latest analysis start) is read and saved by src/extract/watermark.py after a successful
load; this module only accepts the date. Revised analyses are handled by the upsert on
(area, period start, type, phase) when loading, so re-reading rows is safe.

Run:  python -m src.extract.hapi_ipc [--start-date YYYY-MM-DD]
"""

from __future__ import annotations

import argparse
import logging
import os
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from src.extract import common

ENDPOINT = f"{common.HAPI_API}/food-security-nutrition-poverty/food-security"
SOURCE = "hapi_ipc"
LOCATION = "LBN"
LIMIT = 1000          # HAPI's maximum page size; Lebanon has about 1,721 rows, so 2 pages
PAUSE_SECONDS = 0.5

log = logging.getLogger(__name__)


def app_identifier() -> str:
    """HAPI_APP_IDENTIFIER from the environment; fail before any request if it is missing."""
    value = os.getenv("HAPI_APP_IDENTIFIER", "").strip()
    if not value:
        raise RuntimeError(
            "HAPI_APP_IDENTIFIER is not set in .env; generate it once with HAPI's "
            "encode_app_identifier endpoint (see README)")
    return value


def redact(url: str) -> str:
    """Drop app_identifier from a URL so the manifest records the request without the key."""
    parts = urlsplit(url)
    query = [(k, v) for k, v in parse_qsl(parts.query) if k != "app_identifier"]
    return urlunsplit(parts._replace(query=urlencode(query)))


def fetch_pages(start_date: str | None = None, limit: int = LIMIT) -> int:
    """Fetch every page for Lebanon, saving each one raw. Returns the number of records."""
    params = {
        "app_identifier": app_identifier(),
        "location_code": LOCATION,
        "output_format": "json",
        "limit": limit,
    }
    if start_date:
        params["start_date"] = start_date

    offset, page, total = 0, 1, 0
    while True:
        response = common.get(ENDPOINT, params={**params, "offset": offset})
        body = response.json()
        if not isinstance(body, dict) or not isinstance(body.get("data"), list):
            raise RuntimeError(f"Unexpected HAPI response at offset {offset}: {str(body)[:300]}")
        rows = body["data"]
        common.save_raw(SOURCE, f"LBN_food_security_p{page}.json", response.content,
                        redact(response.url), len(rows))
        total += len(rows)
        log.info("page %d (offset %d): %d records", page, offset, len(rows))
        if len(rows) < limit:
            return total
        offset += limit
        page += 1
        common._sleep(PAUSE_SECONDS)  # politeness between pages


def extract(full: bool = False, start_date: str | None = None) -> int:
    """Fetch IPC rows; all of them with full=True or no start_date. Returns the number of records saved."""
    return fetch_pages(None if full else start_date)


def main() -> None:
    parser = argparse.ArgumentParser(description="Extract IPC food insecurity for Lebanon from HDX HAPI")
    parser.add_argument("--start-date", help="only analyses starting on or after this date (YYYY-MM-DD)")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    print(f"HAPI IPC: {extract(start_date=args.start_date)} records saved")


if __name__ == "__main__":
    main()
