"""Shared extraction helpers.

- Honest User-Agent with a contact address (CONTACT_EMAIL in .env)
- HTTP GET with retries, exponential backoff and HTTP 429 handling; a 202 or an empty body is not data
- Raw writer: saves each response exactly as received to data/raw/<source>/<date>/
- Manifest line per file: source, URL, retrieved time (UTC), record count, bytes, SHA-256
- HDX helpers: find a dataset's files through the CKAN API (never hard-coded URLs) and download
  the CSVs that changed since the last run (shared by the WFP and RTP extractors)
"""

from __future__ import annotations

import csv
import hashlib
import io
import json
import logging
import os
import time
from datetime import datetime, timezone
from pathlib import Path

import requests
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[2]
# PIPELINE_DATA_DIR / PIPELINE_LOGS_DIR move the whole data side (raw files, state, warehouse) and the logs to
# another folder. Unset in normal use. The failure drills (src/quality/drills.py) set them so a drill runs the
# real pipeline on a sandbox copy and never touches data/ or logs/.
DATA = Path(os.getenv("PIPELINE_DATA_DIR") or ROOT / "data")
RAW = DATA / "raw"
MANIFEST = RAW / "manifest.csv"
WAREHOUSE = DATA / "warehouse.duckdb"
LOGS = Path(os.getenv("PIPELINE_LOGS_DIR") or ROOT / "logs")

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


class NoDataResponse(requests.HTTPError):
    """The server kept answering without data (HTTP 202 Accepted, or a success code with an empty body)."""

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

    - 2xx/3xx with a body: return the response.
    - 202 Accepted, or any success code with an empty body: no data yet, so wait and retry like a 5xx; if it
      never comes, raise NoDataResponse. (HDX answered our client this way on Nov 25 2026; returning it as a
      success made every extractor crash on JSON parsing with an unhelpful message.)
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
                if response.status_code != 202 and response.content:
                    return response
                last_error = NoDataResponse(
                    f"{url} answered {response.status_code} "
                    f"{'Accepted' if response.status_code == 202 else 'with an empty body'} "
                    f"{attempt + 1} time(s) without data "
                    f"({response.headers.get('Content-Type', 'no content type')}). "
                    "The server did not send the data; it may be busy or limiting automated clients. Try again later.",
                    response=response,
                )
                log.warning("GET %s returned %d with no data, attempt %d", url, response.status_code, attempt + 1)
            elif response.status_code not in RETRY_STATUS:
                raise requests.HTTPError(
                    f"{response.status_code} for {url}: {response.text.strip()[:300]}",
                    response=response,
                )
            else:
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


def count_csv_records(content: bytes) -> int:
    """Data rows in a CSV: excludes the header and, for HDX files, the HXL tag row (#date, #adm1+name ...)."""
    reader = csv.reader(io.StringIO(content.decode("utf-8-sig")))
    next(reader, None)  # header
    return sum(1 for row in reader if row and not row[0].startswith("#"))


def _hdx_state_path() -> Path:
    return DATA / "state" / "hdx_last_modified.json"


def _read_hdx_state() -> dict:
    path = _hdx_state_path()
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}


def _write_hdx_state(state: dict) -> None:
    path = _hdx_state_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(state, indent=2, sort_keys=True), encoding="utf-8")


def select_hdx_csvs(resources: list[dict], files: dict[str, str]) -> dict[str, dict]:
    """Pick CSV resources whose name contains a keyword; `files` maps keyword -> raw file name.

    Quick-check copies ("quick" in the name, "_qc" in the URL) are ignored.
    """
    chosen = {}
    for res in resources:
        name = str(res.get("name", "")).lower()
        url = str(res.get("download_url") or res.get("url") or "").lower()
        if str(res.get("format", "")).upper() != "CSV" or "quick" in name or "_qc" in url:
            continue
        for keyword, filename in files.items():
            if keyword in name and filename not in chosen:
                chosen[filename] = res
    return chosen


def extract_hdx_files(source: str, dataset_id: str, files: dict[str, str], *,
                      required: tuple[str, ...] = (), full: bool = False) -> int:
    """Download an HDX dataset's CSVs that changed since the last run (all of them with full=True).

    A file is downloaded again only when HDX reports a new `last_modified` for it; the last value seen
    is kept in data/state/hdx_last_modified.json. Each download is saved untouched with save_raw().
    Returns the number of records saved in this run (0 when nothing changed).
    """
    chosen = select_hdx_csvs(hdx_resources(dataset_id), files)
    missing = [f for f in required if f not in chosen]
    if missing:
        raise RuntimeError(f"{', '.join(missing)} not found in HDX dataset {dataset_id}")

    state = _read_hdx_state()
    saved = 0
    for filename, res in chosen.items():
        key = f"{source}/{filename}"
        modified = res.get("last_modified") or res.get("metadata_modified")
        if not full and modified and state.get(key) == modified:
            log.info("%s unchanged on HDX since %s: skipped", filename, modified)
            continue
        url = res.get("download_url") or res["url"]
        content = get(url).content
        n = count_csv_records(content)
        save_raw(source, filename, content, url, n)
        state[key] = modified
        saved += n
        log.info("%s: %d records", filename, n)
    _write_hdx_state(state)
    return saved
