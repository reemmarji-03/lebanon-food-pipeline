"""Shared extraction helpers.

- Honest User-Agent with a contact address (CONTACT_EMAIL in .env)
- HTTP GET with retries, exponential backoff and HTTP 429 handling
- Raw writer: saves each response exactly as received to data/raw/<source>/<date>/
- Manifest line per file: source, URL, retrieved time (UTC), record count, SHA-256
"""

import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "data"
RAW = DATA / "raw"
MANIFEST = RAW / "manifest.csv"
WAREHOUSE = DATA / "warehouse.duckdb"
LOGS = ROOT / "logs"

CONTACT = os.getenv("CONTACT_EMAIL", "")
USER_AGENT = f"DSC620-LAU-student-project (course project; contact: {CONTACT})"
TIMEOUT = 60
HDX_API = "https://data.humdata.org/api/3/action"
HAPI_API = "https://hapi.humdata.org/api/v2"

def get(url: str, **kwargs):
    """TODO"""
    raise NotImplementedError

def save_raw(source: str, name: str, content: bytes, url: str, n_records: int) -> Path:
    """TODO"""
    raise NotImplementedError
