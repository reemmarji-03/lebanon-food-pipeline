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


@pytest.fixture
def warehouse():
    from src.load import load
    con = load.connect(":memory:")
    load.apply_schema(con)
    yield con
    con.close()


def test_loaded_values_empty_warehouse_saves_nothing(warehouse):
    assert watermark.loaded_values(warehouse) == {}


def test_loaded_values_from_facts_and_current_analyses(warehouse):
    warehouse.execute("""INSERT INTO fact_price (date_key, commodity_key, geo_key, price_lbp_std, price_usd_std,
                                                 fx_rate_used, n_obs, run_id)
                         VALUES (202607, 'rice', 'M1', 10, 1, 10, 1, 'r'),
                                (202608, 'rice', 'M1', 10, NULL, NULL, 1, 'r')""")   # Aug: no market rate yet
    warehouse.execute("""INSERT INTO dim_ipc_analysis VALUES
                         ('2026-09-01|current', 'x', DATE '2026-09-01', DATE '2027-02-28', 'current'),
                         ('2027-03-01|first projection', 'x', DATE '2027-03-01', DATE '2027-07-31',
                          'first projection')""")
    assert watermark.loaded_values(warehouse) == {"wfp": "2026-08", "rtp_fx": "2026-07", "hapi_ipc": "2026-09-01"}


def test_advance_never_moves_backwards():
    watermark.advance({"wfp": "2026-08", "hapi_ipc": "2026-09-01"})
    saved = watermark.advance({"wfp": "2026-05", "hapi_ipc": "2027-03-01", "rtp_fx": "2026-08"})
    assert saved == {"wfp": "2026-08", "hapi_ipc": "2027-03-01", "rtp_fx": "2026-08"}
