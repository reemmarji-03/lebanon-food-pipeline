"""Staging model for the RTP market exchange rate: one LBP/USD rate per month (BR2, T8).

Source: the latest RTP currency CSV (data/raw/rtp/...). Each month has one row per market and a
national "Market Average" row. The national row is the rate used (D5); a month without it falls
back to the median of the market rows, and `rate_source` says which one was used.

Columns of stg_rtp_fx:
    date_key INTEGER (YYYYMM), month_start DATE, fx_rate DOUBLE (LBP per USD),
    n_markets INTEGER (markets with a rate that month), rate_source VARCHAR
"""

from __future__ import annotations

import logging

import pandas as pd

from src.transform import raw

SOURCE, STEM = "rtp", "currency"
NATIONAL = "Market Average"
TABLE = "stg_rtp_fx"

log = logging.getLogger(__name__)


def transform(df: pd.DataFrame) -> pd.DataFrame:
    """Raw RTP rows (all text) -> one rate per month."""
    raw.require_columns(df.columns, ["DATES", "mkt_name", "exchange_rate_unofficial"], "RTP currency")
    df = df.rename(columns={"DATES": "date", "mkt_name": "market",
                            "exchange_rate_unofficial": "fx_rate"})[["date", "market", "fx_rate"]].copy()
    df["month"] = pd.to_datetime(df["date"], errors="coerce").dt.to_period("M")
    df["fx_rate"] = pd.to_numeric(df["fx_rate"], errors="coerce")
    df = df[df["month"].notna() & (df["fx_rate"] > 0)]

    national = df[df["market"] == NATIONAL].groupby("month")["fx_rate"].median()
    markets = df[df["market"] != NATIONAL].groupby("month")["fx_rate"].agg(["median", "count"])
    out = markets.join(national.rename("national"), how="outer").sort_index()
    out["rate_source"] = out["national"].notna().map({True: "market_average", False: "median_of_markets"})
    out["fx_rate"] = out["national"].fillna(out["median"])
    out = out[out["fx_rate"].notna()]
    months = pd.PeriodIndex(out.index, freq="M")
    return pd.DataFrame({
        "date_key": (months.year * 100 + months.month).astype("int32"),
        "month_start": months.to_timestamp().date,
        "fx_rate": out["fx_rate"].astype(float).values,
        "n_markets": out["count"].fillna(0).astype("int32").values,
        "rate_source": out["rate_source"].values,
    })


def build(con, manifest=None, root=None, since: pd.Period | None = None) -> int:
    """Stage the rates; with `since`, only months from `since` on (incremental run), else every month."""
    path = raw.latest_file(SOURCE, STEM, manifest, root)
    df = pd.read_csv(path, dtype=str, keep_default_na=False)
    out = transform(df)
    if since is not None:
        out = out[out["month_start"] >= since.start_time.date()].reset_index(drop=True)
    n_fallback = int((out["rate_source"] != "market_average").sum())
    log.info("%s: %d raw rows -> %d months (%d use the market median)", TABLE, len(df), len(out), n_fallback)
    return raw.write_staging(con, TABLE, out)
