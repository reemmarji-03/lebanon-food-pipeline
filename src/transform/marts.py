"""Marts: the tables the dashboard reads, rebuilt every run from the fact tables (never from staging:
an incremental run stages only its overlap window, while the facts hold every month loaded).

    mart_basket_index          BR4: chain-linked basket index per district, governorate and country, monthly
    mart_ipc_share             BR5, BR6: Phase 3+ share per area and IPC analysis
    mart_affordability_vs_ipc  BR7, BR8 + BR5: one district per current IPC analysis

Each table is rebuilt from its schema.sql definition (load.replace_table), all three in one transaction.
Deterministic: the same facts give identical marts, so the idempotency test covers them. Inputs are read in
a fixed order and stored values rounded to DECIMALS places: floating-point sums depend on the order of the
terms, and without both the last digits changed between two runs on the same facts.
Row counts are logged at every step.

Run:  python -m src.transform.marts     rebuilds the marts in data/warehouse.duckdb from the facts
"""

from __future__ import annotations

import logging

import pandas as pd
import yaml

from src.load import load
from src.transform import rules

log = logging.getLogger(__name__)

BASKET_COLUMNS = ["geo_key", "level", "date_key", "basket", "index_lbp", "index_usd", "n_items", "n_districts"]
SHARE_COLUMNS = ["geo_key", "level", "analysis_key", "period_start", "period_end", "ipc_type", "phase3plus_pop",
                 "pop_analysed", "phase3plus_share", "n_areas", "method"]
MART_COLUMNS = ["district_pcode", "analysis_key", "period_start", "period_end", "district_name", "governorate_name",
                "basket_index_at_ipc", "basket_rise_pct", "n_months", "phase3plus_share", "phase3plus_pop",
                "pop_analysed", "n_basket_items"]


def basket_config(config_path=None) -> rules.Basket:
    path = config_path or load.BASKET_CONFIG
    return rules.Basket.from_config(yaml.safe_load(path.read_text(encoding="utf-8")))


def district_prices(con) -> pd.DataFrame:
    """One price per district, commodity and month: the median of the district's markets (Baabda has two)."""
    return con.execute("""
        SELECT g.district_pcode AS geo_key, f.commodity_key, f.date_key,
               median(f.price_lbp_std) AS price_lbp_std, median(f.price_usd_std) AS price_usd_std,
               count(*) AS n_markets
        FROM fact_price f JOIN dim_geography g ON g.geo_key = f.geo_key AND g.level = 'market'
        GROUP BY ALL
        ORDER BY geo_key, commodity_key, date_key""").df()


def build_basket_index(con, basket: rules.Basket) -> pd.DataFrame:
    prices = district_prices(con)
    usd = rules.br4_basket_index(prices, basket, "price_usd_std")
    lbp = rules.br4_basket_index(prices, basket, "price_lbp_std")
    key = ["geo_key", "date_key", "basket"]
    d = usd.rename(columns={"index": "index_usd"}).merge(
        lbp.rename(columns={"index": "index_lbp", "n_items": "n_items_lbp"}), on=key, how="outer")
    d["n_items"] = d["n_items"].fillna(d["n_items_lbp"]).astype(int)
    d = d.drop(columns="n_items_lbp").assign(level="district", n_districts=1)
    geo = con.execute("SELECT district_pcode, governorate_pcode FROM dim_geography WHERE level = 'district'").df()
    out = pd.concat([d, rules.br4_rollup(d, geo)], ignore_index=True)[BASKET_COLUMNS]
    log.info("mart_basket_index: %d district prices -> %d district-months, %d rows with governorates and country",
             len(prices), len(d), len(out))
    return out.sort_values(["level", "geo_key", "date_key"]).reset_index(drop=True)


