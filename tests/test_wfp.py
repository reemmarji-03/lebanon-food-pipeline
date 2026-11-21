"""Unit tests for src/extract/wfp.py. No network: HDX calls are replaced by fakes."""
import csv

import pytest

from src.extract import common, wfp

PRICES = (b"date,admin1,market,commodity,unit,price\n"
          b"#date,#adm1+name,#loc+market+name,#item+name,#item+unit,#value\n"
          b"2024-01-15,Beirut,Beirut,Bread (pita),900 G,50000\n"
          b"2024-02-15,Beirut,Beirut,Bread (pita),900 G,52000\n")
MARKETS = (b"market,admin1,admin2\n#loc+market+name,#adm1+name,#adm2+name\n"
           b"Beirut,Beirut,Beirut\n")


def resources(modified="2026-11-01T00:00:00"):
    return [
        {"name": "Lebanon - Food Prices", "format": "CSV", "url": "https://hdx/prices.csv", "last_modified": modified},
        {"name": "Lebanon - Markets", "format": "CSV", "url": "https://hdx/markets.csv", "last_modified": modified},
    ]


class Resp:
    def __init__(self, content):
        self.content = content


@pytest.fixture
def env(tmp_path, monkeypatch):
    """Redirect data/ to a temp folder and fake HDX; returns the list of downloaded URLs."""
    monkeypatch.setattr(common, "ROOT", tmp_path)
    monkeypatch.setattr(common, "DATA", tmp_path / "data")
    monkeypatch.setattr(common, "RAW", tmp_path / "data" / "raw")
    monkeypatch.setattr(common, "MANIFEST", tmp_path / "data" / "raw" / "manifest.csv")
    downloads = []
    state = {"resources": resources()}
    monkeypatch.setattr(common, "hdx_resources", lambda dataset_id: state["resources"])

    def fake_get(url, **kwargs):
        downloads.append(url)
        return Resp(PRICES if "prices" in url else MARKETS)

    monkeypatch.setattr(common, "get", fake_get)
    return {"downloads": downloads, "state": state, "tmp": tmp_path}


def test_count_records_skips_header_and_hxl_row():
    assert common.count_csv_records(PRICES) == 2
    assert common.count_csv_records(MARKETS) == 1


def test_first_run_saves_both_files_with_manifest(env):
    assert wfp.extract() == 3
    with open(common.MANIFEST, newline="", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    assert sorted(r["records"] for r in rows) == ["1", "2"]
    assert len(list((common.RAW / "wfp").rglob("*.csv"))) == 2


def test_second_run_skips_unchanged_files(env):
    wfp.extract()
    assert wfp.extract() == 0
    assert len(env["downloads"]) == 2  # only the first run downloaded


def test_changed_file_on_hdx_is_downloaded_again(env):
    wfp.extract()
    env["state"]["resources"] = resources(modified="2026-12-01T00:00:00")
    assert wfp.extract() == 3
    assert len(env["downloads"]) == 4


def test_full_forces_download(env):
    wfp.extract()
    assert wfp.extract(full=True) == 3


def test_missing_prices_file_fails_clearly(env):
    env["state"]["resources"] = [{"name": "Lebanon - Markets", "format": "CSV", "url": "https://hdx/markets.csv"}]
    with pytest.raises(RuntimeError, match="prices"):
        wfp.extract()
