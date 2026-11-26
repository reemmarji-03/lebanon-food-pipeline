"""Unit tests for src/load/run_log.py, on a temporary warehouse file."""
import pytest

from src.extract import common
from src.load import load
from src.load.run_log import RunTracker


@pytest.fixture
def warehouse(tmp_path, monkeypatch):
    path = tmp_path / "warehouse.duckdb"
    monkeypatch.setattr(common, "WAREHOUSE", path)
    return path


def rows(sql):
    con = load.connect()
    try:
        return con.execute(sql).fetchall()
    finally:
        con.close()


def test_successful_run_and_stage(warehouse):
    t = RunTracker("r1", full=True)
    t.start()
    assert rows("SELECT status, full_run, ended_at FROM run_log") == [("running", True, None)]
    with t.stage("staging") as st:
        st.rows, st.detail = 42, "stg_wfp 42"
    t.finish("success", rows_extracted=10, rows_loaded=40, rows_quarantined=2)
    assert rows("SELECT stage, status, rows, detail FROM run_stage") == [("staging", "success", 42, "stg_wfp 42")]
    status, extracted, loaded, quarantined, ended = rows(
        "SELECT status, rows_extracted, rows_loaded, rows_quarantined, ended_at FROM run_log")[0]
    assert (status, extracted, loaded, quarantined) == ("success", 10, 40, 2) and ended is not None


def test_failed_stage_records_error_and_reraises(warehouse):
    t = RunTracker("r1", full=False)
    t.start()
    with pytest.raises(ValueError):
        with t.stage("load"):
            raise ValueError("T5 failed")
    assert rows("SELECT status, detail FROM run_stage") == [("failed", "ValueError: T5 failed")]


def test_bookkeeping_failure_does_not_stop_the_run(warehouse, monkeypatch, caplog):
    def broken(path=None):
        raise OSError("warehouse locked")

    monkeypatch.setattr(load, "connect", broken)
    t = RunTracker("r1", full=False)
    t.start()
    with t.stage("extract") as st:
        st.rows = 1
    t.finish("success")
    assert "run_log not written" in caplog.text