def build_ipc_share(con) -> pd.DataFrame:
    ipc = con.execute("SELECT analysis_key, geo_key, ipc_phase, population_in_phase, population_analysed "
                      "FROM fact_food_insecurity ORDER BY analysis_key, geo_key, ipc_phase").df()
    geo = con.execute("SELECT geo_key, level, governorate_pcode FROM dim_geography").df()
    analyses = con.execute("SELECT analysis_key, period_start, period_end, ipc_type FROM dim_ipc_analysis").df()
    shares = rules.br5_phase3plus(ipc)
    levels = geo.set_index("geo_key")["level"]
    reported = shares.assign(level=shares["geo_key"].map(levels), n_areas=1, method="reported")
    # governorate rows in the fact are merged parts of a governorate (D12), not the whole of it: they are
    # used inside the BR6 roll-up, never shown on their own
    reported = reported[reported["level"].isin(["district", "national"])]
    rolled = rules.br6_governorate_rollup(shares, geo).assign(level="governorate", method="rollup")
    out = pd.concat([reported, rolled], ignore_index=True).merge(analyses, on="analysis_key", how="left")
    for c in ["phase3plus_pop", "pop_analysed"]:
        out[c] = out[c].round().astype("Int64")
    log.info("mart_ipc_share: %d fact rows -> %d reported + %d governorate roll-ups", len(ipc), len(reported), len(rolled))
    return out[SHARE_COLUMNS].sort_values(["analysis_key", "level", "geo_key"]).reset_index(drop=True)


def build_affordability(con, index: pd.DataFrame, shares: pd.DataFrame) -> pd.DataFrame:
    current = shares[(shares["level"] == "district") & (shares["ipc_type"] == "current")]
    periods = current[["analysis_key", "period_start", "period_end"]].drop_duplicates()
    periods = periods.assign(start_key=pd.to_datetime(periods["period_start"]).dt.strftime("%Y%m").astype(int),
                             end_key=pd.to_datetime(periods["period_end"]).dt.strftime("%Y%m").astype(int))
    district_index = index[index["level"] == "district"]
    at_ipc = rules.br7_basket_at_analysis(district_index, periods[["analysis_key", "start_key", "end_key"]])
    names = con.execute("SELECT geo_key, district_name, governorate_name FROM dim_geography "
                        "WHERE level = 'district'").df()
    out = (current.merge(at_ipc, on=["geo_key", "analysis_key"], how="left")
           .merge(names, on="geo_key", how="left")
           .rename(columns={"geo_key": "district_pcode"}))
    out["basket_rise_pct"] = rules.br8_basket_rise(out["basket_index_at_ipc"])
    out["n_months"] = out["n_months"].astype("Int64")
    out["n_basket_items"] = out["n_basket_items"].astype("Int64")
    log.info("mart_affordability_vs_ipc: %d district-analyses, %d with a basket index",
             len(out), int(out["basket_index_at_ipc"].notna().sum()))
    return out[MART_COLUMNS].sort_values(["analysis_key", "district_pcode"]).reset_index(drop=True)


DECIMALS = 9


def _rounded(df: pd.DataFrame) -> pd.DataFrame:
    floats = df.select_dtypes("float").columns
    return df.assign(**{c: df[c].round(DECIMALS) for c in floats})


def build(con, config_path=None) -> dict[str, int]:
    """Rebuild the three marts from the facts in one transaction. Returns {table: rows}."""
    index = build_basket_index(con, basket_config(config_path))
    shares = build_ipc_share(con)
    mart = build_affordability(con, index, shares)
    frames = {"mart_basket_index": _rounded(index), "mart_ipc_share": _rounded(shares),
              "mart_affordability_vs_ipc": _rounded(mart)}
    con.execute("BEGIN TRANSACTION")
    try:
        counts = {table: load.replace_table(con, table, df) for table, df in frames.items()}
        con.execute("COMMIT")
    except Exception:
        con.execute("ROLLBACK")
        raise
    return counts


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    con = load.connect()
    load.apply_schema(con)
    for table, n in build(con).items():
        print(f"  {table:<28} {n:>8} rows")
    con.close()


if __name__ == "__main__":
    main()
