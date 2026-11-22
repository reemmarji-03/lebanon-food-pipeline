"""Unit tests for src/load/schema.sql and load.apply_schema(), on throwaway DuckDB databases."""
import duckdb
import pytest

from src.load import load


@pytest.fixture
def con():
    con = load.connect(":memory:")
    load.apply_schema(con)
    yield con
    con.close()


def price_row(price=1000.0, run_id="r1"):
    return (202301, "wheat_flour", "M1684", price, price / 40000, 40000.0, price, "KG", 3, run_id)


INSERT_PRICE = """INSERT OR REPLACE INTO fact_price
    (date_key, commodity_key, geo_key, price_lbp_std, price_usd_std, fx_rate_used,
     price_raw, unit_raw, n_obs, run_id) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)"""


def test_creates_every_table(con):
    assert load.apply_schema(con) == load.TABLES


def test_applying_twice_keeps_rows(con):
    con.execute(INSERT_PRICE, price_row())
    load.apply_schema(con)
    assert con.execute("SELECT count(*) FROM fact_price").fetchone()[0] == 1


def test_fact_price_insert_or_replace_is_idempotent(con):
    con.execute(INSERT_PRICE, price_row(1000.0, "r1"))
    con.execute(INSERT_PRICE, price_row(1200.0, "r2"))  # same key: revised price replaces the old one
    assert con.execute("SELECT count(*), max(price_lbp_std), max(run_id) FROM fact_price").fetchone() == (
        1, 1200.0, "r2")


def test_plain_insert_of_duplicate_key_fails(con):
    con.execute(INSERT_PRICE, price_row())
    with pytest.raises(duckdb.ConstraintException):
        con.execute(INSERT_PRICE.replace(" OR REPLACE", ""), price_row())


@pytest.mark.parametrize("sql", [
    "INSERT INTO fact_price (date_key, commodity_key, geo_key, price_lbp_std, n_obs, run_id) "
    "VALUES (202301, 'rice', 'M1', -5, 1, 'r')",                                   # price must be > 0
    "INSERT INTO fact_food_insecurity (analysis_key, geo_key, date_key, ipc_phase, run_id) "
    "VALUES ('2023-10-01|current', 'LB11', 202310, '6', 'r')",                     # T11 phase values
    "INSERT INTO dim_geography (geo_key, level) VALUES ('X', 'city')",              # unknown level
    "INSERT INTO dim_ipc_analysis (analysis_key, period_start, period_end, ipc_type) "
    "VALUES ('k', DATE '2023-10-01', DATE '2023-12-31', 'forecast')",               # unknown ipc_type
])
def test_checks_reject_invalid_rows(con, sql):
    with pytest.raises(duckdb.ConstraintException):
        con.execute(sql)


def test_quarantine_same_problem_twice_is_one_row(con):
    sql = """INSERT OR REPLACE INTO quarantine (source, natural_key, test_id, reason, raw_values, run_id)
             VALUES ('wfp', 'M1|rice|2023-01', 'T4', 'price <= 0', '{"price": 0}', ?)"""
    con.execute(sql, ["r1"])
    con.execute(sql, ["r2"])
    assert con.execute("SELECT count(*), max(run_id) FROM quarantine").fetchone() == (1, "r2")


def test_connect_creates_file(tmp_path):
    path = tmp_path / "data" / "warehouse.duckdb"
    con = load.connect(path)
    load.apply_schema(con)
    con.close()
    assert path.exists()
