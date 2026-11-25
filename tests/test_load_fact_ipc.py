"""Unit tests for the fact_food_insecurity and dim_ipc_analysis loads in src/load/load.py.

In-memory DuckDB; dimensions from the real seeds; valid_ipc is a small hand-made table.
"""
import pandas as pd
import pytest

from src.load import load

PHASES = ["1", "2", "3", "4", "5", "3+", "all"]


def area_rows(name, geo, level="district", start="2023-10-01", ipc_type="current", end="2024-03-31",
              resource="res-district", analysed=1000, pops=(400, 300, 200, 80, 20)):
    """The 7 phase rows HAPI gives for one area and analysis."""
    p3plus = sum(pops[2:])
    values = dict(zip(PHASES, [*pops, p3plus, analysed]))
    key = f"{start}|{ipc_type}"
    return [{"natural_key": f"{geo}|{name}|{key}|{ph}", "area_code": geo, "area_name": name, "geo_key": geo,
             "geo_level": level, "map_action": "include", "analysis_key": key, "resource_hdx_id": resource,
             "period_start": pd.Timestamp(start), "period_end": pd.Timestamp(end), "ipc_type": ipc_type,
             "date_key": int(start[:4] + start[5:7]), "ipc_phase": ph, "population_in_phase": v,
             "population_analysed": analysed, "fraction_in_phase": round(v / analysed, 2),
             "is_duplicate": False} for ph, v in values.items()]


@pytest.fixture
def con():
    con = load.connect(":memory:")
    load.apply_schema(con)
    load.load_dimensions(con, last_month="2027-12")
    yield con
    con.close()


def set_valid(con, rows):
    con.register("_v", pd.DataFrame(rows))
    con.execute("CREATE OR REPLACE TABLE valid_ipc AS SELECT * FROM _v")
    con.unregister("_v")


def table(con, name):
    return con.execute(f"SELECT * FROM {name} ORDER BY ALL").fetchall()


def test_loads_analysis_and_phase_rows(con):
    set_valid(con, area_rows("Beirut", "LB11") + area_rows("", "LBN", "national", resource="res-national"))
    counts = load.load_fact_ipc(con, "r1")
    assert counts == {"candidates": 14, "inserted": 14, "updated": 0, "unchanged": 0, "analyses": 1}
    analysis = con.execute("SELECT * FROM dim_ipc_analysis").fetchone()
    assert analysis[0] == "2023-10-01|current"
    assert analysis[1] == "res-district,res-national"            # one analysis, several HDX files
    assert con.execute("""SELECT population_in_phase FROM fact_food_insecurity
                          WHERE geo_key = 'LB11' AND ipc_phase = '3+'""").fetchone()[0] == 300


def test_merged_areas_in_one_governorate_are_summed(con):
    set_valid(con, area_rows("El Koura & El Batroun", "LB5", "governorate_part", analysed=1000,
                             pops=(500, 300, 100, 80, 20))
              + area_rows("Zgharta & Bcharre", "LB5", "governorate_part", analysed=3000,
                          pops=(1500, 900, 300, 240, 60)))
    load.load_fact_ipc(con, "r1")
    row = con.execute("""SELECT population_in_phase, population_analysed, fraction_in_phase, source_areas
                         FROM fact_food_insecurity WHERE geo_key = 'LB5' AND ipc_phase = '3+'""").fetchone()
    assert row == (800, 4000, 0.2, "El Koura & El Batroun; Zgharta & Bcharre")
    assert con.execute("SELECT count(*) FROM fact_food_insecurity").fetchone()[0] == 7


def test_second_run_changes_nothing(con):
    set_valid(con, area_rows("Beirut", "LB11"))
    load.load_fact_ipc(con, "r1")
    before = (table(con, "fact_food_insecurity"), table(con, "dim_ipc_analysis"))
    counts = load.load_fact_ipc(con, "r2")
    assert counts["unchanged"] == 7 and counts["inserted"] == counts["updated"] == 0
    assert (table(con, "fact_food_insecurity"), table(con, "dim_ipc_analysis")) == before


