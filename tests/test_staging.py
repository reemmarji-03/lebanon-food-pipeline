"""Unit tests for the staging models (src/transform/), on small fake inputs and the real seeds."""
import json
import math

import duckdb
import pandas as pd
import pytest

from src.transform import raw, staging, stg_ipc, stg_rtp_fx, stg_wfp, stg_worldbank


# ---------------------------------------------------------------- raw file selection

def write_manifest(tmp_path, entries):
    rows = []
    for source, retrieved, rel in entries:
        p = tmp_path / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text("x")
        rows.append({"source": source, "url": "u", "retrieved_at_utc": retrieved, "records": 1,
                     "bytes": 1, "sha256": "s", "file": rel})
    path = tmp_path / "manifest.csv"
    pd.DataFrame(rows).to_csv(path, index=False)
    return path


def test_parse_name_with_and_without_page():
    assert raw.parse_name("prices_161638Z.csv") == ("prices", 1)
    assert raw.parse_name("LBN_FP.CPI.TOTL.ZG_p2_163809Z.json") == ("LBN_FP.CPI.TOTL.ZG", 2)
    with pytest.raises(ValueError):
        raw.parse_name("notes.txt")


def test_latest_batch_takes_newest_pull_with_all_its_pages(tmp_path):
    m = write_manifest(tmp_path, [
        ("hapi_ipc", "2026-11-21T10:00:00+00:00", "raw/h/1/LBN_food_security_p1_100000Z.json"),
        ("hapi_ipc", "2026-11-21T10:00:01+00:00", "raw/h/1/LBN_food_security_p2_100001Z.json"),
        ("hapi_ipc", "2026-11-22T12:00:00+00:00", "raw/h/2/LBN_food_security_p1_120000Z.json"),
        ("hapi_ipc", "2026-11-22T12:00:01+00:00", "raw/h/2/LBN_food_security_p2_120001Z.json"),
        ("wfp", "2026-11-22T12:00:00+00:00", "raw/w/2/prices_120000Z.csv"),
    ])
    paths = raw.latest_batch("hapi_ipc", "LBN_food_security", m, tmp_path)
    assert [p.name for p in paths] == ["LBN_food_security_p1_120000Z.json", "LBN_food_security_p2_120001Z.json"]
    assert raw.latest_file("wfp", "prices", m, tmp_path).name == "prices_120000Z.csv"
    with pytest.raises(FileNotFoundError):
        raw.latest_batch("rtp", "currency", m, tmp_path)


def test_months_from_watermark_minus_overlap():
    assert raw.months_from(None, 3) is None
    assert str(raw.months_from("2026-08", 3)) == "2026-05"
    assert str(raw.months_from("2025-04-01", 3)) == "2025-01"


# ---------------------------------------------------------------- RTP

def test_rtp_national_rate_with_market_median_fallback():
    df = pd.DataFrame({
        "DATES": ["2023-01-01", "2023-01-01", "2023-01-01", "2023-02-01", "2023-02-01", "2023-03-01"],
        "mkt_name": ["Market Average", "Akkar", "Beirut", "Akkar", "Beirut", "Akkar"],
        "exchange_rate_unofficial": ["50000", "49000", "51000", "60000", "62000", ""],
    })
    out = stg_rtp_fx.transform(df)
    assert out["date_key"].tolist() == [202301, 202302]          # March has no rate at all
    assert out["fx_rate"].tolist() == [50000.0, 61000.0]
    assert out["rate_source"].tolist() == ["market_average", "median_of_markets"]



def test_rtp_since_keeps_only_the_overlap_window(tmp_path):
    rel = "data/raw/rtp/d/currency_100000Z.csv"
    (tmp_path / rel).parent.mkdir(parents=True)
    pd.DataFrame({"DATES": ["2023-01-01", "2023-02-01", "2023-03-01"], "mkt_name": ["Market Average"] * 3,
                  "exchange_rate_unofficial": ["50000", "60000", "70000"]}).to_csv(tmp_path / rel, index=False)
    manifest = tmp_path / "manifest.csv"
    pd.DataFrame([{"source": "rtp", "url": "u", "retrieved_at_utc": "2026-11-25T10:00:00+00:00", "records": 3,
                   "bytes": 1, "sha256": "x", "file": rel}]).to_csv(manifest, index=False)
    con = duckdb.connect(":memory:")
    assert stg_rtp_fx.build(con, manifest, tmp_path, since=pd.Period("2023-02", freq="M")) == 2
    assert stg_rtp_fx.build(con, manifest, tmp_path) == 3


