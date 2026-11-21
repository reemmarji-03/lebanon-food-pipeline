"""Unit tests for src/extract/worldbank.py: page/per_page pagination. No network."""
import json

import pytest

from src.extract import common, worldbank


class Resp:
    def __init__(self, body, url):
        self.content = json.dumps(body).encode()
        self.url = url
        self._body = body

    def json(self):
        return self._body


def page_body(page, pages, n):
    meta = {"page": page, "pages": pages, "per_page": 50, "total": 50 * (pages - 1) + n}
    return [meta, [{"date": str(2000 + i), "value": float(i)} for i in range(n)]]


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setattr(common, "ROOT", tmp_path)
    monkeypatch.setattr(common, "RAW", tmp_path / "data" / "raw")
    monkeypatch.setattr(common, "MANIFEST", tmp_path / "data" / "raw" / "manifest.csv")
    monkeypatch.setattr(common, "_sleep", lambda s: None)
    calls = []
    return {"calls": calls, "monkeypatch": monkeypatch}


def test_fetch_indicator_follows_every_page(env):
    def fake_get(url, params=None, **kwargs):
        env["calls"].append(params["page"])
        body = page_body(params["page"], 2, 50 if params["page"] == 1 else 16)
        return Resp(body, f"{url}?page={params['page']}")

    env["monkeypatch"].setattr(common, "get", fake_get)
    assert worldbank.fetch_indicator("FP.CPI.TOTL.ZG") == 66
    assert env["calls"] == [1, 2]
    assert len(list((common.RAW / "worldbank").rglob("*.json"))) == 2  # one raw file per page


def test_extract_covers_both_indicators(env):
    seen = []

    def fake_get(url, params=None, **kwargs):
        seen.append(url.rsplit("/", 1)[-1])
        return Resp(page_body(1, 1, 10), url)

    env["monkeypatch"].setattr(common, "get", fake_get)
    assert worldbank.extract() == 20
    assert seen == ["FP.CPI.TOTL.ZG", "PA.NUS.FCRF"]


def test_api_error_message_raises(env):
    env["monkeypatch"].setattr(
        common, "get", lambda url, params=None, **kw: Resp([{"message": [{"value": "Invalid value"}]}], url))
    with pytest.raises(RuntimeError, match="World Bank API error"):
        worldbank.fetch_indicator("BAD.CODE")