def test_revised_analysis_updates_rows(con):
    set_valid(con, area_rows("Beirut", "LB11"))
    load.load_fact_ipc(con, "r1")
    set_valid(con, area_rows("Beirut", "LB11", pops=(400, 300, 150, 130, 20)))   # IPC revised phases 3-4
    counts = load.load_fact_ipc(con, "r2")
    assert counts["updated"] == 2 and counts["unchanged"] == 5                    # phases 3 and 4; 3+ same


def test_incremental_run_keeps_older_analyses(con):
    set_valid(con, area_rows("Beirut", "LB11", start="2022-09-01", end="2022-12-31")
              + area_rows("Beirut", "LB11"))
    load.load_fact_ipc(con, "r1")
    set_valid(con, area_rows("Beirut", "LB11"))     # only the recent analysis fetched
    load.load_fact_ipc(con, "r2")
    assert con.execute("SELECT count(*) FROM dim_ipc_analysis").fetchone()[0] == 2
    assert con.execute("SELECT count(*) FROM fact_food_insecurity").fetchone()[0] == 14


def test_unknown_area_stops_and_rolls_back_both_tables(con):
    set_valid(con, area_rows("Beirut", "LB11"))
    load.load_fact_ipc(con, "r1")
    before = (table(con, "fact_food_insecurity"), table(con, "dim_ipc_analysis"))
    set_valid(con, area_rows("Beirut", "LB11", start="2024-10-01", end="2024-11-30")
              + area_rows("Nowhere", "LB99", start="2024-10-01", end="2024-11-30"))   # T15: not in dim_geography
    with pytest.raises(load.FactCheckFailed, match="T15"):
        load.load_fact_ipc(con, "r2")
    assert (table(con, "fact_food_insecurity"), table(con, "dim_ipc_analysis")) == before


def test_quarantine_rows_in_valid_input_are_an_error(con):
    rows = area_rows("Beirut", "LB11")
    rows[0]["map_action"] = "quarantine"
    set_valid(con, rows)
    with pytest.raises(ValueError, match="should be quarantined"):
        load.load_fact_ipc(con, "r1")


def test_old_warehouse_dim_ipc_analysis_is_migrated_while_empty():
    con = load.connect(":memory:")
    con.execute("""CREATE TABLE dim_ipc_analysis (analysis_key VARCHAR PRIMARY KEY, resource_hdx_id VARCHAR,
                   period_start DATE NOT NULL, period_end DATE NOT NULL, ipc_type VARCHAR NOT NULL,
                   UNIQUE (period_start, ipc_type))""")                     # the Nov 23 definition
    load.apply_schema(con)
    assert con.execute("""SELECT count(*) FROM duckdb_constraints()
                          WHERE table_name = 'dim_ipc_analysis' AND constraint_type = 'UNIQUE'""").fetchone()[0] == 0
    con.close()


def test_upsert_changed_without_run_id_column(con):
    con.execute("CREATE TEMP TABLE c AS SELECT 'k' AS analysis_key, 'r' AS resource_hdx_id, "
                "DATE '2023-10-01' AS period_start, DATE '2024-03-31' AS period_end, 'current' AS ipc_type")
    args = (con, "dim_ipc_analysis", "c", ["analysis_key"], load.IPC_ANALYSIS_VALUES)
    assert load.upsert_changed(*args) == {"inserted": 1, "updated": 0, "unchanged": 0}
    con.execute("UPDATE c SET period_end = DATE '2024-04-30'")              # analysis extended
    assert load.upsert_changed(*args)["updated"] == 1
    assert con.execute("SELECT period_end FROM dim_ipc_analysis").fetchone()[0].isoformat() == "2024-04-30"