def test_rtp_window_never_starts_after_wfp():
    p = lambda m: pd.Period(m, freq="M")
    assert staging.earliest(p("2026-05"), p("2026-02")) == p("2026-02")
    assert staging.earliest(p("2026-01"), p("2026-05")) == p("2026-01")      # WFP months still get a rate
    assert staging.earliest(None, p("2026-05")) is None                     # no WFP watermark: stage all
    assert staging.earliest(p("2026-05"), None) is None

# ---------------------------------------------------------------- World Bank

def test_cpi_index_chains_both_ways_and_stops_at_a_gap():
    infl = pd.Series({2017: 5.0, 2018: 10.0, 2019: 0.0, 2020: 100.0, 2021: None, 2022: 50.0})
    idx = stg_worldbank.cpi_index(infl)
    assert idx[2019] == 100 and idx[2020] == 200
    assert idx[2018] == pytest.approx(100 / 1.0)                 # 2019 inflation 0 %
    assert idx[2017] == pytest.approx(100 / 1.10)
    assert math.isnan(idx[2021]) and math.isnan(idx[2022])


def test_worldbank_pages_to_one_row_per_year():
    page = lambda code, rows: [{"page": 1}, [{"indicator": {"id": code}, "date": str(y), "value": v}
                                             for y, v in rows]]
    recs = stg_worldbank.records([
        page("FP.CPI.TOTL.ZG", [(2020, 84.9), (2019, 3.0), (2018, None)]),
        page("PA.NUS.FCRF", [(2020, 1507.5), (2019, 1507.5), (2018, 1507.5)]),
        [{"message": [{"id": "x"}]}],                            # an error page is skipped
    ])
    out = stg_worldbank.transform(recs).set_index("year")
    assert list(out.index) == [2018, 2019, 2020]
    assert out.loc[2020, "cpi_index_2019"] == pytest.approx(184.9)
    assert out.loc[2018, "cpi_index_2019"] == pytest.approx(100 / 1.03)   # uses 2019's inflation
    assert out.loc[2019, "official_fx"] == 1507.5


# ---------------------------------------------------------------- WFP

WFP_COLUMNS = ["date", "admin1", "admin2", "market", "market_id", "latitude", "longitude", "category",
               "commodity", "commodity_id", "unit", "priceflag", "pricetype", "currency", "price", "usdprice"]


def wfp_rows(*rows):
    hxl = ["#date", "#adm1+name", "", "", "", "", "", "", "#item+name", "", "#item+unit", "", "", "",
           "#value", "#value+usd"]
    return pd.DataFrame([hxl, *rows], columns=WFP_COLUMNS)


def row(date="2023-01-15", market="1689", commodity="Bread (pita)", unit="800 G", flag="actual",
        ptype="Retail", price="40000", usd="2.6"):
    return [date, "Beirut", "Beirut", "Beirut", market, "33.9", "35.5", "cereals and tubers",
            commodity, "1", unit, flag, ptype, "LBP", price, usd]


FX = pd.DataFrame({"date_key": [202301], "fx_rate": [50000.0]})


def test_wfp_drops_hxl_and_applies_br1_br2():
    out = stg_wfp.transform(wfp_rows(row()), FX)
    assert len(out) == 1
    r = out.iloc[0]
    assert r["natural_key"] == "M1689|bread_pita|2023-01"
    assert r["date_key"] == 202301 and r["geo_key"] == "M1689" and r["district_pcode"] == "LB11"
    assert r["price_lbp_std"] == pytest.approx(50000.0)          # 40,000 per 800 g
    assert r["price_usd_std"] == pytest.approx(1.0)
    assert r["raw_line"] == 3                                    # header, HXL, then this row
    assert pd.isna(r["exclude_reason"])


def test_wfp_exclude_reasons():
    out = stg_wfp.transform(wfp_rows(
        row(commodity="Exchange rate (unofficial)", unit="USD/LCU", flag="aggregate"),
        row(commodity="Exchange rate (unofficial)", unit="USD/LCU"),
        row(commodity="Caviar"),
        row(unit="3 KG"),
        row(market="9999"),
        row(date="2023-02-15"),                                  # no exchange rate: left for T8
    ), FX).set_index("raw_line")["exclude_reason"]
    assert out[3] == "not_observed"
    assert out[4] == "commodity_excluded"
    assert out[5] == "unmapped_commodity"
    assert out[6] == "unknown_unit"
    assert out[7] == "unmapped_market"
    assert pd.isna(out[8])


def test_wfp_placeholders_become_null_and_repeats_keep_last():
    out = stg_wfp.transform(wfp_rows(row(price="NA"), row(price="1000"), row(price="2000"),
                                     row(date="")), FX)
    assert len(out) == 2                                         # three repeats of one key -> one
    kept = out[out["date_key"].notna()].iloc[0]
    assert kept["price_raw"] == 2000
    assert out["date_key"].isna().sum() == 1                     # the empty date stays for T2


