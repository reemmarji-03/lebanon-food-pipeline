"""Read-only queries for the dashboard. The app reads only the DuckDB warehouse (plus the crisis-event labels
in seeds/crisis_events.csv, which are chart annotations, not data).

Every query opens a short read-only connection and closes it, so the pipeline can write between page
refreshes. All functions return pandas DataFrames; the figures are built in dashboard/app.py.
"""

from __future__ import annotations

from pathlib import Path

import pandas as pd

from src.extract import common
from src.load import load

WAREHOUSE: Path = common.WAREHOUSE
EVENTS = common.ROOT / "seeds" / "crisis_events.csv"
BASE_MONTH = 201901


def available() -> bool:
    return Path(WAREHOUSE).exists()


def query(sql: str, params: list | None = None) -> pd.DataFrame:
    con = load.open_db(WAREHOUSE, read_only=True)       # waits briefly if the pipeline is writing
    try:
        return con.execute(sql, params or []).df()
    finally:
        con.close()


def month_label(date_key: int) -> str:
    return pd.Period(f"{date_key // 100}-{date_key % 100:02d}", freq="M").strftime("%b %Y")


def to_date(date_key: pd.Series) -> pd.Series:
    return pd.to_datetime(date_key.astype(int).astype(str), format="%Y%m")


def areas() -> pd.DataFrame:
    """Governorates and districts for the filters (names from dim_geography)."""
    return query("""SELECT geo_key, level, district_name, governorate_name, governorate_pcode
                    FROM dim_geography WHERE level IN ('district', 'governorate')
                    ORDER BY governorate_name, district_name""")


def commodities() -> pd.DataFrame:
    return query("SELECT commodity_key, name_std, std_unit, in_basket FROM dim_commodity ORDER BY name_std")


def basket_index() -> pd.DataFrame:
    """mart_basket_index with a real date column."""
    df = query("SELECT * FROM mart_basket_index ORDER BY geo_key, date_key")
    return df.assign(date=to_date(df["date_key"]))


def fx_index() -> pd.DataFrame:
    """Market exchange rate per month (the rate used in fact_price, BR2) and as an index, Jan 2019 = 100."""
    df = query("""SELECT date_key, median(fx_rate_used) AS fx_rate FROM fact_price
                  WHERE fx_rate_used IS NOT NULL GROUP BY date_key ORDER BY date_key""")
    base = df.loc[df["date_key"] == BASE_MONTH, "fx_rate"]
    df["fx_index"] = 100 * df["fx_rate"] / base.iloc[0] if len(base) else float("nan")
    return df.assign(date=to_date(df["date_key"]))


def cpi_index() -> pd.DataFrame:
    """Yearly CPI index (2019 = 100) from ind_year, placed at mid-year: it is yearly data (D8)."""
    df = query("SELECT year, cpi_index_2019 FROM ind_year WHERE cpi_index_2019 IS NOT NULL ORDER BY year")
    return df.assign(date=pd.to_datetime(df["year"].astype(str) + "-07-01"))


def item_prices(geo_keys: list[str], commodity_keys: list[str]) -> pd.DataFrame:
    """Median price per month of the chosen items over the markets of the chosen areas (district or
    governorate P-codes; empty list = all markets)."""
    if not commodity_keys:
        return pd.DataFrame(columns=["commodity_key", "date_key", "price_lbp_std", "price_usd_std", "date"])
    where = "f.commodity_key IN (SELECT unnest(?))"
    params: list = [commodity_keys]
    if geo_keys:
        where += " AND (g.district_pcode IN (SELECT unnest(?)) OR g.governorate_pcode IN (SELECT unnest(?)))"
        params += [geo_keys, geo_keys]
    df = query(f"""SELECT f.commodity_key, f.date_key, median(f.price_lbp_std) AS price_lbp_std,
                          median(f.price_usd_std) AS price_usd_std
                   FROM fact_price f JOIN dim_geography g ON g.geo_key = f.geo_key
                   WHERE {where} GROUP BY ALL ORDER BY 1, 2""", params)
    return df.assign(date=to_date(df["date_key"]))


def ipc_share() -> pd.DataFrame:
    df = query("SELECT * FROM mart_ipc_share ORDER BY period_start, geo_key")
    return df.assign(period_start=pd.to_datetime(df["period_start"]), period_end=pd.to_datetime(df["period_end"]))


