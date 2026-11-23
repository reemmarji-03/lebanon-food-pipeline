"""Load the DuckDB warehouse idempotently.

Dimensions and mart_* tables: CREATE OR REPLACE.
fact_price, fact_food_insecurity: INSERT OR REPLACE on their primary keys.
A second run must produce identical tables (tests/test_idempotency.py).

The table definitions live in schema.sql next to this file; apply_schema() runs it, and is safe to
call on every run because every statement is CREATE TABLE IF NOT EXISTS.

Dimensions loaded from the seeds (load_dimensions): dim_date, dim_commodity, dim_geography.
Each is rebuilt with CREATE OR REPLACE from its own schema.sql definition (keeps keys and CHECKs).

Run:  python -m src.load.load     creates data/warehouse.duckdb, loads the dimensions, prints row counts
"""

from __future__ import annotations

import logging
from datetime import date
from pathlib import Path

import duckdb
import pandas as pd
import yaml

from src.extract import common

log = logging.getLogger(__name__)

SCHEMA = Path(__file__).with_name("schema.sql")
SEEDS = common.ROOT / "seeds"
BASKET_CONFIG = common.ROOT / "config" / "basket.yml"
FIRST_MONTH = "2012-01"        # D1: load everything from 2012
PRE_CRISIS = "pre-crisis"      # crisis_phase before the first event in seeds/crisis_events.csv
GEO_COLUMNS = ["geo_key", "level", "market_id", "market_name", "district_name", "district_pcode",
               "governorate_name", "governorate_pcode", "lat", "lon"]

TABLES = [
    "dim_date", "dim_commodity", "dim_geography", "dim_ipc_analysis", "ind_year",
    "fact_price", "fact_food_insecurity", "mart_affordability_vs_ipc", "quarantine", "run_log",
]


def connect(path: Path | str | None = None) -> duckdb.DuckDBPyConnection:
    """Open the warehouse (data/warehouse.duckdb by default), creating the file if needed.

    Pass ":memory:" for a throwaway database in tests.
    """
    path = path or common.WAREHOUSE
    if str(path) != ":memory:":
        Path(path).parent.mkdir(parents=True, exist_ok=True)
    return duckdb.connect(str(path))


def apply_schema(con: duckdb.DuckDBPyConnection) -> list[str]:
    """Create any missing warehouse table; existing tables and their rows are left untouched.

    Returns the warehouse tables present afterwards, in the order of TABLES.
    """
    con.execute(SCHEMA.read_text(encoding="utf-8"))
    present = {row[0] for row in con.execute(
        "SELECT table_name FROM information_schema.tables WHERE table_schema = 'main'").fetchall()}
    missing = [t for t in TABLES if t not in present]
    if missing:
        raise RuntimeError(f"schema.sql did not create: {', '.join(missing)}")
    return [t for t in TABLES if t in present]


def main() -> None:
    """Create data/warehouse.duckdb with every table and load the dimensions from the seeds."""
    con = connect()
    tables = apply_schema(con)
    load_dimensions(con)
    for table in tables:
        n = con.execute(f"SELECT count(*) FROM {table}").fetchone()[0]
        print(f"  {table:<28} {n:>8} rows")
    con.close()
    print(f"Warehouse ready: {Path(common.WAREHOUSE).relative_to(common.ROOT)}")


def table_ddl(table: str) -> str:
    """The CREATE statement for one table in schema.sql, turned into CREATE OR REPLACE.

    Rebuilding a dimension from its own schema.sql definition keeps its primary key and CHECKs,
    which `CREATE OR REPLACE TABLE ... AS SELECT` would drop.
    """
    # Drop comments first (they contain semicolons), then split into statements.
    # schema.sql has no string literal containing "--", so cutting each line at "--" is safe.
    code_only = "\n".join(line.split("--", 1)[0].rstrip()
                          for line in SCHEMA.read_text(encoding="utf-8").splitlines())
    for code in code_only.split(";"):
        if f"CREATE TABLE IF NOT EXISTS {table} (" in code:
            return code.replace("CREATE TABLE IF NOT EXISTS", "CREATE OR REPLACE TABLE").strip()
    raise KeyError(f"{table} not found in {SCHEMA.name}")


def read_seed(name: str, seeds_dir: Path | None = None) -> pd.DataFrame:
    """A seed CSV as text columns; empty cells stay '' (not NaN) so the seeds read exactly as written."""
    return pd.read_csv((seeds_dir or SEEDS) / name, dtype=str, keep_default_na=False)


def basket_items(config_path: Path | None = None) -> set[str]:
    """Every commodity slug in either basket of config/basket.yml (chain-linked index, D2/BR4)."""
    config = yaml.safe_load((config_path or BASKET_CONFIG).read_text(encoding="utf-8"))
    return {item for items in config["baskets"].values() for item in items}


def build_dim_commodity(seeds_dir: Path | None = None, config_path: Path | None = None) -> pd.DataFrame:
    """One row per included standard commodity (WFP's exchange-rate pseudo-commodity is excluded)."""
    df = read_seed("map_commodity.csv", seeds_dir)
    df = df[df["include"].str.lower() == "true"]
    in_basket = basket_items(config_path)
    out = pd.DataFrame({
        "commodity_key": df["commodity_key"],
        "name_std": df["name_std"],
        "category": df["category"],
        "std_unit": df["std_unit"],
        "in_basket": df["commodity_key"].isin(in_basket),
        "wfp_name": df["wfp_name"],
    })
    if out["commodity_key"].duplicated().any():
        dupes = sorted(out.loc[out["commodity_key"].duplicated(), "commodity_key"])
        raise ValueError(f"map_commodity.csv: commodity_key repeated: {dupes}")
    return out.sort_values("commodity_key").reset_index(drop=True)


