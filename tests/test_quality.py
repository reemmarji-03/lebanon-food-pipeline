"""Unit tests for the data tests and quarantine (src/quality/), on small fake staged data."""
import json

import pandas as pd
import pytest

from src.load import load
from src.quality import quarantine, tests
from src.transform import raw, stg_ipc, stg_wfp
from tests.test_staging import ipc, row, wfp_rows

RUN = "20261125T190000Z"
FX = pd.DataFrame({"date_key": [202301, 202302], "fx_rate": [50000.0, 60000.0]})
WB = pd.DataFrame({"year": [2023], "cpi_inflation_pct": [200.0], "cpi_index_2019": [4000.0], "official_fx": [15000.0]})


@pytest.fixture
def con():
    con = load.connect(":memory:")
    load.apply_schema(con)
    yield con
    con.close()


def stage(con, wfp_raw=None, ipc_rows=None):
    wfp = stg_wfp.transform(wfp_rows(*(wfp_raw or [row()])), FX)
    raw.write_staging(con, "stg_wfp", wfp)
    raw.write_staging(con, "stg_ipc", stg_ipc.transform(ipc_rows or [ipc("all", 100)]))
    raw.write_staging(con, "stg_worldbank", WB)


def run(con, tmp_path):
    return tests.run_all(con, RUN, manifest=tmp_path / "none.csv")


def by_id(out, test_id, severity=None):
    return [r for r in out["results"] if r.test_id == test_id and (severity is None or r.severity == severity)][0]


def quarantined(con):
    return con.execute("SELECT source, natural_key, test_id, reason, raw_values FROM quarantine ORDER BY 1, 2, 3").df()


def test_clean_rows_pass_and_accounting_holds(con, tmp_path):
    stage(con, [row(market="1689"), row(market="1684"), row(market="1685")])
    out = run(con, tmp_path)
    assert not out["stop"]
    assert out["accounting"]["wfp"] == {"rows_in": 3, "rows_passed": 3, "rows_quarantined": 0}
    assert con.execute("SELECT count(*) FROM valid_wfp").fetchone()[0] == 3
    assert quarantined(con).empty


def test_wfp_row_tests_quarantine_with_one_reason_each(con, tmp_path):
    stage(con, [
        row(market="1689"), row(market="1684"), row(market="1685"),
        row(market="1686", price="20"),                        # T4: 0.0005x the median
        row(market="1687", flag="aggregate"),                  # T3
        row(market="1688", price=""),                          # T2
        row(market="1690", unit="3 KG"),                       # T6
        row(market="1691", date="2023-03-15"),                 # T8: no rate for March
    ])
    out = run(con, tmp_path)
    q = quarantined(con).set_index("natural_key")["test_id"].to_dict()
    assert q == {"M1686|bread_pita|2023-01": "T4", "M1687|bread_pita|2023-01": "T3",
                 "M1688|bread_pita|2023-01": "T2", "M1690|bread_pita|2023-01": "T6",
                 "M1691|bread_pita|2023-03": "T8"}
    assert out["accounting"]["wfp"] == {"rows_in": 8, "rows_passed": 3, "rows_quarantined": 5}
    t6 = by_id(out, "T6")                                      # 1 unmapped unit + 10 basket items with no rows
    assert t6.failed == 11 and t6.severity == "warn" and "eggs" in t6.detail
    assert not out["stop"]


def test_quarantine_keeps_raw_values_and_reruns_do_not_duplicate(con, tmp_path):
    stage(con, [row(), row(market="1687", flag="aggregate")])
    run(con, tmp_path)
    tests.run_all(con, "20261126T060000Z", manifest=tmp_path / "none.csv")
    q = con.execute("SELECT natural_key, run_id, raw_values FROM quarantine").df()
    assert len(q) == 1 and q.loc[0, "run_id"] == "20261126T060000Z"
    assert json.loads(q.loc[0, "raw_values"])["priceflag"] == "aggregate"
    assert quarantine.keys_this_run(con, "wfp", "20261126T060000Z") == {"M1687|bread_pita|2023-01"}
    assert quarantine.keys_this_run(con, "wfp", RUN) == set()


def test_ipc_tests_and_unmapped_area_stops(con, tmp_path):
    X = "LBN-XXX-XXX"
    stage(con, ipc_rows=[
        ipc("all", 400), ipc("3", 50), ipc("4", 10), ipc("5", 0), ipc("3+", 90),       # T13: 90 != 60
        ipc("all", 100, code=X, name="Rachaya & Hasbaya"),                              # T15 (seed)
        ipc("all", 10, code="LB99", name="Nowhere"),                                    # T15 (stop)
        ipc("2", 5, code="LB31", name="Aley"), ipc("2", 6, code="LB31", name="Aley"),   # T14
        ipc("9", 1, code="LB32", name="Baabda"),                                        # T11
    ])
    out = run(con, tmp_path)
    tests_by_key = quarantined(con).groupby("test_id")["natural_key"].apply(sorted).to_dict()
    assert tests_by_key["T13"] == ["LB11|Beirut|2023-10-01|current|3+"]
    assert tests_by_key["T14"] == ["LB31|Aley|2023-10-01|current|2"]
    assert tests_by_key["T11"] == ["LB32|Baabda|2023-10-01|current|9"]
    assert sorted(tests_by_key["T15"]) == ["LB99|Nowhere|2023-10-01|current|all",
                                           f"{X}|Rachaya & Hasbaya|2023-10-01|current|all"]
    assert by_id(out, "T15", "stop").failed == 1 and out["stop"]
    a = out["accounting"]["hapi_ipc"]
    assert a["rows_in"] == a["rows_passed"] + a["rows_quarantined"] == 10


