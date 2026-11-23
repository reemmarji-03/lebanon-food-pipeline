"""Unit tests for the dimension loads in src/load/load.py, on the real seeds and in-memory DuckDB."""
import duckdb
import pytest

from src.load import load


@pytest.fixture
def con():
    con = load.connect(":memory:")
    load.apply_schema(con)
    yield con
    con.close()


def test_table_ddl_becomes_create_or_replace():
    ddl = load.table_ddl("dim_geography")
    assert ddl.startswith("CREATE OR REPLACE TABLE dim_geography (")
    assert "PRIMARY KEY" in ddl and "--" not in ddl
    with pytest.raises(KeyError):
        load.table_ddl("no_such_table")


def test_dim_commodity_excludes_exchange_rate_and_flags_basket():
    df = load.build_dim_commodity()
    assert len(df) == 32
    assert "Exchange rate (unofficial)" not in set(df["wfp_name"])
    basket = set(df.loc[df["in_basket"], "commodity_key"])
    assert basket == load.basket_items()
    assert {"sunflower_oil", "eggs", "bread_pita", "lentils_red"} <= basket
    assert not df.set_index("commodity_key").loc["apples", "in_basket"]


def test_dim_geography_levels_and_counts():
    df = load.build_dim_geography()
    assert df["level"].value_counts().to_dict() == {
        "market": 27, "district": 26, "governorate": 8, "national": 1}
    assert df["geo_key"].is_unique


def test_dim_geography_governorate_from_seed_not_pcode_prefix():
    df = load.build_dim_geography().set_index("geo_key")
    assert df.loc["LB51", "governorate_pcode"] == "LB7"        # Akkar
    assert df.loc["LB21", "governorate_pcode"] == "LB8"        # Baalbek
    assert df.loc["M1684", "governorate_name"] == "Akkar"
    assert df.loc["LB8", "level"] == "governorate"             # target of merged IPC areas


def test_every_ipc_area_geo_key_exists():
    areas = load.read_seed("map_ipc_area.csv")
    keys = set(areas.loc[areas["action"] == "include", "geo_key"])
    assert keys <= set(load.build_dim_geography()["geo_key"])


def test_dim_date_range_and_crisis_phase():
    df = load.build_dim_date(last_month="2026-12").set_index("date_key")
    assert df.index[0] == 201201 and df.index[-1] == 202612
    assert len(df) == 15 * 12
    assert df.loc[201909, "crisis_phase"] == "pre-crisis"
    assert df.loc[201910, "crisis_phase"] == "collapse"
    assert df.loc[202302, "crisis_phase"] == "adjustment"
    assert df.loc[202412, "crisis_phase"] == "ceasefire"
    assert df.loc[202304, "quarter"] == 2


def test_load_dimensions_is_idempotent(con):
    first = load.load_dimensions(con, last_month="2026-12")
    snapshot = {t: con.execute(f"SELECT * FROM {t} ORDER BY ALL").fetchall() for t in first}
    second = load.load_dimensions(con, last_month="2026-12")
    assert first == second == {"dim_date": 180, "dim_commodity": 32, "dim_geography": 62}
    assert snapshot == {t: con.execute(f"SELECT * FROM {t} ORDER BY ALL").fetchall() for t in first}


def test_rebuilt_dimension_keeps_primary_key(con):
    load.load_dimensions(con, last_month="2026-12")
    with pytest.raises(duckdb.ConstraintException):
        con.execute("INSERT INTO dim_geography (geo_key, level) VALUES ('LBN', 'national')")


def test_failed_load_rolls_back(con, tmp_path):
    load.load_dimensions(con, last_month="2026-12")
    bad = tmp_path / "seeds"
    bad.mkdir()
    for name in ["map_commodity.csv", "crisis_events.csv", "map_ipc_area.csv"]:
        (bad / name).write_text((load.SEEDS / name).read_text())
    market = (load.SEEDS / "map_market.csv").read_text().splitlines()
    (bad / "map_market.csv").write_text("\n".join(market + [market[1]]) + "\n")  # repeated market
    with pytest.raises(ValueError, match="geo_key repeated"):
        load.load_dimensions(con, seeds_dir=bad, last_month="2026-12")
    assert con.execute("SELECT count(*) FROM dim_geography").fetchone()[0] == 62
