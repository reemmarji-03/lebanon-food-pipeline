"""Unit tests for src/extract/watermark.py. No network."""
import json

import pytest

from src.extract import common, watermark


@pytest.fixture(autouse=True)
def data_dir(tmp_path, monkeypatch):
    monkeypatch.setattr(common, "DATA", tmp_path / "data")
    return tmp_path / "data"


def test_read_is_none_before_first_save():
    assert watermark.read("hapi_ipc") is None
    assert watermark.read_all() == {}


def test_save_then_read_keeps_other_sources(data_dir):
    watermark.save("wfp", "2026-08")
    watermark.save("hapi_ipc", "2025-04-01")
    watermark.save("wfp", "2026-09")
    assert watermark.read("wfp") == "2026-09"
    assert watermark.read("hapi_ipc") == "2025-04-01"
    stored = json.loads((data_dir / "state" / "watermarks.json").read_text())
    assert stored == {"hapi_ipc": "2025-04-01", "wfp": "2026-09"}
    assert not (data_dir / "state" / "watermarks.json.tmp").exists()
