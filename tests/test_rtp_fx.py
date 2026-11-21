"""Unit tests for src/extract/rtp_fx.py. No network: HDX calls are replaced by fakes."""
import pytest

from src.extract import common, rtp_fx

CURRENCY = (b"ISO3,country,adm1_name,mkt_name,DATES,currency,exchange_rate_unofficial\r\n"
            b"LBN,Lebanon,Akkar,Akkar,2012-01-01,LBP,1507.5\r\n"
            b"LBN,Lebanon,Market Average,Market Average,2026-08-01,LBP,89504.61\r\n")

RESOURCES = [
    {"name": "Real Time Food Prices for Lebanon", "format": "CSV", "url": "https://hdx/food.csv", "last_modified": "a"},
    {"name": "Real Time Energy Prices for Lebanon", "format": "CSV", "url": "https://hdx/energy.csv", "last_modified": "a"},
    {"name": "Real Time Currency Prices for Lebanon", "format": "CSV", "url": "https://hdx/currency.csv", "last_modified": "a"},
]


class Resp:
    def __init__(self, content):
        self.content = content


@pytest.fixture
def downloads(tmp_path, monkeypatch):
    monkeypatch.setattr(common, "ROOT", tmp_path)
    monkeypatch.setattr(common, "DATA", tmp_path / "data")
    monkeypatch.setattr(common, "RAW", tmp_path / "data" / "raw")
    monkeypatch.setattr(common, "MANIFEST", tmp_path / "data" / "raw" / "manifest.csv")
    monkeypatch.setattr(common, "hdx_resources", lambda dataset_id: RESOURCES)
    urls = []

    def fake_get(url, **kwargs):
        urls.append(url)
        return Resp(CURRENCY)

    monkeypatch.setattr(common, "get", fake_get)
    return urls


def test_only_the_currency_file_is_downloaded(downloads):
    assert rtp_fx.extract() == 2  # no HXL row in RTP files: both data rows count
    assert downloads == ["https://hdx/currency.csv"]
    saved = list((common.RAW / "rtp").rglob("*.csv"))
    assert len(saved) == 1 and saved[0].name.startswith("currency_")
    assert saved[0].read_bytes() == CURRENCY


def test_unchanged_currency_file_is_skipped(downloads):
    rtp_fx.extract()
    assert rtp_fx.extract() == 0
    assert len(downloads) == 1
