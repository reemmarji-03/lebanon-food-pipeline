"""Staging model for WFP prices (the six staging steps), plus BR1-BR3.

Source: the latest WFP prices CSV (data/raw/wfp/...), joined to the seeds and to stg_rtp_fx
(build stg_rtp_fx first).

1. rename       WFP names -> ours (price -> price_raw, unit -> unit_raw, usdprice -> usdprice_wfp, ...)
2. cast         date -> DATE, market_id -> INTEGER, prices -> DOUBLE; the HXL tag row ('#date') is dropped
3. standardise  commodity -> commodity_key (seeds/map_commodity.csv), unit -> quantity and std_unit
                (seeds/units.csv), market_id -> geo_key, district and governorate (seeds/map_market.csv)
4. placeholders '', 'NA', 'N/A', 'null', '-' -> NULL
5. latest       exact repeats of one natural key keep the last row in the file (count logged)
6. flag         exclude_reason says why a row will not reach fact_price (NULL = candidate for the fact):
                  not_observed        BR3 fails (aggregate, forecast, wholesale; D6)
                  commodity_excluded  include=false in map_commodity (WFP's own exchange rate)
                  unmapped_commodity  WFP name not in map_commodity
                  unknown_unit        unit not in units.csv, or its std_unit differs from the commodity's (D4)
                  unmapped_market     market_id not in map_market
                Missing values, price ranges and missing exchange rates are left to data tests T2, T4, T8,
                which quarantine them; staging keeps every row so rows in = rows loaded + rows quarantined.

Incremental: with `since` (a Period), only months from `since` on are staged (watermark minus the
3-month overlap, config/basket.yml); None stages everything.

Key columns: natural_key 'M<market_id>|<commodity_key or WFP name>|YYYY-MM', date_key, geo_key,
commodity_key, price_lbp_std (BR1), fx_rate, price_usd_std (BR2), is_observed (BR3), exclude_reason.
"""

from __future__ import annotations

import logging

import pandas as pd

from src.load import load
from src.transform import raw, rules

SOURCE, STEM = "wfp", "prices"
TABLE = "stg_wfp"
PLACEHOLDERS = ["", "NA", "N/A", "n/a", "null", "NULL", "None", "-", "--"]
REQUIRED = ["date", "market_id", "commodity", "category", "unit", "priceflag", "pricetype", "currency", "price",
            "usdprice"]
RAW_KEY = ["date", "market_id", "commodity_wfp", "unit_raw", "pricetype", "priceflag", "currency"]

log = logging.getLogger(__name__)


