"""Unit tests for src/extract/hapi_ipc.py: limit/offset pagination, app identifier, redaction. No network."""
import csv
import json

import pytest

from src.extract import common, hapi_ipc


class Resp:
    def __init__(self, body, url):
        self.content = json.dumps(body).encode()
        self.url = url
        self._body = body

    def json(self):
        return self._body


def rows(n):
    return [{"admin2_code": f"LB{i}", "ipc_phase": "3+", "population_in_phase": i} for i in range(n)]


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setattr(common, "ROOT", tmp_path)
    monkeypatch.setattr(common, "RAW", tmp_path / "data" / "raw")
    monkeypatch.setattr(common, "MANIFEST", tmp_path / "data" / "raw" / "manifest.csv")
    monkeypatch.setattr(common, "_sleep", lambda s: None)
    monkeypatch.setenv("HAPI_APP_IDENTIFIER", "secret-id")
    calls = []

    def serve(sizes):
        """Fake common.get returning pages of the given sizes, recording the params of each call."""
        def fake_get(url, params=None, **kwargs):
            calls.append(params)
            n = sizes[len(calls) - 1]
            return Resp({"data": rows(n)}, f"{url}?app_identifier=secret-id&offset={params['offset']}")
        monkeypatch.setattr(common, "get", fake_get)

    return {"calls": calls, "serve": serve, "monkeypatch": monkeypatch}


def test_follows_offsets_until_short_page(env):
    env["serve"]([1000, 721])
    assert hapi_ipc.fetch_pages() == 1721
    assert [c["offset"] for c in env["calls"]] == [0, 1000]
    assert all(c["limit"] == 1000 and c["location_code"] == "LBN" for c in env["calls"])
    assert len(list((common.RAW / "hapi_ipc").rglob("*.json"))) == 2  # one raw file per page


def test_full_last_page_needs_one_empty_page(env):
    env["serve"]([2, 2, 0])
    assert hapi_ipc.fetch_pages(limit=2) == 4
    assert [c["offset"] for c in env["calls"]] == [0, 2, 4]


def test_start_date_passed_only_when_incremental(env):
    env["serve"]([5, 5])
    hapi_ipc.extract(start_date="2025-01-01")
    hapi_ipc.extract(full=True, start_date="2025-01-01")
    assert env["calls"][0]["start_date"] == "2025-01-01"
    assert "start_date" not in env["calls"][1]


def test_missing_app_identifier_fails_before_request(env):
    env["monkeypatch"].delenv("HAPI_APP_IDENTIFIER")
    env["serve"]([])
    with pytest.raises(RuntimeError, match="HAPI_APP_IDENTIFIER"):
        hapi_ipc.fetch_pages()
    assert env["calls"] == []


def test_manifest_url_has_no_app_identifier(env):
    env["serve"]([3])
    hapi_ipc.fetch_pages()
    with open(common.MANIFEST, encoding="utf-8") as f:
        line = list(csv.DictReader(f))[0]
    assert "secret-id" not in line["url"] and "offset=0" in line["url"]
    assert line["records"] == "3"


def test_unexpected_body_raises(env):
    env["monkeypatch"].setattr(common, "get", lambda url, params=None, **kw: Resp({"detail": "bad"}, url))
    with pytest.raises(RuntimeError, match="Unexpected HAPI response"):
        hapi_ipc.fetch_pages()


def test_redact_keeps_other_params():
    url = "https://x/api?app_identifier=abc&location_code=LBN&offset=0"
    assert hapi_ipc.redact(url) == "https://x/api?location_code=LBN&offset=0"
