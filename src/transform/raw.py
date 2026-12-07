"""Find the raw files staging should read, using data/raw/manifest.csv.

Every extraction writes a new raw file (a re-run never overwrites), so a source can have many copies.
Staging reads the **latest batch** per file stem: the newest page 1 and every later page saved with it.

    prices_161638Z.csv                     stem "prices"
    LBN_FP.CPI.TOTL.ZG_p2_163809Z.json     stem "LBN_FP.CPI.TOTL.ZG", page 2
    LBN_food_security_p1_123021Z.json      stem "LBN_food_security", page 1
"""

from __future__ import annotations

import re
from pathlib import Path

import pandas as pd

from src.extract import common

# <stem>[_p<page>]_<HHMMSS>Z.<ext>
_NAME = re.compile(r"^(?P<stem>.+?)(?:_p(?P<page>\d+))?_(?P<time>\d{6})Z\.[A-Za-z0-9]+$")


class SchemaDrift(ValueError):
    """A raw file no longer has the columns (or fields) staging relies on: the source changed its format.
    Raised before any transformation, so the run stops at staging with this message instead of a KeyError
    deep in the code, and nothing reaches the warehouse."""


def require_columns(columns, required, what: str) -> None:
    """Raise SchemaDrift naming the missing columns, if any of `required` is not in `columns`."""
    have = list(columns)
    missing = [c for c in required if c not in have]
    if missing:
        raise SchemaDrift(f"{what}: the source changed its format, missing column(s) {missing}; "
                          f"found {have}")


def parse_name(file_name: str) -> tuple[str, int]:
    """(stem, page) of a raw file name; files without a page are page 1."""
    m = _NAME.match(Path(file_name).name)
    if not m:
        raise ValueError(f"not a raw file name: {file_name}")
    return m["stem"], int(m["page"] or 1)


def read_manifest(manifest: Path | None = None) -> pd.DataFrame:
    path = manifest or common.MANIFEST
    if not Path(path).exists():
        return pd.DataFrame(columns=common.MANIFEST_COLUMNS)
    df = pd.read_csv(path, dtype=str, keep_default_na=False)
    df["retrieved"] = pd.to_datetime(df["retrieved_at_utc"], utc=True)
    parsed = df["file"].map(parse_name)
    df["stem"] = parsed.str[0]
    df["page"] = parsed.str[1]
    return df


def latest_batch(source: str, stem: str, manifest: Path | None = None,
                 root: Path | None = None) -> list[Path]:
    """Paths of the newest pull of one file stem, pages in order.

    The batch starts at the newest page 1; later pages of the same stem saved at or after it belong
    to the batch. Raises FileNotFoundError if the source was never extracted.
    """
    df = read_manifest(manifest)
    rows = df[(df["source"] == source) & (df["stem"] == stem)]
    firsts = rows[rows["page"] == 1]
    if firsts.empty:
        raise FileNotFoundError(f"no raw file for {source}/{stem} in the manifest: run the extractor first")
    start = firsts["retrieved"].max()
    batch = rows[rows["retrieved"] >= start].sort_values(["page", "retrieved"])
    batch = batch.drop_duplicates("page", keep="first")
    base = root or common.ROOT
    paths = [base / f for f in batch["file"]]
    missing = [str(p) for p in paths if not p.exists()]
    if missing:
        raise FileNotFoundError(f"manifest lists files that are not on disk: {missing}")
    return paths


def write_staging(con, table: str, df: pd.DataFrame) -> int:
    """Rebuild one stg_* table from a DataFrame (staging is recomputed every run). Returns rows."""
    con.register("_stg_rows", df)
    try:
        con.execute(f"CREATE OR REPLACE TABLE {table} AS SELECT * FROM _stg_rows")
    finally:
        con.unregister("_stg_rows")
    return len(df)


def months_from(watermark: str | None, overlap_months: int) -> pd.Period | None:
    """First month to stage for an incremental run: watermark month minus the overlap; None = all."""
    if not watermark:
        return None
    return pd.Period(str(watermark)[:7], freq="M") - overlap_months


def latest_file(source: str, stem: str, manifest: Path | None = None, root: Path | None = None) -> Path:
    """The newest single-file pull (CSV sources: WFP, RTP)."""
    return latest_batch(source, stem, manifest, root)[0]
