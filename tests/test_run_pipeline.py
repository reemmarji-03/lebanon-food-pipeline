"""Unit tests for the extract stage of run_pipeline.py. Extractors are replaced by fakes: no network."""
import logging

import pytest

import run_pipeline
from src.extract import common, hapi_ipc, rtp_fx, watermark, wfp, worldbank
from src.load import load


@pytest.fixture
def fakes(tmp_path, monkeypatch):
    monkeypatch.setattr(common, "DATA", tmp_path / "data")
    monkeypatch.setattr(common, "WAREHOUSE", tmp_path / "warehouse.duckdb")   # run_log rows go here
    calls = []

    def fake(name, n):
        def extract(full=False, start_date=None):
            calls.append((name, full, start_date))
            return n
        return extract

    monkeypatch.setattr(wfp, "extract", fake("wfp", 10))
    monkeypatch.setattr(rtp_fx, "extract", fake("rtp_fx", 20))
    monkeypatch.setattr(worldbank, "extract", fake("worldbank", 30))
    monkeypatch.setattr(hapi_ipc, "extract", fake("hapi_ipc", 40))
    monkeypatch.setattr(run_pipeline, "run_transform", lambda full=False: {"stg_wfp": 1})
    monkeypatch.setattr(run_pipeline, "run_tests", lambda run_id: {"results": [], "stop": False, "accounting": {}})
    monkeypatch.setattr(run_pipeline, "run_load", lambda run_id: {"dimensions": {}, "facts": {}})
    monkeypatch.setattr(run_pipeline, "run_mart", lambda: {"mart_basket_index": 0})

    def fake_watermark():
        calls.append(("watermark",))
        return {}
    monkeypatch.setattr(run_pipeline, "run_watermark", fake_watermark)
    return {"calls": calls, "monkeypatch": monkeypatch}


@pytest.fixture
def logs(tmp_path, monkeypatch):
    monkeypatch.setattr(common, "ROOT", tmp_path)
    monkeypatch.setattr(common, "LOGS", tmp_path / "logs")
    root = logging.getLogger()
    before = list(root.handlers)
    yield
    for h in root.handlers[len(before):]:
        h.close()
        root.removeHandler(h)


def test_watermark_saved_after_a_successful_load(fakes, logs):
    assert run_pipeline.main([]) == 0
    assert fakes["calls"][-1] == ("watermark",)


def test_failed_load_leaves_watermarks_untouched(fakes, logs, monkeypatch):
    def failing_load(run_id):
        raise RuntimeError("disk full")

    monkeypatch.setattr(run_pipeline, "run_load", failing_load)
    assert run_pipeline.main([]) == 1
    assert ("watermark",) not in fakes["calls"]


def test_run_watermark_reads_the_warehouse(tmp_path, monkeypatch):
    monkeypatch.setattr(common, "DATA", tmp_path / "data")
    monkeypatch.setattr(common, "WAREHOUSE", tmp_path / "w.duckdb")
    con = load.connect()
    load.apply_schema(con)
    con.execute("""INSERT INTO fact_price (date_key, commodity_key, geo_key, price_lbp_std, fx_rate_used, n_obs,
                   run_id) VALUES (202608, 'rice', 'M1', 10, 10, 1, 'r')""")
    con.close()
    assert run_pipeline.run_watermark() == {"wfp": "2026-08", "rtp_fx": "2026-08"}
    assert watermark.read("wfp") == "2026-08"


def test_fact_check_failure_exits_1(fakes, tmp_path, monkeypatch):
    monkeypatch.setattr(common, "ROOT", tmp_path)
    monkeypatch.setattr(common, "LOGS", tmp_path / "logs")

    def failing_load(run_id):
        raise load.FactCheckFailed("T5 stop cand_fact_price 1 failed")

    monkeypatch.setattr(run_pipeline, "run_load", failing_load)
    root = logging.getLogger()
    before = list(root.handlers)
    try:
        assert run_pipeline.main([]) == 1
    finally:
        for h in root.handlers[len(before):]:
            h.close()
            root.removeHandler(h)


def test_runs_all_sources_in_order(fakes):
    results = run_pipeline.run_extract()
    assert [c[0] for c in fakes["calls"]] == ["wfp", "rtp_fx", "worldbank", "hapi_ipc"]
    assert {s: r["records"] for s, r in results.items()} == {
        "wfp": 10, "rtp_fx": 20, "worldbank": 30, "hapi_ipc": 40}
    assert all(r["status"] == "ok" for r in results.values())


def test_hapi_gets_watermark_unless_full(fakes):
    watermark.save("hapi_ipc", "2025-04-01")
    run_pipeline.run_extract(sources=["hapi_ipc"])
    run_pipeline.run_extract(full=True, sources=["hapi_ipc"])
    assert fakes["calls"] == [("hapi_ipc", False, "2025-04-01"), ("hapi_ipc", True, None)]


def test_one_failure_does_not_stop_the_others(fakes):
    def boom(full=False):
        raise RuntimeError("HDX down")

    fakes["monkeypatch"].setattr(rtp_fx, "extract", boom)
    results = run_pipeline.run_extract()
    assert results["rtp_fx"]["status"] == "failed"
    assert "HDX down" in results["rtp_fx"]["error"]
    assert results["hapi_ipc"]["records"] == 40
    assert "failed" in run_pipeline.summarise(results)