def test_t9_compares_only_where_rates_agree():
    wfp = pd.DataFrame({"date_key": [202301, 202301, 202301], "fx_rate": [15500.0, 15500.0, 50000.0],
                        "usdprice_wfp": [2.0, 2.0, 2.0], "quantity_std": [1.0, 1.0, 1.0],
                        "price_usd_std": [2.05, 3.0, 0.5]})
    r = tests.t9_usd_crosscheck(wfp, pd.Series(True, index=wfp.index), WB)
    assert r.failed == 1 and r.severity == "warn"
    assert "2 rows compared, 1 skipped" in r.detail


def test_t10_counts_only_consecutive_month_jumps():
    wfp = pd.DataFrame({"geo_key": ["M1"] * 4, "commodity_key": ["rice"] * 4,
                        "date_key": [202301, 202302, 202304, 202312], "price_lbp_std": [10.0, 50.0, 300.0, 2000.0]})
    r = tests.t10_jumps(wfp, pd.Series(True, index=wfp.index))
    assert r.failed == 1                                    # Jan -> Feb only; the others skip months


def test_t7_volume_drop_stops_but_incremental_pulls_are_skipped(tmp_path):
    def manifest(rows):
        path = tmp_path / "m.csv"
        pd.DataFrame([{"source": s, "url": u, "retrieved_at_utc": t, "records": n, "bytes": 1, "sha256": "x",
                       "file": f"data/raw/{s}/d/{f}"} for s, u, t, n, f in rows]).to_csv(path, index=False)
        return path
    full = "https://hapi/x?limit=1000"
    m = manifest([
        ("hapi_ipc", full, "2026-11-20T10:00:00+00:00", 1000, "LBN_food_security_p1_100000Z.json"),
        ("hapi_ipc", full, "2026-11-20T10:00:01+00:00", 721, "LBN_food_security_p2_100001Z.json"),
        ("hapi_ipc", full, "2026-11-21T10:00:00+00:00", 1000, "LBN_food_security_p1_100000Z.json"),
        ("hapi_ipc", full, "2026-11-21T10:00:01+00:00", 500, "LBN_food_security_p2_100001Z.json"),
        ("wfp", "u", "2026-11-20T10:00:00+00:00", 40702, "prices_100000Z.csv"),
        ("wfp", "u", "2026-11-21T10:00:00+00:00", 40702, "prices_100000Z.csv"),
    ])
    r = tests.t7_volume(m)
    assert r.failed == 1 and "1721 -> 1500" in r.detail
    m = manifest([
        ("hapi_ipc", full, "2026-11-20T10:00:00+00:00", 1721, "LBN_food_security_p1_100000Z.json"),
        ("hapi_ipc", full + "&start_date=2025-01-01", "2026-11-21T10:00:00+00:00", 605,
         "LBN_food_security_p1_100000Z.json"),
    ])
    assert tests.t7_volume(m).passed


def test_check_facts_finds_duplicates_and_missing_dimension_keys(con):
    load.load_dimensions(con, last_month="2023-12")
    con.execute("""INSERT INTO dim_ipc_analysis VALUES ('2023-10-01|current', 'r', '2023-10-01', '2024-03-31', 'current')""")
    con.execute("CREATE TABLE cand_price AS SELECT * FROM fact_price LIMIT 0")
    con.execute("""INSERT INTO cand_price (date_key, commodity_key, geo_key, price_lbp_std, n_obs, run_id) VALUES
        (202301, 'bread_pita', 'M1689', 1, 1, 'r'), (202301, 'bread_pita', 'M1689', 2, 1, 'r'),
        (209901, 'caviar', 'M1689', 3, 1, 'r')""")
    con.execute("CREATE TABLE cand_ipc AS SELECT * FROM fact_food_insecurity LIMIT 0")
    con.execute("""INSERT INTO cand_ipc (analysis_key, geo_key, date_key, ipc_phase, run_id) VALUES
        ('2023-10-01|current', 'LB11', 202310, '3+', 'r'), ('2023-10-01|current', 'LB99', 202310, '3+', 'r')""")
    t1, t5, t15 = tests.check_facts(con, "cand_price", "cand_ipc")
    assert t1.failed == 1 and t1.severity == "stop"
    assert t5.failed == 2 and "commodity_key not in dim_commodity: 1" in t5.detail
    assert t15.failed == 1 and "geo_key" in t15.detail
    assert all(r.passed for r in tests.check_facts(con))      # the real, empty facts pass