def test_wfp_since_keeps_only_the_overlap_window():
    out = stg_wfp.transform(wfp_rows(row(date="2022-12-15"), row()), FX, since=pd.Period("2023-01", "M"))
    assert out["date_key"].tolist() == [202301]


# ---------------------------------------------------------------- IPC

def ipc(phase, pop, code="LB11", name="Beirut", level=2, start="2023-10-01", kind="current", frac=None):
    return {"location_code": "LBN", "admin1_code": "LB1", "admin2_code": code if level else None,
            "admin2_name": name if level else None, "admin_level": level, "resource_hdx_id": "r1",
            "ipc_phase": phase, "ipc_type": kind, "population_in_phase": pop,
            "population_fraction_in_phase": frac, "reference_period_start": f"{start}T00:00:00",
            "reference_period_end": "2024-03-31T23:59:59"}


def test_ipc_maps_districts_national_and_placeholders_by_name():
    X = "LBN-XXX-XXX"
    out = stg_ipc.transform([
        ipc("all", 400000), ipc("3+", 100000),
        ipc("all", 5000000, level=0),
        ipc("all", 200000, code=X, name="El Koura & El Batroun"),
        ipc("all", 90000, code=X, name="Rachaya & Hasbaya"),
        ipc("all", 10, code="LB99", name="Nowhere"),
    ])
    g = out.set_index(["area_code", "area_name", "ipc_phase"])
    assert g.loc[("LB11", "Beirut", "3+"), "geo_key"] == "LB11"
    assert g.loc[("LB11", "Beirut", "3+"), "population_analysed"] == 400000
    assert g.loc[("LBN", "", "all"), "geo_key"] == "LBN"
    assert g.loc[(X, "El Koura & El Batroun", "all"), "geo_key"] == "LB5"
    assert g.loc[(X, "Rachaya & Hasbaya", "all"), "map_action"] == "quarantine"
    assert g.loc[("LB99", "Nowhere", "all"), "map_action"] == "unmapped"
    assert set(out["analysis_key"]) == {"2023-10-01|current"}
    assert set(out["date_key"]) == {202310}


def test_ipc_marks_duplicate_keys_for_t14():
    out = stg_ipc.transform([ipc("3", 1), ipc("3", 2), ipc("4", 3), ipc("3", 1, kind="First projection")])
    assert out["is_duplicate"].sum() == 2
    assert set(out["ipc_type"]) == {"current", "first projection"}


# ---------------------------------------------------------------- all four, end to end

def test_build_all_from_raw_files(tmp_path):
    def save(rel, content):
        p = tmp_path / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(content, encoding="utf-8")
        return rel

    rtp = pd.DataFrame({"DATES": ["2023-01-01"], "mkt_name": ["Market Average"],
                        "exchange_rate_unofficial": ["50000"]})
    wb = lambda code, v: json.dumps([{"page": 1}, [{"indicator": {"id": code}, "date": "2019", "value": v}]])
    entries = [
        ("rtp", save("data/raw/rtp/d/currency_100000Z.csv", rtp.to_csv(index=False))),
        ("worldbank", save("data/raw/worldbank/d/LBN_FP.CPI.TOTL.ZG_p1_100000Z.json", wb("FP.CPI.TOTL.ZG", 3.0))),
        ("worldbank", save("data/raw/worldbank/d/LBN_PA.NUS.FCRF_p1_100000Z.json", wb("PA.NUS.FCRF", 1507.5))),
        ("wfp", save("data/raw/wfp/d/prices_100000Z.csv", wfp_rows(row()).to_csv(index=False))),
        ("hapi_ipc", save("data/raw/hapi_ipc/d/LBN_food_security_p1_100000Z.json",
                          json.dumps({"data": [ipc("all", 1)]}))),
    ]
    manifest = tmp_path / "manifest.csv"
    pd.DataFrame([{"source": s, "url": "u", "retrieved_at_utc": "2026-11-25T10:00:00+00:00", "records": 1,
                   "bytes": 1, "sha256": "x", "file": f} for s, f in entries]).to_csv(manifest, index=False)
    con = duckdb.connect(":memory:")
    counts = staging.build_all(con, manifest=manifest, root=tmp_path)
    assert counts == {"stg_rtp_fx": 1, "stg_worldbank": 1, "stg_wfp": 1, "stg_ipc": 1}
    assert con.execute("SELECT price_usd_std FROM stg_wfp").fetchone()[0] == pytest.approx(1.0)
    again = staging.build_all(con, manifest=manifest, root=tmp_path)    # rebuilding replaces, never appends
    assert again == counts
