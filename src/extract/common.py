"""Shared extraction helpers.

- Honest User-Agent with a contact address (CONTACT_EMAIL in .env)
- HTTP GET with retries, exponential backoff and HTTP 429 handling
- Raw writer: saves each response exactly as received to data/raw/<source>/<date>/
- Manifest line per file: source, URL, retrieved time (UTC), record count, bytes, SHA-256
- HDX helper: find a dataset's files through the CKAN API (never hard-coded URLs)
"""

from __future__ import annotations

import csv
import hashlib
import logging
import os
import time
from datetime import datetime, timezone
from pathlib import Path

import requests
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "data"
RAW = DATA / "raw"
MANIFEST = RAW / "manifest.csv"
WAREHOUSE = DATA / "warehouse.duckdb"
LOGS = ROOT / "logs"

load_dotenv(ROOT / ".env")

CONTACT = os.getenv("CONTACT_EMAIL", "")
USER_AGENT = f"DSC620-LAU-student-project (course project; contact: {CONTACT})"
TIMEOUT = 60
HDX_API = "https://data.humdata.org/api/3/action"
HAPI_API = "https://hapi.humdata.org/api/v2"

MAX_RETRIES = 4          # retries after the first attempt
BACKOFF_SECONDS = 1.0    # 1 s, 2 s, 4 s, 8 s
MAX_WAIT_SECONDS = 60    # cap for Retry-After and backoff
RETRY_STATUS = {429, 500, 502, 503, 504}

MANIFEST_COLUMNS = ["source", "url", "retrieved_at_utc", "records", "bytes", "sha256", "file"]

log = logging.getLogger(__name__)

SESSION = requests.Session()
SESSION.headers["User-Agent"] = USER_AGENT

_sleep = time.sleep  # replaced in unit tests


def now_utc() -> str:
    """Current UTC time as ISO 8601, to the second."""
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _wait_seconds(response: requests.Response | None, attempt: int, backoff: float) -> float:
    """Seconds to wait before the next try: Retry-After if the server sent it, else exponential backoff."""
    if response is not None:
        retry_after = response.headers.get("Retry-After")
        if retry_after and retry_after.strip().isdigit():
            return min(float(retry_after), MAX_WAIT_SECONDS)
    return min(backoff * (2 ** attempt), MAX_WAIT_SECONDS)


def get(url: str, params: dict | None = None, *, max_retries: int = MAX_RETRIES,
        backoff: float = BACKOFF_SECONDS, session: requests.Session | None = None,
        **kwargs) -> requests.Response:
    """HTTP GET with retries.

    - 2xx/3xx: return the response.
    - 429 and 5xx, timeouts, connection errors: wait (Retry-After or exponential backoff), then retry.
    - Any other 4xx: our request is wrong, so fail at once with the server's message; retrying cannot fix it.
    """
    session = session or SESSION
    kwargs.setdefault("timeout", TIMEOUT)
    last_error: Exception | None = None

    for attempt in range(max_retries + 1):
        response = None
        try:
            response = session.get(url, params=params, **kwargs)
        except (requests.ConnectionError, requests.Timeout) as exc:
            last_error = exc
            log.warning("GET %s failed (%s), attempt %d", url, exc.__class__.__name__, attempt + 1)
        else:
            if response.status_code < 400:
                return response
            if response.status_code not in RETRY_STATUS:
                raise requests.HTTPError(
                    f"{response.status_code} for {url}: {response.text.strip()[:300]}",
                    response=response,
                )
            last_error = requests.HTTPError(f"{response.status_code} for {url}", response=response)
            log.warning("GET %s returned %d, attempt %d", url, response.status_code, attempt + 1)

        if attempt < max_retries:
            _sleep(_wait_seconds(response, attempt, backoff))

    raise last_error  # type: ignore[misc]


def save_raw(source: str, name: str, content: bytes | str, url: str, n_records: int) -> Path:
    """Save a response exactly as received and append one line to the manifest.

    The file goes to data/raw/<source>/<YYYY-MM-DD>/<stem>_<HHMMSS>Z<suffix>, so a re-run never
    overwrites an earlier response.
    """
    data = content.encode("utf-8") if isinstance(content, str) else content
    stamp = datetime.now(timezone.utc)
    stem, suffix = Path(name).stem, Path(name).suffix
    path = RAW / source / stamp.strftime("%Y-%m-%d") / f"{stem}_{stamp.strftime('%H%M%S')}Z{suffix}"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)

    new_manifest = not MANIFEST.exists()
    MANIFEST.parent.mkdir(parents=True, exist_ok=True)
    with open(MANIFEST, "a", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        if new_manifest:
            writer.writerow(MANIFEST_COLUMNS)
        writer.writerow([
            source, url, stamp.isoformat(timespec="seconds"), n_records, len(data),
            hashlib.sha256(data).hexdigest(), path.relative_to(ROOT).as_posix(),
        ])
    log.info("saved %s (%d records, %d bytes)", path.name, n_records, len(data))
    return path


def hdx_resources(dataset_id: str) -> list[dict]:
    """List a dataset's files through the HDX CKAN API (package_show)."""
    response = get(f"{HDX_API}/package_show", params={"id": dataset_id})
    return response.json()["result"]["resources"]
