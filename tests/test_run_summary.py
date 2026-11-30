"""Unit tests for src/load/run_summary.py (the daily workflow's job summary)."""
import pytest

from src.extract import common
from src.load import load, run_summary
from src.load.run_log import RunTracker


@pytest.fixture
def warehouse(tmp_path, monkeypatch):
    path = tmp_path / "warehouse.duckdb"
    monkeypatch.setattr(common, "WAREHOUSE", path)
    return path


def summary():
    con = load.connect()
    try:
        return run_summary.latest_run_markdown(con)
    finally:
        con.close()


def test_no_run_recorded(warehouse):
    con = load.connect()
    load.apply_schema(con)
    con.close()
    assert "No run recorded" in summary()


def test_latest_successful_run_with_stages(warehouse):
    old = RunTracker("20261101T000000Z", full=True)
    old.start()
    old.finish("failed", error="old")
    t = RunTracker("20261130T060000Z", full=False)
    t.start()
    with t.stage("extract") as st:
        st.rows, st.detail = 12, "wfp 0 | hapi_ipc 12"
    with t.stage("load") as st:
        st.rows, st.detail = 10, "fact_price 10"
    t.finish("success", rows_extracted=12, rows_loaded=10, rows_quarantined=2)
    text = summary()
    assert "`20261130T060000Z`: ✅ success" in text
    assert "incremental" in text and "loaded: 10 · quarantined: 2" in text
    assert text.index("| extract |") < text.index("| load |")
    assert "wfp 0 \\| hapi_ipc 12" in text            # a pipe in a detail does not break the table
    assert "old" not in text                          # only the latest run


def test_failed_run_shows_error_and_failed_stage(warehouse):
    t = RunTracker("r1", full=True)
    t.start()
    with pytest.raises(ValueError):
        with t.stage("staging"):
            raise ValueError("bad file\nsecond line")
    t.finish("failed", error="StageFailed: staging")
    text = summary()
    assert "❌ failed" in text and "Error: `StageFailed: staging`" in text
    assert "| staging | ❌ failed |" in text and "ValueError: bad file second line" in text


def test_main_without_warehouse(warehouse, capsys):
    assert run_summary.main() == 0
    assert "No warehouse file" in capsys.readouterr().out


def test_main_reads_read_only(warehouse, capsys):
    t = RunTracker("r2", full=True)
    t.start()
    t.finish("success", rows_extracted=1, rows_loaded=1, rows_quarantined=0)
    assert run_summary.main() == 0
    assert "`r2`: ✅ success" in capsys.readouterr().out
