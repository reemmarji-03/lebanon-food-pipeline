"""Dashboard: data queries, every figure and the callbacks, on a small warehouse file built from the seeds,
a few fact rows and the real marts code. No browser needed."""
import pandas as pd
import pytest

from dashboard import app as A
from dashboard import data
from src.load import load
from src.transform import marts
from tests.test_marts import con as mart_con  # noqa: F401  (fixture: small in-memory warehouse)


@pytest.fixture
def warehouse(tmp_path, monkeypatch, mart_con):  # noqa: F811
    marts.build(mart_con)
    path = tmp_path / "warehouse.duckdb"
    mart_con.execute(f"ATTACH '{path}' AS file")
    mart_con.execute("COPY FROM DATABASE memory TO file")
    mart_con.execute("DETACH file")
    monkeypatch.setattr(data, "WAREHOUSE", path)
    con = load.connect(path)
    con.execute("""INSERT INTO run_log (run_id, started_at, ended_at, status, full_run, rows_extracted, rows_loaded,
                   rows_quarantined) VALUES ('20261127T120000Z', now(), now(), 'success', true, 10, 8, 2)""")
    con.execute("""INSERT INTO quarantine (source, natural_key, test_id, reason, run_id)
                   VALUES ('wfp', 'M1|x|2023-01', 'T3', 'priceflag=aggregate', 'r')""")
    con.execute("INSERT INTO ind_year VALUES (2019, 3.0, 100, 1507.5), (2022, 171.0, 300, 1507.5)")
    for geo, p1, p2 in [("LB11", 400, 300), ("LB32", 1500, 1200), ("LB35", 0, 0)]:   # phases 1-2 for the map
        for phase, pop in [("1", p1), ("2", p2)]:
            con.execute("""INSERT INTO fact_food_insecurity (analysis_key, geo_key, date_key, ipc_phase,
                           population_in_phase, population_analysed, run_id)
                           VALUES ('2022-09-01|current', ?, 202209, ?, ?, ?, 'r')""",
                        [geo, phase, pop, 1000 if geo == "LB11" else 3000 if geo == "LB32" else 500])
    con.close()
    return path


def test_queries_read_the_marts(warehouse):
    idx = data.basket_index()
    assert {"LB11", "LB32", "LB1", "LB3", "LBN"} <= set(idx["geo_key"])
    assert data.fx_index().loc[lambda d: d["date_key"] == 201901, "fx_index"].iloc[0] == 100
    items = data.item_prices(["LB3"], ["rice"])
    assert set(items["date_key"]) == {202210, 202211} and items["price_usd_std"].iloc[-1] == pytest.approx(6.0)   # median of 3 and 9
    assert len(data.affordability()) == 2 and data.affordability()["lat"].notna().all()
    assert data.quarantine_counts()["n_rows"].sum() == 1
    assert len(data.crisis_events()) >= 7


def test_trend_figure_both_currencies(warehouse):
    names = A._names()
    lbp = A.fig_trend(data.basket_index(), "LB11", "LBP", (2019, 2023), names, fx=data.fx_index(),
                      cpi=data.cpi_index(), events=data.crisis_events())
    traces = [t.name for t in lbp.data]
    assert "Food basket" in traces and "Market exchange rate" in traces
    assert lbp.layout.yaxis.type == "log"
    usd = A.fig_trend(data.basket_index(), "LB11", "USD", (2019, 2023), names,
                      items=data.item_prices(["LB11"], ["rice"]), item_names={"rice": "Rice"})
    assert [t.name for t in usd.data] == ["Rice (= 100 in Oct 2022)", "Food basket"]
    assert "Market exchange rate" not in [t.name for t in usd.data]
    gone = A.fig_trend(data.basket_index(), "LB11", "USD", (2012, 2014), names)
    assert "No basket index" in gone.layout.annotations[0].text


