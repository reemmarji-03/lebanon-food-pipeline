"""Extract WFP food prices for Lebanon.

File (CSV) located through the HDX CKAN API (package_show, dataset id
wfp-food-prices-for-lebanon), never a hard-coded URL. The dataset holds two CSVs:
- "Lebanon - Food Prices": one row per market, commodity, unit, price type and month
- "Lebanon - Markets": market list with governorate, district and coordinates (feeds seeds/map_market.csv)

Both are saved untouched to data/raw/wfp/<date>/ with a manifest line each.

Incremental: a file is downloaded again only when HDX reports a new `last_modified` for it
(kept in data/state/hdx_last_modified.json). The month watermark and 3-month overlap are applied
later, when staging loads the file (see src/extract/watermark.py). `--full` forces a download.

Run:  python -m src.extract.wfp [--full]
"""

from __future__ import annotations

import argparse
import csv
import io
import json
import logging

from src.extract import common

DATASET_ID = "wfp-food-prices-for-lebanon"
SOURCE = "wfp"
# HDX resource name keyword -> name of the raw file we save
FILES = {"price": "prices.csv", "market": "markets.csv"}

log = logging.getLogger(__name__)


def _state_path():
    return common.DATA / "state" / "hdx_last_modified.json"


def _read_state() -> dict:
    path = _state_path()
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}


def _write_state(state: dict) -> None:
    path = _state_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(state, indent=2, sort_keys=True), encoding="utf-8")


def count_records(content: bytes) -> int:
    """Data rows in an HDX CSV: excludes the header and the HXL tag row (#date, #adm1+name ...)."""
    reader = csv.reader(io.StringIO(content.decode("utf-8-sig")))
    next(reader, None)  # header
    return sum(1 for row in reader if row and not row[0].startswith("#"))


def select_resources(resources: list[dict]) -> dict[str, dict]:
    """Pick the prices and markets CSVs from the dataset's resources, keyed by our file name."""
    chosen = {}
    for res in resources:
        name = str(res.get("name", "")).lower()
        url = str(res.get("download_url") or res.get("url") or "").lower()
        if str(res.get("format", "")).upper() != "CSV" or "quick" in name or "_qc" in url:
            continue
        for keyword, filename in FILES.items():
            if keyword in name and filename not in chosen:
                chosen[filename] = res
    if "prices.csv" not in chosen:
        raise RuntimeError(f"No WFP prices CSV found in HDX dataset {DATASET_ID}")
    return chosen


def extract(full: bool = False) -> int:
    """Download the WFP CSVs that changed on HDX (all of them with full=True).

    Returns the number of records saved in this run (0 when nothing changed).
    """
    state = _read_state()
    saved = 0
    for filename, res in select_resources(common.hdx_resources(DATASET_ID)).items():
        key = f"{SOURCE}/{filename}"
        modified = res.get("last_modified") or res.get("metadata_modified")
        if not full and modified and state.get(key) == modified:
            log.info("%s unchanged on HDX since %s: skipped", filename, modified)
            continue
        url = res.get("download_url") or res["url"]
        content = common.get(url).content
        n = count_records(content)
        common.save_raw(SOURCE, filename, content, url, n)
        state[key] = modified
        saved += n
        log.info("%s: %d records", filename, n)
    _write_state(state)
    return saved


def main() -> None:
    parser = argparse.ArgumentParser(description="Extract WFP food prices for Lebanon from HDX")
    parser.add_argument("--full", action="store_true", help="download even if HDX reports no change")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    n = extract(full=args.full)
    print(f"WFP: {n} records saved")


if __name__ == "__main__":
    main()
