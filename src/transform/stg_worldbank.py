"""Staging model for World Bank indicators: one row per year with both indicators, and the yearly
CPI index (2019 = 100) that ind_year is loaded from (D8).

Source: the latest pull of each indicator (every page of it), data/raw/worldbank/...
    FP.CPI.TOTL.ZG  consumer price inflation, annual %   -> cpi_inflation_pct
    PA.NUS.FCRF     official exchange rate, LBP per USD  -> official_fx (context only, never used to convert, D5)

CPI index: 2019 = 100; later years multiply by (1 + inflation / 100), earlier years divide by the
following year's factor. A missing inflation value breaks the chain, so years beyond the gap get NULL.

Columns of stg_worldbank (same as ind_year): year, cpi_inflation_pct, cpi_index_2019, official_fx
"""

from __future__ import annotations

import json
import logging
import math

import pandas as pd

from src.transform import raw

SOURCE = "worldbank"
INDICATORS = {"FP.CPI.TOTL.ZG": "cpi_inflation_pct", "PA.NUS.FCRF": "official_fx"}
BASE_YEAR = 2019
TABLE = "stg_worldbank"

log = logging.getLogger(__name__)


def records(pages: list) -> list[dict]:
    """Flatten World Bank pages ([metadata, rows] each) into (indicator, year, value) records."""
    out = []
    for page in pages:
        if not isinstance(page, list) or len(page) < 2 or page[1] is None:
            continue
        for row in page[1]:
            out.append({"indicator": row["indicator"]["id"], "year": int(row["date"]), "value": row["value"]})
    return out


def cpi_index(inflation: pd.Series, base_year: int = BASE_YEAR) -> pd.Series:
    """Chain yearly inflation (%) into an index with base_year = 100. Index: year."""
    infl = inflation.sort_index()
    index = pd.Series(math.nan, index=infl.index, dtype=float)
    if base_year not in index.index:
        return index
    index[base_year] = 100.0
    years = list(index.index)
    i0 = years.index(base_year)
    for i in range(i0 + 1, len(years)):            # forward: needs this year's inflation
        prev, y = years[i - 1], years[i]
        if y != prev + 1 or pd.isna(infl[y]) or pd.isna(index[prev]):
            break
        index[y] = index[prev] * (1 + infl[y] / 100)
    for i in range(i0 - 1, -1, -1):                # backward: needs the next year's inflation
        y, nxt = years[i], years[i + 1]
        if nxt != y + 1 or pd.isna(infl[nxt]) or pd.isna(index[nxt]):
            break
        index[y] = index[nxt] / (1 + infl[nxt] / 100)
    return index


def transform(recs: list[dict]) -> pd.DataFrame:
    long = pd.DataFrame(recs, columns=["indicator", "year", "value"])
    long = long[long["indicator"].isin(INDICATORS)].drop_duplicates(["indicator", "year"], keep="first")
    long["value"] = pd.to_numeric(long["value"], errors="coerce")
    wide = long.pivot(index="year", columns="indicator", values="value").rename(columns=INDICATORS)
    wide = wide.reindex(columns=list(INDICATORS.values()))
    if wide.empty:
        return pd.DataFrame(columns=["year", "cpi_inflation_pct", "cpi_index_2019", "official_fx"])
    wide = wide.reindex(range(int(wide.index.min()), int(wide.index.max()) + 1))
    wide["cpi_index_2019"] = cpi_index(wide["cpi_inflation_pct"])
    wide = wide.dropna(how="all", subset=["cpi_inflation_pct", "official_fx"])
    out = wide.reset_index().rename(columns={"index": "year"})
    out["year"] = out["year"].astype("int32")
    return out[["year", "cpi_inflation_pct", "cpi_index_2019", "official_fx"]]


def build(con, manifest=None, root=None) -> int:
    pages = []
    for code in INDICATORS:
        for path in raw.latest_batch(SOURCE, f"LBN_{code}", manifest, root):
            pages.append(json.loads(path.read_text(encoding="utf-8")))
    recs = records(pages)
    out = transform(recs)
    log.info("%s: %d records -> %d years", TABLE, len(recs), len(out))
    return raw.write_staging(con, TABLE, out)