def test_main_exit_code_and_log_file(fakes, tmp_path, monkeypatch):
    monkeypatch.setattr(common, "ROOT", tmp_path)
    monkeypatch.setattr(common, "LOGS", tmp_path / "logs")
    root = logging.getLogger()
    before = list(root.handlers)
    try:
        assert run_pipeline.main([]) == 0
        fakes["monkeypatch"].setattr(wfp, "extract", lambda full=False: 1 / 0)
        assert run_pipeline.main(["--full"]) == 1
    finally:
        for h in root.handlers[len(before):]:
            h.close()
            root.removeHandler(h)
    logs = list((tmp_path / "logs").glob("pipeline_*.log"))
    assert logs and "Extract summary" in logs[0].read_text()


def test_main_stops_when_a_stop_test_fails(fakes, tmp_path, monkeypatch):
    from src.quality import tests
    monkeypatch.setattr(common, "ROOT", tmp_path)
    monkeypatch.setattr(common, "LOGS", tmp_path / "logs")
    failing = tests.Result("T7", tests.STOP, "manifest", 1, "wfp/prices 40702 -> 100")
    monkeypatch.setattr(run_pipeline, "run_tests", lambda run_id: {"results": [failing], "stop": True, "accounting": {}})
    root = logging.getLogger()
    before = list(root.handlers)
    try:
        assert run_pipeline.main([]) == 1
    finally:
        for h in root.handlers[len(before):]:
            h.close()
            root.removeHandler(h)


def run_log_rows():
    con = load.connect()
    try:
        run = con.execute("""SELECT status, full_run, rows_extracted, rows_loaded, rows_quarantined, error
                             FROM run_log""").fetchall()
        stages = con.execute("SELECT stage, status FROM run_stage ORDER BY started_at, stage").fetchall()
        return run, dict(stages)
    finally:
        con.close()


def test_successful_run_writes_run_log_and_every_stage(fakes, logs, monkeypatch):
    accounting = {"wfp": {"rows_in": 12, "rows_passed": 10, "rows_quarantined": 2}}
    monkeypatch.setattr(run_pipeline, "run_tests", lambda run_id: {"results": [], "stop": False,
                                                                   "accounting": accounting})
    assert run_pipeline.main(["--full"]) == 0
    run, stages = run_log_rows()
    assert run == [("success", True, 100, 10, 2, None)]                # 10 + 20 + 30 + 40 extracted
    assert stages == {s: "success" for s in ["extract", "staging", "tests", "load", "mart", "watermark"]}


def test_failed_stop_test_records_failed_run_up_to_that_stage(fakes, logs, monkeypatch):
    from src.quality import tests
    failing = tests.Result("T7", tests.STOP, "manifest", 1, "volume drop")
    monkeypatch.setattr(run_pipeline, "run_tests", lambda run_id: {"results": [failing], "stop": True,
                                                                   "accounting": {}})
    assert run_pipeline.main([]) == 1
    run, stages = run_log_rows()
    assert run[0][0] == "failed" and "T7" in run[0][5]
    assert stages == {"extract": "success", "staging": "success", "tests": "failed"}
    assert ("watermark",) not in fakes["calls"]


def test_extract_failure_is_recorded_with_the_source_error(fakes, logs, monkeypatch):
    monkeypatch.setattr(wfp, "extract", lambda full=False: 1 / 0)
    assert run_pipeline.main([]) == 1
    run, stages = run_log_rows()
    assert run[0][0] == "failed" and "wfp" in run[0][5] and "ZeroDivisionError" in run[0][5]
    assert run[0][2] == 90                                              # the other sources still ran
    assert stages == {"extract": "failed"}


def test_broken_row_accounting_fails_the_run(fakes, logs, monkeypatch):
    accounting = {"wfp": {"rows_in": 12, "rows_passed": 10, "rows_quarantined": 1}}   # one row lost
    monkeypatch.setattr(run_pipeline, "run_tests", lambda run_id: {"results": [], "stop": False,
                                                                   "accounting": accounting})
    assert run_pipeline.main([]) == 1
    assert "row accounting" in run_log_rows()[0][0][5]


def test_skip_extract_downloads_nothing_and_runs_the_other_stages(fakes, logs, monkeypatch, tmp_path):
    manifest = tmp_path / "manifest.csv"
    manifest.write_text("source,url,retrieved_at_utc,records,bytes,sha256,file\n", encoding="utf-8")
    monkeypatch.setattr(common, "MANIFEST", manifest)
    assert run_pipeline.main(["--full", "--skip-extract"]) == 0
    assert not [c for c in fakes["calls"] if c[0] != "watermark"]       # no extractor was called
    run, stages = run_log_rows()
    assert run[0][0] == "success" and run[0][2] == 0                     # 0 rows extracted
    assert stages == {s: "success" for s in ["extract", "staging", "tests", "load", "mart", "watermark"]}


def test_skip_extract_without_raw_data_fails_clearly(fakes, logs, monkeypatch, tmp_path):
    monkeypatch.setattr(common, "MANIFEST", tmp_path / "missing.csv")
    assert run_pipeline.main(["--skip-extract"]) == 1
    run, stages = run_log_rows()
    assert "no raw data yet" in run[0][5] and stages == {"extract": "failed"}
