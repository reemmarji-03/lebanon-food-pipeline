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
import time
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
IND_YEAR_COLUMNS = ["year", "cpi_inflation_pct", "cpi_index_2019", "official_fx"]
FACT_PRICE_KEY = ["date_key", "commodity_key", "geo_key"]
FACT_PRICE_VALUES = ["price_lbp_std", "price_usd_std", "fx_rate_used", "price_raw", "unit_raw", "n_obs"]
FACT_IPC_KEY = ["analysis_key", "geo_key", "ipc_phase"]
FACT_IPC_VALUES = ["date_key", "population_in_phase", "population_analysed", "fraction_in_phase", "source_areas"]
IPC_ANALYSIS_VALUES = ["resource_hdx_id", "period_start", "period_end", "ipc_type"]
GEO_COLUMNS = ["geo_key", "level", "market_id", "market_name", "district_name", "district_pcode",
               "governorate_name", "governorate_pcode", "lat", "lon"]

TABLES = [
    "dim_date", "dim_commodity", "dim_geography", "dim_ipc_analysis", "ind_year",
    "fact_price", "fact_food_insecurity", "mart_basket_index", "mart_ipc_share", "mart_affordability_vs_ipc",
    "quarantine", "run_log",
    "run_stage", "data_test_result",
]


def connect(path: Path | str | None = None) -> duckdb.DuckDBPyConnection:
    """Open the warehouse (data/warehouse.duckdb by default), creating the file if needed.

    Pass ":memory:" for a throwaway database in tests.
    """
    path = path or common.WAREHOUSE
    if str(path) != ":memory:":
        Path(path).parent.mkdir(parents=True, exist_ok=True)
    return open_db(path)


LOCK_WAIT_SECONDS = 10.0
_sleep = time.sleep  # replaced in unit tests


def open_db(path: Path | str, read_only: bool = False, wait: float = LOCK_WAIT_SECONDS) -> duckdb.DuckDBPyConnection:
    """duckdb.connect, waiting up to `wait` seconds while another process holds the file.

    DuckDB lets one process write a file, and while it does no other process can open it, not even read-only
    (and a reader blocks a writer the same way). The dashboard reads the warehouse while the pipeline may be
    running (pipeline monitor, run button), and every connection on both sides is short, so waiting a moment
    is enough. Any other error, or a lock still held after `wait`, is raised.
    """
    deadline = time.monotonic() + wait
    delay = 0.05
    while True:
        try:
            return duckdb.connect(str(path), read_only=read_only)
        except duckdb.IOException as exc:
            if "lock" not in str(exc).lower() or time.monotonic() >= deadline:
                raise
            log.debug("warehouse locked by another process, retrying in %.2f s", delay)
            _sleep(delay)
            delay = min(delay * 2, 0.5)


def _migrate(con: duckdb.DuckDBPyConnection) -> None:
    """Bring warehouses created by an earlier schema.sql up to date (CREATE IF NOT EXISTS cannot).

    Nov 25: dim_ipc_analysis lost its UNIQUE (period_start, ipc_type). DuckDB cannot drop a constraint,
    so the table is recreated, but only while it is still empty (it had never been loaded before then).
    """
    old_unique = con.execute("""SELECT count(*) FROM duckdb_constraints()
                                WHERE table_name = 'dim_ipc_analysis' AND constraint_type = 'UNIQUE'""").fetchone()[0]
    if old_unique and not con.execute("SELECT count(*) FROM dim_ipc_analysis").fetchone()[0]:
        con.execute(table_ddl("dim_ipc_analysis"))
        log.info("dim_ipc_analysis recreated without UNIQUE (period_start, ipc_type)")


def apply_schema(con: duckdb.DuckDBPyConnection) -> list[str]:
    """Create any missing warehouse table; existing tables and their rows are left untouched.

    Returns the warehouse tables present afterwards, in the order of TABLES.
    """
    con.execute(SCHEMA.read_text(encoding="utf-8"))
    _migrate(con)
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


class FactCheckFailed(RuntimeError):
    """A stop-severity fact test (T1, T5, T15) failed on the candidate rows: nothing was written."""


def load_ind_year(con: duckdb.DuckDBPyConnection) -> int:
    """Rebuild ind_year from stg_worldbank (same columns, one row per year). Returns rows."""
    df = con.execute(f"SELECT {', '.join(IND_YEAR_COLUMNS)} FROM stg_worldbank ORDER BY year").df()
    n = replace_table(con, "ind_year", df)
    log.info("ind_year: %d rows", n)
    return n