def build_dim_geography(seeds_dir: Path | None = None) -> pd.DataFrame:
    """Markets, districts, governorates and the national row.

    Governorate codes and names come from the seeds, never from the district P-code prefix
    (Akkar LB51 is in LB7; Baalbek LB21 and El Hermel LB22 are in LB8). Merged IPC areas
    (`governorate_part` in map_ipc_area) point at a governorate row, so they need no row of their own.
    """
    markets = read_seed("map_market.csv", seeds_dir)
    areas = read_seed("map_ipc_area.csv", seeds_dir)
    gov_names = (markets[["governorate_pcode", "governorate_name"]].drop_duplicates()
                 .set_index("governorate_pcode")["governorate_name"])
    if gov_names.index.duplicated().any():
        raise ValueError("map_market.csv: one governorate_pcode has two names")

    market_rows = pd.DataFrame({
        "geo_key": markets["geo_key"], "level": "market",
        "market_id": markets["market_id"].astype(int), "market_name": markets["market_name"],
        "district_name": markets["district_name"], "district_pcode": markets["district_pcode"],
        "governorate_name": markets["governorate_name"], "governorate_pcode": markets["governorate_pcode"],
        "lat": markets["latitude"].astype(float), "lon": markets["longitude"].astype(float),
    })

    districts = areas[(areas["level"] == "district") & (areas["action"] == "include")]
    unknown = sorted(set(districts["governorate_pcode"]) - set(gov_names.index))
    if unknown:
        raise ValueError(f"map_ipc_area.csv: governorates with no name in map_market.csv: {unknown}")
    district_rows = pd.DataFrame({
        "geo_key": districts["geo_key"], "level": "district",
        "district_name": districts["ipc_area_name"], "district_pcode": districts["ipc_area_code"],
        "governorate_name": districts["governorate_pcode"].map(gov_names),
        "governorate_pcode": districts["governorate_pcode"],
    })

    governorate_rows = pd.DataFrame({
        "geo_key": gov_names.index, "level": "governorate",
        "governorate_name": gov_names.values, "governorate_pcode": gov_names.index,
    })
    national_row = pd.DataFrame([{"geo_key": "LBN", "level": "national", "governorate_name": None}])

    out = pd.concat([national_row, governorate_rows, district_rows, market_rows], ignore_index=True)
    out = out.reindex(columns=GEO_COLUMNS)
    out["market_id"] = out["market_id"].astype("Int64")
    if out["geo_key"].duplicated().any():
        raise ValueError(f"dim_geography: geo_key repeated: {sorted(out.loc[out['geo_key'].duplicated(), 'geo_key'])}")
    return out


def build_dim_date(first_month: str = FIRST_MONTH, last_month: str | None = None,
                   seeds_dir: Path | None = None) -> pd.DataFrame:
    """One row per month from first_month to last_month (default: December of next year, so IPC
    projections that start next year still find their month).

    crisis_phase = the phase of the latest event in seeds/crisis_events.csv on or before the month,
    or 'pre-crisis' before the first event.
    """
    if last_month is None:
        last_month = f"{date.today().year + 1}-12"
    months = pd.period_range(first_month, last_month, freq="M")
    events = read_seed("crisis_events.csv", seeds_dir).sort_values("month")
    phases = pd.Series(events["phase"].values, index=pd.PeriodIndex(events["month"], freq="M"))
    phases = phases[~phases.index.duplicated(keep="last")]
    crisis = phases.reindex(months, method="ffill").fillna(PRE_CRISIS)
    return pd.DataFrame({
        "date_key": months.year * 100 + months.month,
        "month_start": months.to_timestamp().date,
        "year": months.year,
        "month": months.month,
        "quarter": months.quarter,
        "crisis_phase": crisis.values,
    })


def replace_table(con: duckdb.DuckDBPyConnection, table: str, df: pd.DataFrame) -> int:
    """Rebuild one table from its schema.sql definition and fill it with df. Returns the row count."""
    con.execute(table_ddl(table))
    con.register("_rows", df)
    try:
        con.execute(f"INSERT INTO {table} ({', '.join(df.columns)}) SELECT * FROM _rows")
    finally:
        con.unregister("_rows")
    return len(df)


def load_dimensions(con: duckdb.DuckDBPyConnection, seeds_dir: Path | None = None,
                    config_path: Path | None = None, last_month: str | None = None) -> dict[str, int]:
    """Rebuild dim_date, dim_commodity and dim_geography from the seeds, all or nothing.

    Idempotent: the same seeds give identical tables, so a second run changes nothing.
    dim_ipc_analysis and ind_year come from staging (stg_ipc, stg_worldbank) and are loaded with them.
    Returns {table: rows}.
    """
    frames = {
        "dim_date": build_dim_date(last_month=last_month, seeds_dir=seeds_dir),
        "dim_commodity": build_dim_commodity(seeds_dir, config_path),
        "dim_geography": build_dim_geography(seeds_dir),
    }
    con.execute("BEGIN TRANSACTION")
    try:
        counts = {table: replace_table(con, table, df) for table, df in frames.items()}
        con.execute("COMMIT")
    except Exception:
        con.execute("ROLLBACK")
        raise
    for table, n in counts.items():
        log.info("%s: %d rows", table, n)
    return counts


def load_facts(con) -> None:
    """TODO."""
    raise NotImplementedError


if __name__ == "__main__":
    main()
