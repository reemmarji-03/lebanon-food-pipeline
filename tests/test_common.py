"""Unit tests for src/extract/common.py: retries, backoff, 429, 4xx, raw writer and manifest.

No network: the HTTP session is replaced by a fake that returns scripted responses.
"""
import csv
import hashlib

import pytest
import requests

from src.extract import common


class FakeResponse:
    def __init__(self, status=200, text="ok", headers=None):
        self.status_code = status
        self.text = text
        self.headers = headers or {}
        self.content = text.encode()


class FakeSession:
    """Returns the scripted responses (or raises the scripted exceptions) in order."""

    def __init__(self, script):
        self.script = list(script)
        self.calls = 0

    def get(self, url, params=None, **kwargs):
        self.calls += 1
        item = self.script.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


@pytest.fixture
def sleeps(monkeypatch):
    waited = []
    monkeypatch.setattr(common, "_sleep", waited.append)
    return waited


def test_get_returns_first_success(sleeps):
    session = FakeSession([FakeResponse(200)])
    assert common.get("https://x", session=session).status_code == 200
    assert session.calls == 1 and sleeps == []


def test_get_retries_5xx_with_exponential_backoff(sleeps):
    session = FakeSession([FakeResponse(503), FakeResponse(502), FakeResponse(200)])
    assert common.get("https://x", session=session, backoff=1.0).status_code == 200
    assert session.calls == 3
    assert sleeps == [1.0, 2.0]


def test_get_honours_retry_after_on_429(sleeps):
    session = FakeSession([FakeResponse(429, headers={"Retry-After": "3"}), FakeResponse(200)])
    common.get("https://x", session=session)
    assert sleeps == [3.0]


def test_get_fails_fast_on_404_with_server_message(sleeps):
    session = FakeSession([FakeResponse(404, text="dataset not found")])
    with pytest.raises(requests.HTTPError, match="dataset not found"):
        common.get("https://x", session=session)
    assert session.calls == 1 and sleeps == []


def test_get_gives_up_after_max_retries(sleeps):
    session = FakeSession([FakeResponse(500)] * 3)
    with pytest.raises(requests.HTTPError, match="500"):
        common.get("https://x", session=session, max_retries=2)
    assert session.calls == 3 and len(sleeps) == 2


def test_get_retries_connection_errors(sleeps):
    session = FakeSession([requests.ConnectionError("down"), FakeResponse(200)])
    assert common.get("https://x", session=session).status_code == 200
    assert session.calls == 2



def test_get_retries_202_until_data_arrives(sleeps):
    session = FakeSession([FakeResponse(202, text=""), FakeResponse(200, text='{"data": []}')])
    assert common.get("https://x", session=session, backoff=1.0).text == '{"data": []}'
    assert session.calls == 2 and sleeps == [1.0]


def test_get_treats_an_empty_200_as_no_data(sleeps):
    session = FakeSession([FakeResponse(200, text=""), FakeResponse(200, text="date,price")])
    assert common.get("https://x", session=session).text == "date,price"


def test_get_fails_clearly_when_data_never_comes(sleeps):
    """HDX on Nov 25 2026: 202 with an empty text/html body on every try."""
    session = FakeSession([FakeResponse(202, text="", headers={"Content-Type": "text/html"})] * 3)
    with pytest.raises(common.NoDataResponse, match=r"202 Accepted 3 time\(s\) without data \(text/html\)"):
        common.get("https://x", session=session, max_retries=2)
    assert session.calls == 3 and len(sleeps) == 2


def test_no_data_counts_as_an_http_error_for_callers():
    assert issubclass(common.NoDataResponse, requests.HTTPError)

def test_user_agent_identifies_the_project():
    assert "DSC620" in common.SESSION.headers["User-Agent"]


def test_save_raw_keeps_bytes_and_writes_manifest(tmp_path, monkeypatch):
    monkeypatch.setattr(common, "ROOT", tmp_path)
    monkeypatch.setattr(common, "RAW", tmp_path / "data" / "raw")
    monkeypatch.setattr(common, "MANIFEST", tmp_path / "data" / "raw" / "manifest.csv")
    content = b"date,price\n2024-01-15,100\n"

    path = common.save_raw("wfp", "prices.csv", content, "https://example.org/prices.csv", 1)
    common.save_raw("wfp", "prices.csv", content, "https://example.org/prices.csv", 1)

    assert path.read_bytes() == content
    assert path.suffix == ".csv" and path.parent.parent.name == "wfp"
    with open(common.MANIFEST, newline="", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    assert len(rows) == 2  # one header, two lines: the second call appends
    assert rows[0]["sha256"] == hashlib.sha256(content).hexdigest()
    assert rows[0]["records"] == "1" and rows[0]["bytes"] == str(len(content))