def build_fact_price_candidates(con: duckdb.DuckDBPyConnection, source: str = "valid_wfp") -> int:
    """Collapse the rows that passed the data tests to one row per (month, commodity, market) (D7).

    Several observations for one key -> median price, with n_obs recording how many. Writes the temp
    table cand_fact_price and returns its row count. Every input row must be a candidate: rows excluded
    by design (D6) or without a USD price should already be in quarantine, so finding one here is an error
    rather than a silent drop.
    """
    stray = con.execute(f"""SELECT count(*) FROM {source}
                            WHERE exclude_reason IS NOT NULL OR NOT is_observed""").fetchone()[0]
    if stray:
        raise ValueError(f"{source}: {stray} rows are excluded or not observed; they should be quarantined")
    con.execute(f"""
        CREATE OR REPLACE TEMP TABLE cand_fact_price AS
        SELECT CAST(date_key AS INTEGER)   AS date_key,
               commodity_key,
               geo_key,
               median(price_lbp_std)       AS price_lbp_std,
               median(price_usd_std)       AS price_usd_std,
               median(fx_rate)             AS fx_rate_used,
               median(price_raw)           AS price_raw,
               string_agg(DISTINCT unit_raw, ' / ' ORDER BY unit_raw) AS unit_raw,
               CAST(count(*) AS INTEGER)   AS n_obs
        FROM {source}
        GROUP BY date_key, commodity_key, geo_key""")
    rows_in, rows_out, obs = con.execute(f"""
        SELECT (SELECT count(*) FROM {source}), count(*), coalesce(sum(n_obs), 0)
        FROM cand_fact_price""").fetchone()
    if obs != rows_in:  # accounting: every valid row is behind exactly one fact row
        raise AssertionError(f"fact_price accounting: {rows_in} valid rows but n_obs sums to {obs}")
    return rows_out


def upsert_changed(con: duckdb.DuckDBPyConnection, target: str, candidates: str, key: list[str],
                   values: list[str], run_id: str | None = None) -> dict[str, int]:
    """Insert or replace only the candidate rows that are new or whose values changed.

    Unchanged rows are left alone, so a second run with the same data changes nothing (not even
    run_id or loaded_at): run_id records the run that last changed the row. Pass run_id=None for a
    table without run_id / loaded_at columns (dim_ipc_analysis).
    Returns {"inserted", "updated", "unchanged"}.
    """
    join = " AND ".join(f"c.{k} = t.{k}" for k in key)
    differs = " OR ".join(f"c.{v} IS DISTINCT FROM t.{v}" for v in values)
    cols = key + values
    con.execute(f"""
        CREATE OR REPLACE TEMP TABLE _changed AS
        SELECT c.*, t.{key[0]} IS NULL AS is_new
        FROM {candidates} c LEFT JOIN {target} t ON {join}
        WHERE t.{key[0]} IS NULL OR {differs}""")
    inserted, updated = con.execute(
        "SELECT count(*) FILTER (WHERE is_new), count(*) FILTER (WHERE NOT is_new) FROM _changed").fetchone()
    # Same effect as INSERT OR REPLACE (replace the row that has this key), with the key named explicitly.
    stamp = [] if run_id is None else ["run_id", "loaded_at"]
    select = ", ".join(cols + (["?", "current_timestamp"] if stamp else []))
    updates = ", ".join(f"{c} = excluded.{c}" for c in values + stamp)
    con.execute(f"""
        INSERT INTO {target} ({', '.join(cols + stamp)})
        SELECT {select} FROM _changed
        ON CONFLICT ({', '.join(key)}) DO UPDATE SET {updates}""", [run_id] if stamp else [])
    con.execute("DROP TABLE _changed")
    total = con.execute(f"SELECT count(*) FROM {candidates}").fetchone()[0]
    return {"inserted": inserted, "updated": updated, "unchanged": total - inserted - updated}


def load_fact_price(con: duckdb.DuckDBPyConnection, run_id: str, source: str = "valid_wfp") -> dict[str, int]:
    """Load fact_price from the rows that passed the data tests.

    1. Build candidates (median per month, commodity and market).
    2. Run the stop tests T1 and T5 on the candidates (tests.check_facts); if any fails, raise
       FactCheckFailed and write nothing.
    3. Upsert the new or changed rows in one transaction.
    Rows already in fact_price but not in this run's candidates are kept: an incremental run stages
    only the recent months, and older months stay as loaded.
    """
    from src.quality import tests  # imported here: src.quality.tests imports this module

    n = build_fact_price_candidates(con, source)
    results = [r for r in tests.check_facts(con, "cand_fact_price", "fact_food_insecurity")
               if r.table == "cand_fact_price"]
    for r in results:
        log.info("%s", r)
    failed = [r for r in results if not r.passed]
    if failed:
        raise FactCheckFailed("; ".join(str(r) for r in failed))

    con.execute("BEGIN TRANSACTION")
    try:
        counts = upsert_changed(con, "fact_price", "cand_fact_price", FACT_PRICE_KEY, FACT_PRICE_VALUES, run_id)
        con.execute("COMMIT")
    except Exception:
        con.execute("ROLLBACK")
        raise
    log.info("fact_price: %d candidates -> %d inserted, %d updated, %d unchanged",
             n, counts["inserted"], counts["updated"], counts["unchanged"])
    return {"candidates": n, **counts}


