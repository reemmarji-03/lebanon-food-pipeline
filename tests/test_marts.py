"""marts.build on a small in-memory warehouse: real dimensions from the seeds, a few hand-made fact rows."""
import pytest

from src.load import load
from src.transform import marts


@pytest.fixture
def con():
    con = load.connect(":memory:")
    load.apply_schema(con)
    load.load_dimensions(con, last_month="2023-12")
    # Beirut (M1689) and Baabda's two markets (M1686, M10076): old basket in Jan 2019 and Oct 2022,
    # new basket in Oct 2022 and Nov 2022. Every price doubles from Jan 2019 to Oct 2022.
    old = ["lentils_red", "sunflower_oil", "eggs", "cheese_picon", "beef_canned"]
    new = ["bread_pita", "rice", "sugar", "sunflower_oil", "eggs", "chickpeas", "bulgur", "beans_white"]
    rows = []
    for market, factor in [("M1689", 1.0), ("M1686", 1.0), ("M10076", 3.0)]:
        rows += [(201901, c, market, 1.0 * factor) for c in old]
        rows += [(202210, c, market, 2.0 * factor) for c in set(old) | set(new)]
        rows += [(202211, c, market, 3.0 * factor) for c in new]                  # +50 % on Oct 2022
    for date_key, c, market, usd in rows:
        con.execute("""INSERT INTO fact_price (date_key, commodity_key, geo_key, price_lbp_std, price_usd_std,
                       fx_rate_used, n_obs, run_id) VALUES (?, ?, ?, ?, ?, 1, 1, 'r')""",
                    [date_key, c, market, usd * 1000, usd])
    con.execute("INSERT INTO dim_ipc_analysis VALUES ('2022-09-01|current', 'r', '2022-09-01', '2022-12-31', 'current')")
    for geo, analysed, p3 in [("LB11", 1000, 300), ("LB32", 3000, 300), ("LBN", 5000, 1000)]:
        for phase, pop in [("3", p3), ("4", 0), ("5", 0), ("all", analysed)]:
            con.execute("""INSERT INTO fact_food_insecurity (analysis_key, geo_key, date_key, ipc_phase,
                           population_in_phase, population_analysed, run_id)
                           VALUES ('2022-09-01|current', ?, 202209, ?, ?, ?, 'r')""", [geo, phase, pop, analysed])
    yield con
    con.close()


def test_build_fills_three_marts(con):
    counts = marts.build(con)
    assert counts["mart_affordability_vs_ipc"] == 2                         # Beirut and Baabda
    idx = con.execute("""SELECT geo_key, date_key, basket, index_usd, n_districts FROM mart_basket_index
                         ORDER BY geo_key, date_key""").df().set_index(["geo_key", "date_key"])
    assert idx.loc[("LB11", 202210), "index_usd"] == pytest.approx(200)
    assert idx.loc[("LB11", 202211), "index_usd"] == pytest.approx(300)     # chain: 200 x 1.5
    assert idx.loc[("LB32", 202211), "index_usd"] == pytest.approx(300)     # two markets: median, same ratios
    assert idx.loc[("LBN", 202211), "n_districts"] == 2
    lbp = con.execute("SELECT index_lbp FROM mart_basket_index WHERE geo_key = 'LB11' AND date_key = 202211").fetchone()[0]
    assert lbp == pytest.approx(300)

    shares = con.execute("""SELECT geo_key, level, phase3plus_share, method FROM mart_ipc_share""").df().set_index("geo_key")
    assert shares.loc["LB11", "phase3plus_share"] == pytest.approx(0.3)
    assert shares.loc["LBN", "method"] == "reported"
    assert shares.loc["LB3", "method"] == "rollup" and shares.loc["LB3", "phase3plus_share"] == pytest.approx(0.1)

    mart = con.execute("SELECT * FROM mart_affordability_vs_ipc ORDER BY district_pcode").df().set_index("district_pcode")
    assert mart.loc["LB11", "basket_index_at_ipc"] == pytest.approx(250)    # mean of Oct (200) and Nov (300)
    assert mart.loc["LB11", "basket_rise_pct"] == pytest.approx(1.5)
    assert mart.loc["LB11", "n_months"] == 2 and mart.loc["LB11", "district_name"] == "Beirut"
    assert mart.loc["LB32", "phase3plus_share"] == pytest.approx(0.1)


def test_rebuild_gives_identical_marts(con):
    marts.build(con)
    first = {t: con.execute(f"SELECT * FROM {t} ORDER BY ALL").fetchall() for t in
             ["mart_basket_index", "mart_ipc_share", "mart_affordability_vs_ipc"]}
    marts.build(con)
    assert first == {t: con.execute(f"SELECT * FROM {t} ORDER BY ALL").fetchall() for t in first}