def test_ranked_scatter_map_national_health(warehouse):
    names = A._names()
    idx = data.basket_index()
    by_gov = A.fig_ranked(idx, None, "USD", 2023, names)
    assert set(by_gov.data[0].y) == {"Beirut", "Mount Lebanon"}
    by_district = A.fig_ranked(idx, "LB3", "USD", 2023, names, A._districts_of("LB3"))
    assert list(by_district.data[0].y) == ["Baabda"] and by_district.data[0].x[0] == pytest.approx(2.0)
    aff = data.affordability()
    scatter = A.fig_scatter(aff, "2022-09-01|current", "LB3", names)
    assert {t.name for t in scatter.data} == {"Mount Lebanon", "Other districts"}
    phases = data.ipc_phases_by_region("2022-09-01|current")
    shares = A.region_shares(phases).set_index("region")
    assert shares.loc["Beirut", "share"] == pytest.approx(0.3)
    assert shares.loc["Keserwan-Jbeil", "pop_analysed"] == 500       # Kesrwane counted apart from Mount Lebanon
    assert shares.loc["Mount Lebanon", "share"] == pytest.approx(0.1)
    choro = A.fig_choropleth(phases, data.boundaries(), "LB3")
    filled = {t.name: t for t in choro.data if t.name}
    assert len(filled) == 9 and filled["Akkar"].fillcolor == "#eeeeee"   # no data: grey
    assert filled["Keserwan-Jbeil"].line.width == 2.5                   # part of the chosen governorate LB3
    bars = A.fig_phase_bars(phases, None)
    assert [t.name for t in bars.data] == ["1 Minimal", "2 Stressed", "3 Crisis", "4 Emergency", "5 Famine"]
    tree = A.fig_treemap(data.item_prices_national(), "USD", 2023)
    assert "All items" in tree.data[0].labels and "Rice (Egyptian)" in tree.data[0].labels
    assert "Two exchange rates" in A.fig_fx_gap(data.fx_index(), data.official_fx()).layout.title.text
    gap = A.fig_price_gap(idx, data.official_fx())
    assert [t.name for t in gap.data if t.showlegend is not False] == ["At the official rate", "At the market rate (used here)"]
    national = A.fig_national(data.ipc_share(), idx)
    assert national.data[0].name == "Analysis (observed)"
    assert A.fig_quarantine(data.quarantine_counts()).data[0].x[0] == 1


def test_callbacks_and_layout(warehouse):
    options, value = A.district_options("LB3")
    assert [o["value"] for o in options] == A._districts_of("LB3") and value is None
    assert A.update_trend(None, "LB11", "USD", [2019, 2023], ["rice"]).data[-1].name == "Food basket"
    assert A.update_ranked("LB3", "LBP", [2019, 2023]).data[0].y[0] == "Baabda"
    scatter, map_fig, phase_fig = A.update_scatter("2022-09-01|current", None)
    assert len(scatter.data) == 1 and len(map_fig.data) == 10 and len(phase_fig.data) == 5
    assert "Rice (Egyptian)" in A.update_treemap("LBP", [2019, 2023]).data[0].labels
    layout = str(A.build_layout())
    assert "Prices and hunger" in layout and "Currency" in layout and "treemap" in layout
    assert "Health" not in layout and "mon-run" not in layout and "/engineering" in layout   # results only
    eng = str(A.page_for("/engineering/"))
    assert "Pipeline" in eng and "Health" in eng and "mon-run" in eng and "Last runs" in eng
    assert "Prices and hunger" in str(A.show_page("/")) and "Data last refreshed" in str(A.page_for(None))


def test_price_gap_converts_at_both_rates():
    idx = pd.DataFrame({"geo_key": ["LBN"] * 2, "date": pd.to_datetime(["2019-01-01", "2022-06-01"]),
                        "index_lbp": [100.0, 2000.0], "index_usd": [100.0, 80.0]})
    official = pd.DataFrame({"year": [2019, 2022], "official_fx": [1507.5, 1507.5]})
    fig = A.fig_price_gap(idx, official)
    at_official = [t for t in fig.data if t.name == "At the official rate"][0]
    assert list(at_official.y) == [100.0, 2000.0]                    # unchanged official rate: LBP index as is
    assert "25 times dearer" in fig.layout.title.text                # 2000 / 80


def test_click_sets_and_clears_the_governorate():
    click = {"points": [{"customdata": ["Baabda", "Mount Lebanon", 2, "LB3"]}]}
    assert A.governorate_from_click(click, None) == "LB3"
    assert A.governorate_from_click(click, "LB3") is None                      # click again: clear
    map_click = {"points": [{"customdata": ["Akkar", "LB7"]}]}
    assert A.governorate_from_click(map_click, "LB3") == "LB7"
    assert A.governorate_from_click(None, "LB3") == "LB3"


def test_layout_without_a_warehouse(tmp_path, monkeypatch):
    monkeypatch.setattr(data, "WAREHOUSE", tmp_path / "missing.duckdb")
    assert "run_pipeline.py" in str(A.build_layout())
    eng = str(A.build_engineering())
    assert "mon-run" in eng and "No warehouse yet" in eng                  # a first run can start from here
