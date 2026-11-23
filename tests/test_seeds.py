"""Consistency checks for the hand-written seed files and config/basket.yml.

These run without network or raw data: they only read seeds/ and config/.
"""
from pathlib import Path

import pandas as pd
import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
SEEDS = ROOT / "seeds"


def seed(name: str) -> pd.DataFrame:
    return pd.read_csv(SEEDS / name, dtype=str, keep_default_na=False)


@pytest.fixture(scope="module")
def commodities():
    df = seed("map_commodity.csv")
    df["include"] = df["include"].map({"true": True, "false": False})
    return df


@pytest.fixture(scope="module")
def ipc_areas():
    return seed("map_ipc_area.csv")


def test_commodity_map_keys_unique_and_flags_valid(commodities):
    assert commodities["include"].notna().all(), "include must be true/false"
    assert commodities["wfp_name"].is_unique
    included = commodities[commodities["include"]]
    assert included["commodity_key"].is_unique
    assert (included["commodity_key"] != "").all()
    assert included["commodity_key"].str.fullmatch(r"[a-z_]+").all()


def test_commodity_units_exist_and_std_unit_agrees(commodities):
    units = seed("units.csv")
    assert units["unit"].is_unique
    assert (units["quantity"].astype(float) > 0).all()
    assert set(units["std_unit"]) <= {"kg", "L", "item"}
    included = commodities[commodities["include"]]
    merged = included.merge(units, left_on="wfp_unit", right_on="unit", how="left")
    missing = merged[merged["unit"].isna()]["wfp_name"].tolist()
    assert not missing, f"units missing from units.csv: {missing}"
    wrong = merged[merged["std_unit_x"] != merged["std_unit_y"]]["wfp_name"].tolist()
    assert not wrong, f"std_unit disagrees with units.csv: {wrong}"


def test_basket_items_are_included_commodities(commodities):
    cfg = yaml.safe_load((ROOT / "config" / "basket.yml").read_text())
    keys = set(commodities.loc[commodities["include"], "commodity_key"])
    for name, items in cfg["baskets"].items():
        unknown = set(items) - keys
        assert not unknown, f"basket {name} has unknown items: {unknown}"
    assert cfg["base_month"] < cfg["link_month"]


def test_markets_map_to_known_districts(ipc_areas):
    markets = seed("map_market.csv")
    assert len(markets) == 27
    assert markets["market_id"].is_unique
    assert (markets["geo_key"] == "M" + markets["market_id"]).all()
    districts = ipc_areas[ipc_areas["level"] == "district"]
    pairs = set(zip(districts["ipc_area_code"], districts["governorate_pcode"]))
    bad = [
        r.market_id
        for r in markets.itertuples()
        if (r.district_pcode, r.governorate_pcode) not in pairs
    ]
    assert not bad, f"markets with district/governorate not in IPC list: {bad}"
    lat, lon = markets["latitude"].astype(float), markets["longitude"].astype(float)
    assert lat.between(33.0, 34.8).all() and lon.between(35.0, 36.7).all()


def test_governorate_code_trap_is_explicit():
    # District prefix != governorate for Akkar (LB51 -> LB7) and Baalbek-El Hermel.
    markets = seed("map_market.csv").set_index("district_pcode")
    assert markets.loc["LB51", "governorate_pcode"] == "LB7"
    assert set(markets.loc[["LB21", "LB22"], "governorate_pcode"]) == {"LB8"}


def test_ipc_area_map(ipc_areas):
    assert set(ipc_areas["action"]) <= {"include", "quarantine"}
    assert not ipc_areas.duplicated(["ipc_area_code", "ipc_area_name"]).any()
    assert (ipc_areas["level"] == "district").sum() == 26
    inc = ipc_areas[ipc_areas["action"] == "include"]
    assert (inc["geo_key"] != "").all()
    quar = ipc_areas[ipc_areas["action"] == "quarantine"]
    assert (quar["reason"] != "").all()


def test_crisis_events():
    ev = seed("crisis_events.csv")
    dates = pd.to_datetime(ev["event_date"], format="%Y-%m-%d")
    assert dates.is_monotonic_increasing
    assert (dates.dt.strftime("%Y-%m") == ev["month"]).all()
    assert (ev["label"] != "").all()