def build_ipc_candidates(con: duckdb.DuckDBPyConnection, source: str = "valid_ipc") -> tuple[int, int]:
    """Candidate tables for dim_ipc_analysis and fact_food_insecurity from the rows that passed the tests.

    - cand_dim_ipc_analysis: one row per analysis (period start + type). An analysis is published in
      several HDX files (districts, national, merged areas), so resource_hdx_id lists them all.
    - cand_fact_ipc: one row per (analysis, geo_key, phase). Merged IPC areas inside one governorate
      share the governorate's geo_key (El Koura & El Batroun and Zgharta & Bcharre are both LB5), so their
      populations are summed and the fraction recomputed; source_areas names the areas behind each row,
      because a governorate built from merged areas covers only those districts.
    Returns (analyses, fact rows).
    """
    stray = con.execute(f"""SELECT count(*) FROM {source}
                            WHERE map_action <> 'include' OR is_duplicate""").fetchone()[0]
    if stray:
        raise ValueError(f"{source}: {stray} rows are not 'include' or are duplicates; they should be quarantined")
    ends = con.execute(f"""SELECT count(*) FROM (SELECT analysis_key FROM {source}
                           GROUP BY analysis_key HAVING count(DISTINCT period_end) > 1)""").fetchone()[0]
    if ends:
        raise ValueError(f"{source}: {ends} analyses report more than one period_end")
    con.execute(f"""
        CREATE OR REPLACE TEMP TABLE cand_dim_ipc_analysis AS
        SELECT analysis_key,
               string_agg(DISTINCT resource_hdx_id, ',' ORDER BY resource_hdx_id) AS resource_hdx_id,
               CAST(min(period_start) AS DATE) AS period_start,
               CAST(max(period_end) AS DATE)   AS period_end,
               any_value(ipc_type)             AS ipc_type
        FROM {source}
        GROUP BY analysis_key""")
    con.execute(f"""
        CREATE OR REPLACE TEMP TABLE cand_fact_ipc AS
        SELECT analysis_key,
               geo_key,
               CAST(any_value(date_key) AS INTEGER) AS date_key,
               ipc_phase,
               CAST(sum(population_in_phase) AS BIGINT) AS population_in_phase,
               CAST(sum(population_analysed) AS BIGINT) AS population_analysed,
               CASE WHEN count(*) = 1 THEN any_value(fraction_in_phase)
                    ELSE sum(population_in_phase) / nullif(sum(population_analysed), 0) END AS fraction_in_phase,
               string_agg(DISTINCT nullif(area_name, ''), '; ' ORDER BY nullif(area_name, '')) AS source_areas
        FROM {source}
        GROUP BY analysis_key, geo_key, ipc_phase""")
    return (con.execute("SELECT count(*) FROM cand_dim_ipc_analysis").fetchone()[0],
            con.execute("SELECT count(*) FROM cand_fact_ipc").fetchone()[0])


def load_fact_ipc(con: duckdb.DuckDBPyConnection, run_id: str, source: str = "valid_ipc") -> dict[str, int]:
    """Load dim_ipc_analysis and fact_food_insecurity from the rows that passed the data tests.

    dim_ipc_analysis is upserted, not rebuilt: once the HAPI watermark is saved, a run fetches only the
    recent analyses, and rebuilding would delete older analyses that the fact still points at.
    Both upserts and the T15 stop test (every geo_key, analysis_key and date_key exists in its dimension)
    run in one transaction; if T15 fails, both are rolled back and FactCheckFailed is raised.
    """
    from src.quality import tests  # imported here: src.quality.tests imports this module

    n_analyses, n = build_ipc_candidates(con, source)
    con.execute("BEGIN TRANSACTION")
    try:
        analyses = upsert_changed(con, "dim_ipc_analysis", "cand_dim_ipc_analysis",
                                  ["analysis_key"], IPC_ANALYSIS_VALUES)
        results = [r for r in tests.check_facts(con, "fact_price", "cand_fact_ipc") if r.table == "cand_fact_ipc"]
        for r in results:
            log.info("%s", r)
        failed = [r for r in results if not r.passed]
        if failed:
            raise FactCheckFailed("; ".join(str(r) for r in failed))
        counts = upsert_changed(con, "fact_food_insecurity", "cand_fact_ipc", FACT_IPC_KEY, FACT_IPC_VALUES, run_id)
        con.execute("COMMIT")
    except Exception:
        con.execute("ROLLBACK")
        raise
    log.info("dim_ipc_analysis: %d analyses -> %d inserted, %d updated, %d unchanged",
             n_analyses, analyses["inserted"], analyses["updated"], analyses["unchanged"])
    log.info("fact_food_insecurity: %d candidates -> %d inserted, %d updated, %d unchanged",
             n, counts["inserted"], counts["updated"], counts["unchanged"])
    return {"candidates": n, **counts, "analyses": n_analyses}


def load_facts(con: duckdb.DuckDBPyConnection, run_id: str) -> dict[str, dict[str, int]]:
    """Load both fact tables (each in its own transaction; a re-run is idempotent either way)."""
    return {"fact_price": load_fact_price(con, run_id),
            "fact_food_insecurity": load_fact_ipc(con, run_id)}


if __name__ == "__main__":
    main()