def transform(df: pd.DataFrame, fx: pd.DataFrame, seeds_dir=None, since: pd.Period | None = None) -> pd.DataFrame:
    """Raw WFP rows (all text) + stg_rtp_fx rows -> stg_wfp."""
    raw.require_columns(df.columns, REQUIRED, "WFP prices")
    # 1. rename
    df = df.rename(columns={"commodity": "commodity_wfp", "category": "category_wfp", "unit": "unit_raw",
                            "price": "price_raw", "usdprice": "usdprice_wfp", "market": "market_wfp",
                            "admin1": "admin1_wfp", "admin2": "admin2_wfp"}).copy()
    df["raw_line"] = range(2, len(df) + 2)          # line in the CSV file (line 1 is the header)
    df = df[~df["date"].astype(str).str.startswith("#")]   # HXL tag row

    # 4. placeholders -> NULL (before casting, so casts see real NULLs)
    df = df.replace(PLACEHOLDERS, None)

    # 2. cast
    df["date"] = pd.to_datetime(df["date"], errors="coerce", format="%Y-%m-%d")
    df["market_id"] = pd.to_numeric(df["market_id"], errors="coerce").astype("Int64")
    df["price_raw"] = pd.to_numeric(df["price_raw"], errors="coerce")
    df["usdprice_wfp"] = pd.to_numeric(df["usdprice_wfp"], errors="coerce")
    month = df["date"].dt.to_period("M")
    if since is not None:
        df = df[month.isna() | (month >= since)]
        month = df["date"].dt.to_period("M")
    df["date_key"] = (month.dt.year * 100 + month.dt.month).where(month.notna()).astype("Int64")

    # 5. latest version of each natural key
    before = len(df)
    df = df.drop_duplicates(RAW_KEY, keep="last")
    if len(df) < before:
        log.warning("%s: %d repeated raw keys, kept the last row of each", TABLE, before - len(df))

    # 3. standardise against the seeds
    com = load.read_seed("map_commodity.csv", seeds_dir)
    com["include"] = com["include"].str.lower() == "true"
    com = com.rename(columns={"wfp_name": "commodity_wfp", "std_unit": "commodity_std_unit"})
    units = load.read_seed("units.csv", seeds_dir).rename(columns={"unit": "unit_raw"})
    units["quantity"] = pd.to_numeric(units["quantity"], errors="coerce")
    mkt = load.read_seed("map_market.csv", seeds_dir)[
        ["market_id", "geo_key", "district_pcode", "governorate_pcode"]]
    mkt["market_id"] = mkt["market_id"].astype("Int64")

    df = df.merge(com[["commodity_wfp", "commodity_key", "commodity_std_unit", "include"]],
                  on="commodity_wfp", how="left")
    df = df.merge(units, on="unit_raw", how="left")
    df = df.merge(mkt, on="market_id", how="left")

    # BR1, BR2, BR3
    df["price_lbp_std"] = rules.br1_price_per_std_unit(df["price_raw"], df["quantity"])
    fx = fx[["date_key", "fx_rate"]].astype({"date_key": "Int64"})
    df = df.merge(fx, on="date_key", how="left")
    df["price_usd_std"] = rules.br2_usd(df["price_lbp_std"], df["fx_rate"])
    df["is_observed"] = rules.br3_is_observed(df["pricetype"], df["priceflag"])

    # 6. flag (first matching reason wins)
    reason = pd.Series(None, index=df.index, dtype=object)
    checks = [
        ("not_observed", ~df["is_observed"]),
        ("commodity_excluded", df["include"].eq(False)),
        ("unmapped_commodity", df["commodity_key"].isna() & df["include"].isna()),
        ("unknown_unit", df["quantity"].isna() | (df["std_unit"] != df["commodity_std_unit"])),
        ("unmapped_market", df["geo_key"].isna() & df["market_id"].notna()),
    ]
    for name, mask in checks:
        reason = reason.where(reason.notna() | ~mask.fillna(False).astype(bool), name)
    df["exclude_reason"] = reason

    key_item = df["commodity_key"].fillna(df["commodity_wfp"]).fillna("?")
    df["natural_key"] = ("M" + df["market_id"].astype("string").fillna("?") + "|" + key_item + "|"
                         + df["date"].dt.strftime("%Y-%m").fillna("?"))

    cols = ["natural_key", "date", "date_key", "market_id", "geo_key", "district_pcode", "governorate_pcode",
            "commodity_wfp", "commodity_key", "category_wfp", "unit_raw", "quantity", "std_unit",
            "pricetype", "priceflag", "currency", "price_raw", "usdprice_wfp", "price_lbp_std", "fx_rate",
            "price_usd_std", "is_observed", "exclude_reason", "raw_line"]
    out = df[cols].rename(columns={"quantity": "quantity_std"}).sort_values("raw_line").reset_index(drop=True)
    out["date"] = out["date"].dt.date
    return out


def build(con, manifest=None, root=None, seeds_dir=None, since: pd.Period | None = None) -> int:
    path = raw.latest_file(SOURCE, STEM, manifest, root)
    df = pd.read_csv(path, dtype=str, keep_default_na=False)
    fx = con.execute("SELECT date_key, fx_rate FROM stg_rtp_fx").df()
    out = transform(df, fx, seeds_dir, since)
    counts = out["exclude_reason"].fillna("candidate").value_counts().to_dict()
    log.info("%s: %d raw rows -> %d staged %s", TABLE, len(df), len(out), counts)
    return raw.write_staging(con, TABLE, out)
