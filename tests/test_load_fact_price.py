"""Unit tests for the fact_price and ind_year loads in src/load/load.py, on in-memory DuckDB.

The dimensions come from the real seeds; valid_wfp and stg_worldbank are small hand-made tables.
"""
import pandas as pd
import pytest

from src.load import load


def wfp_row(date_key=202301, commodity="rice", geo="M1684", lbp=90000.0, usd=1.0, fx=90000.0, **kw):
    row = {"natural_key": f"{geo}|{commodity}|{date_key}", "date_key": date_key, "commodity_key": commodity,
           "geo_key": geo, "unit_raw": "900 G", "price_raw": lbp * 0.9, "price_lbp_std": lbp,
           "fx_rate": fx, "price_usd_std": usd, "is_observed": True, "exclude_reason": None}
    row.update(kw)
    return row


@pytest.fixture
def con():
    con = load.connect(":memory:")
    load.apply_schema(con)
    load.load_dimensions(con, last_month="2026-12")
    yield con
    con.close()


def set_valid(con, rows):
    df = pd.DataFrame(rows).astype({"exclude_reason": "Int32"})
    con.register("_v", df)
    con.execute("CREATE OR REPLACE TABLE valid_wfp AS SELECT * FROM _v")
    con.unregister("_v")


def facts(con):
    return con.execute("SELECT * FROM fact_price ORDER BY ALL").fetchall()


def test_several_observations_become_one_median_row(con):
    set_valid(con, [wfp_row(lbp=100.0, usd=1.0), wfp_row(lbp=300.0, usd=3.0, natural_key="dup"),
                    wfp_row(commodity="sugar", lbp=50.0)])
    counts = load.load_fact_price(con, "r1")
    assert counts == {"candidates": 2, "inserted": 2, "updated": 0, "unchanged": 0}
    row = con.execute("""SELECT price_lbp_std, price_usd_std, n_obs, run_id FROM fact_price
                         WHERE commodity_key = 'rice'""").fetchone()
    assert row == (200.0, 2.0, 2, "r1")


def test_second_run_with_same_data_changes_nothing(con):
    set_valid(con, [wfp_row(), wfp_row(commodity="sugar")])
    load.load_fact_price(con, "r1")
    before = facts(con)
    counts = load.load_fact_price(con, "r2")
    assert counts["unchanged"] == 2 and counts["inserted"] == counts["updated"] == 0
    assert facts(con) == before                      # not even run_id or loaded_at moved


def test_revised_price_replaces_row_and_records_run(con):
    set_valid(con, [wfp_row(lbp=100.0), wfp_row(commodity="sugar")])
    load.load_fact_price(con, "r1")
    set_valid(con, [wfp_row(lbp=120.0), wfp_row(commodity="sugar")])
    counts = load.load_fact_price(con, "r2")
    assert counts == {"candidates": 2, "inserted": 0, "updated": 1, "unchanged": 1}
    rows = dict(con.execute("SELECT commodity_key, run_id FROM fact_price").fetchall())
    assert rows == {"rice": "r2", "sugar": "r1"}
    assert con.execute("SELECT count(*) FROM fact_price").fetchone()[0] == 2


def test_incremental_run_keeps_older_months(con):
    set_valid(con, [wfp_row(date_key=202201), wfp_row(date_key=202301)])
    load.load_fact_price(con, "r1")
    set_valid(con, [wfp_row(date_key=202301)])        # incremental: only the recent window staged
    load.load_fact_price(con, "r2")
    assert con.execute("SELECT count(*) FROM fact_price").fetchone()[0] == 2


def test_unknown_dimension_key_stops_before_writing(con):
    set_valid(con, [wfp_row()])
    load.load_fact_price(con, "r1")
    before = facts(con)
    set_valid(con, [wfp_row(lbp=1.0), wfp_row(geo="M999999")])   # T5: market not in dim_geography
    with pytest.raises(load.FactCheckFailed, match="T5"):
        load.load_fact_price(con, "r2")
    assert facts(con) == before                      # the valid revision was not written either


def test_excluded_row_in_valid_input_is_an_error_not_a_drop(con):
    set_valid(con, [wfp_row(), wfp_row(commodity="sugar", exclude_reason=1)])
    with pytest.raises(ValueError, match="should be quarantined"):
        load.load_fact_price(con, "r1")


def test_ind_year_rebuilt_from_stg_worldbank(con):
    df = pd.DataFrame({"year": [2019, 2020], "cpi_inflation_pct": [2.9, 84.9],
                       "cpi_index_2019": [100.0, 184.9], "official_fx": [1507.5, 1507.5]})
    con.register("_wb", df)
    con.execute("CREATE TABLE stg_worldbank AS SELECT * FROM _wb")
    assert load.load_ind_year(con) == 2
    assert load.load_ind_year(con) == 2
    assert con.execute("SELECT cpi_index_2019 FROM ind_year WHERE year = 2020").fetchone()[0] == 184.9