def affordability() -> pd.DataFrame:
    df = query("""SELECT m.*, g.lat, g.lon, d.governorate_pcode
                  FROM mart_affordability_vs_ipc m
                  JOIN dim_geography d ON d.geo_key = m.district_pcode
                  LEFT JOIN (SELECT district_pcode, avg(lat) AS lat, avg(lon) AS lon FROM dim_geography
                             WHERE level = 'market' GROUP BY 1) g ON g.district_pcode = m.district_pcode
                  ORDER BY m.analysis_key, m.district_pcode""")
    return df.assign(period_start=pd.to_datetime(df["period_start"]))


def district_positions() -> pd.DataFrame:
    """One point per district: the mean position of its WFP markets (no boundary files needed)."""
    return query("""SELECT d.geo_key, d.district_name, d.governorate_name, d.governorate_pcode,
                           avg(m.lat) AS lat, avg(m.lon) AS lon
                    FROM dim_geography d JOIN dim_geography m ON m.level = 'market' AND m.district_pcode = d.geo_key
                    WHERE d.level = 'district' GROUP BY ALL""")


def crisis_events() -> pd.DataFrame:
    df = pd.read_csv(EVENTS, dtype=str)
    return df.assign(date=pd.to_datetime(df["event_date"]))


def run_log(limit: int = 20) -> pd.DataFrame:
    return query(f"""SELECT run_id, status, full_run, started_at, ended_at, rows_extracted, rows_loaded,
                            rows_quarantined, error FROM run_log ORDER BY started_at DESC LIMIT {int(limit)}""")


def quarantine_counts() -> pd.DataFrame:
    return query("""SELECT source, test_id, count(*) AS n_rows, any_value(reason) AS example_reason
                    FROM quarantine GROUP BY ALL ORDER BY n_rows DESC""")


# ----------------------------------------------------------------------------------------- added Nov 28

GEOJSON = Path(__file__).with_name("assets") / "lbn_adm1.geojson"   # geoBoundaries LBN ADM1 (CC BY 4.0)
SPLIT_REGION = {"LB34": "Keserwan-Jbeil", "LB35": "Keserwan-Jbeil"}   # districts of the 9th governorate (2017)


def official_fx() -> pd.DataFrame:
    """Official LBP/USD rate per year (World Bank PA.NUS.FCRF, ind_year): context only, never used to convert."""
    return query("SELECT year, official_fx FROM ind_year WHERE official_fx IS NOT NULL ORDER BY year")


def ipc_phases_by_region(analysis_key: str) -> pd.DataFrame:
    """Population per IPC phase for each of the 9 governorates in the boundary file, for one analysis.

    The boundary file has Keserwan-Jbeil (created 2017) as its own governorate; our data puts its two
    districts (Jbeil LB34, Kesrwane LB35) in Mount Lebanon. Summing district rows by region gives both
    shapes a real value. Merged IPC areas already mapped to a governorate (D12) count in that governorate.
    Columns: region, phase ('1'..'5'), population, pop_analysed, n_areas.
    """
    rows = query("""
        SELECT f.geo_key, g.level, g.governorate_name, f.ipc_phase, f.population_in_phase, f.population_analysed
        FROM fact_food_insecurity f JOIN dim_geography g ON g.geo_key = f.geo_key
        WHERE f.analysis_key = ? AND g.level IN ('district', 'governorate')
          AND f.ipc_phase IN ('1', '2', '3', '4', '5')""", [analysis_key])
    if rows.empty:
        return pd.DataFrame(columns=["region", "phase", "population", "pop_analysed", "n_areas"])
    rows["region"] = rows["geo_key"].map(SPLIT_REGION).fillna(rows["governorate_name"])
    analysed = rows.groupby(["region", "geo_key"])["population_analysed"].max().groupby("region").sum()
    areas = rows.groupby("region")["geo_key"].nunique()
    out = rows.groupby(["region", "ipc_phase"])["population_in_phase"].sum().reset_index()
    out = out.rename(columns={"ipc_phase": "phase", "population_in_phase": "population"})
    return out.assign(pop_analysed=out["region"].map(analysed), n_areas=out["region"].map(areas))


def item_prices_national() -> pd.DataFrame:
    """Median price per item and month over all markets, with the item's name and category."""
    df = query("""SELECT f.commodity_key, c.name_std, c.category, c.std_unit, f.date_key,
                         median(f.price_lbp_std) AS price_lbp_std, median(f.price_usd_std) AS price_usd_std
                  FROM fact_price f JOIN dim_commodity c USING (commodity_key)
                  GROUP BY ALL ORDER BY 1, 5""")
    return df.assign(date=to_date(df["date_key"]))


def boundaries() -> dict:
    import json
    return json.loads(GEOJSON.read_text(encoding="utf-8"))
