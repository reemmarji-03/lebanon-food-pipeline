"""Unit tests for the business rules in src/transform/rules.py."""
import math

import pandas as pd

from src.transform import rules


def test_br1_divides_by_quantity_and_nulls_unknown_units():
    out = rules.br1_price_per_std_unit(pd.Series([900.0, 50000.0, 100.0, 100.0]),
                                       pd.Series([0.9, 5, None, 0]))
    assert out[0] == 1000.0 and out[1] == 10000.0
    assert math.isnan(out[2]) and math.isnan(out[3])


def test_br2_uses_market_rate_and_nulls_missing_rate():
    out = rules.br2_usd(pd.Series([89500.0, 1000.0]), pd.Series([89500.0, None]))
    assert out[0] == 1.0
    assert math.isnan(out[1])


def test_br3_only_retail_actual_is_observed():
    out = rules.br3_is_observed(pd.Series(["Retail", "Retail", "Wholesale"]),
                                pd.Series(["actual", "aggregate", "actual"]))
    assert out.tolist() == [True, False, False]


# ------------------------------------------------------------------------------- BR4-BR8
import pytest

BASKET = rules.Basket(base=201901, link=202210, old=("a", "b"), new=("b", "c"), min_share=0.7)


def prices(rows):
    return pd.DataFrame(rows, columns=["geo_key", "commodity_key", "date_key", "price_usd_std"])


def test_basket_min_items_rounds_up():
    real = rules.Basket(201901, 202210, ("1", "2", "3", "4", "5"), tuple("12345678"), 0.7)
    assert real.min_items(real.old) == 4 and real.min_items(real.new) == 6
    assert BASKET.min_items(BASKET.old) == 2


def test_br4_old_basket_then_chain_linked_new_basket():
    p = prices([
        ("LB11", "a", 201901, 1.0), ("LB11", "b", 201901, 2.0),
        ("LB11", "a", 202210, 1.5), ("LB11", "b", 202210, 3.0),            # both x1.5 -> 150
        ("LB11", "c", 202210, 10.0),
        ("LB11", "b", 202301, 3.6), ("LB11", "c", 202301, 12.0),           # both x1.2 vs Oct 2022 -> 180
    ])
    out = rules.br4_basket_index(p, BASKET).set_index("date_key")
    assert out.loc[201901, "index"] == pytest.approx(100)
    assert out.loc[202210, "index"] == pytest.approx(150) and out.loc[202210, "basket"] == "old"
    assert out.loc[202301, "index"] == pytest.approx(180) and out.loc[202301, "basket"] == "new"
    assert out.loc[202301, "n_items"] == 2


def test_br4_needs_enough_items_and_a_link_level():
    p = prices([
        ("LB11", "a", 201901, 1.0), ("LB11", "b", 201901, 2.0),
        ("LB11", "a", 202001, 2.0),                                          # 1 of 2 items: below 70 %
        ("LB21", "b", 202210, 3.0), ("LB21", "c", 202210, 1.0),              # no Jan 2019 base: no chain
        ("LB21", "b", 202301, 3.0), ("LB21", "c", 202301, 1.0),
    ])
    out = rules.br4_basket_index(p, BASKET)
    assert list(zip(out["geo_key"], out["date_key"])) == [("LB11", 201901)]


def test_br4_rollup_means_districts_and_counts_them():
    d = pd.DataFrame({"geo_key": ["LB31", "LB32", "LB11"], "date_key": [202301] * 3, "basket": ["new"] * 3,
                      "index_usd": [100.0, 200.0, 120.0], "n_items": [6, 8, 7]})
    geo = pd.DataFrame({"district_pcode": ["LB31", "LB32", "LB11"], "governorate_pcode": ["LB3", "LB3", "LB1"]})
    out = rules.br4_rollup(d, geo).set_index("geo_key")
    assert out.loc["LB3", "index_usd"] == 150 and out.loc["LB3", "n_districts"] == 2 and out.loc["LB3", "n_items"] == 6
    assert out.loc["LBN", "index_usd"] == pytest.approx(140) and out.loc["LBN", "level"] == "national"


def ipc_rows(geo, analysed, p3, p4, p5, reported_3plus=None, analysis="2023-10-01|current"):
    rows = [(analysis, geo, ph, pop, analysed) for ph, pop in [("3", p3), ("4", p4), ("5", p5), ("all", analysed)]]
    if reported_3plus is not None:
        rows.append((analysis, geo, "3+", reported_3plus, analysed))
    return rows


def test_br5_uses_counts_of_phases_3_to_5():
    ipc = pd.DataFrame(ipc_rows("LB11", 400_000, 90_000, 20_000, 0, reported_3plus=109_999),
                       columns=["analysis_key", "geo_key", "ipc_phase", "population_in_phase", "population_analysed"])
    r = rules.br5_phase3plus(ipc).iloc[0]
    assert r["phase3plus_pop"] == 110_000 and r["phase3plus_share"] == pytest.approx(0.275)


def test_br6_weights_districts_by_population_and_includes_merged_parts():
    cols = ["analysis_key", "geo_key", "ipc_phase", "population_in_phase", "population_analysed"]
    ipc = pd.DataFrame(ipc_rows("LB52", 100, 10, 0, 0) + ipc_rows("LB56", 300, 90, 0, 0)
                       + ipc_rows("LB5", 100, 50, 0, 0), columns=cols)       # LB5 = a merged part of North
    geo = pd.DataFrame({"geo_key": ["LB52", "LB56", "LB5"], "level": ["district", "district", "governorate"],
                        "governorate_pcode": ["LB5", "LB5", "LB5"]})
    out = rules.br6_governorate_rollup(rules.br5_phase3plus(ipc), geo).iloc[0]
    assert out["geo_key"] == "LB5" and out["n_areas"] == 3
    assert out["phase3plus_share"] == pytest.approx(150 / 500)              # not the mean of 0.1, 0.3, 0.5


def test_br7_br8_average_over_the_analysis_period():
    index = pd.DataFrame({"geo_key": ["LB11"] * 4, "date_key": [202309, 202310, 202311, 202404],
                          "index_usd": [999.0, 150.0, 170.0, 999.0], "n_items": [8, 7, 6, 8]})
    analyses = pd.DataFrame({"analysis_key": ["2023-10-01|current"], "start_key": [202310], "end_key": [202403]})
    r = rules.br7_basket_at_analysis(index, analyses).iloc[0]
    assert r["basket_index_at_ipc"] == 160 and r["n_months"] == 2 and r["n_basket_items"] == 6
    assert rules.br8_basket_rise(pd.Series([160.0, 80.0])).tolist() == pytest.approx([0.6, -0.2])
