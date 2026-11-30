"""Pipeline monitor (dashboard/monitor.py), the live status file (src/load/run_log.py) and the lock wait
(src/load/load.open_db). No browser and no real pipeline run: subprocess.Popen is replaced."""
import json
import os
import re
from datetime import datetime, timezone
from pathlib import Path

import duckdb
import pandas as pd
import pytest
from dash import html

import run_pipeline
from dashboard import data, monitor
from src.extract import common
from src.load import load
from src.load.run_log import RunTracker, status_path

NOW = datetime(2026, 11, 30, 12, 0, 5, tzinfo=timezone.utc)


def text(component) -> str:
    """All text inside a Dash component tree."""
    if isinstance(component, (str, int, float)):
        return str(component)
    if component is None:
        return ""
    children = getattr(component, "children", None)
    if isinstance(children, (list, tuple)):
        return " ".join(text(c) for c in children)
    return text(children)


@pytest.fixture
def project(tmp_path, monkeypatch):
    """Warehouse, data/ and logs/ in tmp_path (logs/ is already moved by conftest.py)."""
    monkeypatch.setattr(common, "WAREHOUSE", tmp_path / "warehouse.duckdb")
    monkeypatch.setattr(common, "DATA", tmp_path / "data")
    monkeypatch.setattr(common, "MANIFEST", tmp_path / "data" / "raw" / "manifest.csv")
    monkeypatch.setattr(data, "WAREHOUSE", tmp_path / "warehouse.duckdb")
    monkeypatch.setattr(monitor, "_launched", None)
    return tmp_path


def write_status(**fields):
    status = {"run_id": "r1", "pid": os.getpid(), "full_run": False, "status": "running",
              "started_at": "2026-11-30 12:00:00", "ended_at": None, "error": None, "log_file": None, "stages": []}
    status.update(fields)
    status_path().parent.mkdir(parents=True, exist_ok=True)
    status_path().write_text(json.dumps(status))
    return status


# ----------------------------------------------------------------------------------------- status file

def test_tracker_writes_live_status_file(project):
    t = RunTracker("r1", full=True, log_file="logs/pipeline_r1.log")
    t.start()
    assert monitor.read_status()["status"] == "running"
    with t.stage("extract") as st:
        assert monitor.read_status()["stages"] == [
            {"stage": "extract", "status": "running", "started_at": monitor.read_status()["stages"][0]["started_at"],
             "ended_at": None, "rows": None, "detail": None}]
        st.rows, st.detail = 5, "wfp 5"
    with pytest.raises(ValueError):
        with t.stage("staging"):
            raise ValueError("bad file")
    t.finish("failed", error="StageFailed: staging")
    s = monitor.read_status()
    assert (s["status"], s["error"], s["log_file"], s["pid"]) == ("failed", "StageFailed: staging",
                                                                  "logs/pipeline_r1.log", os.getpid())
    assert [(e["stage"], e["status"], e["rows"]) for e in s["stages"]] == [("extract", "success", 5),
                                                                           ("staging", "failed", None)]
    assert s["stages"][1]["detail"] == "ValueError: bad file"
    assert not status_path().with_suffix(".tmp").exists()                  # replaced atomically


def test_status_file_failure_is_only_a_warning(project, monkeypatch, caplog):
    monkeypatch.setattr(common, "LOGS", project / "file_not_dir")
    (project / "file_not_dir").write_text("x")                             # mkdir under a file fails
    RunTracker("r1", full=False).start()
    assert "run status file not written" in caplog.text


def test_pipeline_passes_its_log_file(monkeypatch, project):
    seen = {}

    class Tracker(RunTracker):
        def __init__(self, run_id, full, log_file=None):
            seen["log_file"] = log_file
            super().__init__(run_id, full, log_file)

    monkeypatch.setattr(run_pipeline, "RunTracker", Tracker)
    monkeypatch.setattr(run_pipeline, "run_stages", lambda *a: None)
    assert run_pipeline.main([]) == 0
    assert Path(seen["log_file"]).name.startswith("pipeline_") and monitor.read_status()["status"] == "success"


def test_stage_names_match_the_pipeline():
    source = Path(run_pipeline.__file__).read_text()
    assert re.findall(r'tracker\.stage\("(\w+)"\)', source) == monitor.STAGES


# ----------------------------------------------------------------------------------------- state

def test_live_state(project):
    assert monitor.live_state(None) == "none"
    assert monitor.live_state(write_status()) == "running"                   # our own pid is alive
    assert monitor.live_state(write_status(pid=2 ** 22 + 12345)) == "interrupted"
    assert monitor.live_state(write_status(status="success")) == "success"
    assert monitor.read_status()["status"] == "success"


def test_read_status_tolerates_a_broken_file(project):
    assert monitor.read_status() is None
    status_path().parent.mkdir(parents=True, exist_ok=True)
    status_path().write_text("{not json")
    assert monitor.read_status() is None


def test_pid_alive():
    assert monitor.pid_alive(os.getpid()) and not monitor.pid_alive(None) and not monitor.pid_alive(2 ** 22 + 12345)


# ----------------------------------------------------------------------------------------- run button

class FakePopen:
    calls = []

    def __init__(self, cmd, **kwargs):
        FakePopen.calls.append((cmd, kwargs))
        self.pid, self.done = 4242, False

    def poll(self):
        return 0 if self.done else None


def test_start_run_launches_once(project, monkeypatch):
    FakePopen.calls = []
    monkeypatch.setattr(monitor.subprocess, "Popen", FakePopen)
    ok, msg = monitor.start_run(full=True)
    assert ok and "a full run" in msg
    cmd, kwargs = FakePopen.calls[0]
    assert cmd[1].endswith("run_pipeline.py") and cmd[2:] == ["--full"] and kwargs["cwd"] == common.ROOT
    assert monitor.start_run() == (False, "A run started from this page is still going.")
    monitor._launched.done = True
    write_status()                                                         # a terminal run is going
    assert monitor.start_run()[0] is False
    write_status(status="success")
    ok, msg = monitor.start_run()
    assert ok and "an incremental run" in msg and FakePopen.calls[-1][0][2:] == []


# ----------------------------------------------------------------------------------------- files

def test_log_tail_and_latest_log(project):
    assert monitor.log_tail(None) == "No log file yet."
    common.LOGS.mkdir(parents=True, exist_ok=True)
    (common.LOGS / "pipeline_20261101T000000Z.log").write_text("old\n")
    new = common.LOGS / "pipeline_20261130T000000Z.log"
    new.write_text("".join(f"line {i}\n" for i in range(50)))
    assert monitor.latest_log() == new
    tail = monitor.log_tail(None, n=3)
    assert tail == "line 47\nline 48\nline 49\n"
    assert monitor.log_tail(common.LOGS / "pipeline_20261101T000000Z.log") == "old\n"


def test_next_scheduled():
    assert monitor.next_scheduled(NOW) == datetime(2026, 12, 7, 4, 17, tzinfo=timezone.utc)          # Mon 30 Nov noon
    early = datetime(2026, 11, 30, 3, 0, tzinfo=timezone.utc)
    assert monitor.next_scheduled(early) == datetime(2026, 11, 30, 4, 17, tzinfo=timezone.utc)


def test_raw_summary_and_state_panel(project):
    assert monitor.raw_summary().empty
    common.MANIFEST.parent.mkdir(parents=True)
    pd.DataFrame([
        {"source": "wfp", "url": "u", "retrieved_at_utc": "2026-11-25T10:00:00+00:00", "records": 5, "bytes": 1,
         "sha256": "a" * 64, "file": "f1"},
        {"source": "wfp", "url": "u", "retrieved_at_utc": "2026-11-26T10:00:00+00:00", "records": 7, "bytes": 1,
         "sha256": "b" * 64, "file": "f2"},
        {"source": "wfp", "url": "u", "retrieved_at_utc": "2026-11-26T10:00:01+00:00", "records": 2, "bytes": 1,
         "sha256": "c" * 64, "file": "f3"}]).to_csv(common.MANIFEST, index=False)
    raw = monitor.raw_summary()
    assert raw[["source", "files_last", "records_last", "files"]].values.tolist() == [["wfp", 2, 9, 3]]
    state = Path(common.DATA) / "state"
    state.mkdir(parents=True)
    (state / "watermarks.json").write_text(json.dumps({"wfp": "2026-08"}))
    panel = text(monitor.state_panel(NOW))
    assert "Watermark wfp 2026-08" in panel and "Mon 07 Dec 04:17 UTC" in panel and "2 file(s), 9 records · 3 files kept" in panel


# ----------------------------------------------------------------------------------------- rendering

def test_flow_colours_and_not_reached():
    stages = [{"stage": "extract", "status": "success", "started_at": "2026-11-30 12:00:00",
               "ended_at": "2026-11-30 12:00:02", "rows": 1200, "detail": "wfp 0, hapi_ipc 1200"},
              {"stage": "staging", "status": "running", "started_at": "2026-11-30 12:00:02", "ended_at": None}]
    f = monitor.flow(stages, now=NOW)
    boxes = [c for c in f.children if "mon-stage" in (c.className or "")]
    assert len(boxes) == 6
    assert "1,200 rows · 2.0 s" in text(boxes[0]) and boxes[0].style["borderColor"] == monitor.STATUS_COLOR["success"]
    assert "running... 3.0 s" in text(boxes[1])
    assert "not reached" in text(boxes[5])
    stopped = monitor.flow(stages, interrupted=True, now=NOW)
    assert "interrupted" in text(stopped.children[2])


def test_banner_messages():
    run = {"run_id": "r1", "full_run": False, "started_at": "2026-11-30 12:00:00", "ended_at": None,
           "stages": [{"stage": "extract", "status": "success"}, {"stage": "load", "status": "running"}]}
    assert "Running: load (5 s)" in text(monitor.banner(run, "running", NOW)[0])
    assert "Interrupted during load" in text(monitor.banner(run, "interrupted", NOW)[0])
    failed = {**run, "ended_at": "2026-11-30 12:00:03", "error": "StageFailed: load",
              "stages": [{"stage": "load", "status": "failed"}]}
    assert "failed at load" in text(monitor.banner(failed, "failed", NOW)[0])
    assert "StageFailed: load" in text(monitor.banner(failed, "failed", NOW)[0])
    ok = {**run, "ended_at": "2026-11-30 12:00:03", "rows_extracted": 3, "rows_loaded": 2, "rows_quarantined": 1,
          "stages": [{"stage": "watermark", "status": "success"}]}
    assert "succeeded in 3 s" in text(monitor.banner(ok, "success", NOW)[0])
    assert "No live run status" in text(monitor.banner(None, "none", NOW)[0])


def test_fig_runs():
    assert len(monitor.fig_runs(pd.DataFrame()).data) == 0
    runs = pd.DataFrame({"run_id": ["a", "b"], "status": ["success", "failed"], "full_run": [True, False],
                         "started_at": pd.to_datetime(["2026-11-29 10:00", "2026-11-30 10:00"]),
                         "ended_at": pd.to_datetime(["2026-11-29 10:00:10", "2026-11-30 10:00:02"]),
                         "rows_extracted": [1, 2], "rows_loaded": [1, 2], "rows_quarantined": [0, 0]})
    fig = monitor.fig_runs(runs)
    assert [t.name for t in fig.data] == ["success", "failed"] and list(fig.data[0].y) == [10.0]


# ----------------------------------------------------------------------------------------- callbacks

def test_on_tick_live_and_picked(project):
    write_status(stages=[{"stage": "extract", "status": "running", "started_at": "2026-11-30 12:00:01"}])
    out = monitor.on_tick(1, "live", now=NOW)
    banner, live_flow, live_style, hist_style, _title, log, run_disabled, full_disabled, version = out
    assert "Running: extract" in text(banner) and live_style == {"display": "block"} and hist_style["display"] == "none"
    assert run_disabled and full_disabled and version == "r1|running" and log == "No log file yet."
    out = monitor.on_tick(2, "20261126T102959Z", now=NOW)
    assert out[2] == {"display": "none"} and out[3] == {"display": "block"}


def test_on_version_reads_history_when_idle(project):
    t = RunTracker("r9", full=False)
    t.start()
    with t.stage("extract") as st:
        st.rows = 3
    t.finish("success", rows_extracted=3, rows_loaded=3, rows_quarantined=0)
    fig, options, hist, _info = monitor.on_version("r9|success", "r9", now=NOW)
    assert [o["value"] for o in options] == ["live", "r9"] and len(fig.data) == 1
    assert "3 rows" in text(hist) and "not reached" in text(hist)
    busy = monitor.on_version("r10|running", "r9", now=NOW)
    assert busy[0] is monitor.dash.no_update and "locked" in text(busy[2])


def test_on_version_without_warehouse(project):
    fig, options, hist, _info = monitor.on_version("-|none", "live", now=NOW)
    assert options == [{"label": "Current / latest run (live)", "value": "live"}] and "No warehouse" in text(hist)


# ----------------------------------------------------------------------------------------- lock wait

def test_open_db_waits_for_a_lock(monkeypatch, tmp_path):
    attempts = []

    def fake_connect(path, read_only=False):
        attempts.append(read_only)
        if len(attempts) < 3:
            raise duckdb.IOException('IO Error: Could not set lock on file "x": Conflicting lock is held')
        return "connection"

    monkeypatch.setattr(load.duckdb, "connect", fake_connect)
    monkeypatch.setattr(load, "_sleep", lambda s: None)
    assert load.open_db(tmp_path / "w.duckdb", read_only=True) == "connection" and attempts == [True] * 3


def test_open_db_gives_up(monkeypatch, tmp_path):
    def locked(path, read_only=False):
        raise duckdb.IOException("Could not set lock on file")

    monkeypatch.setattr(load.duckdb, "connect", locked)
    monkeypatch.setattr(load, "_sleep", lambda s: None)
    with pytest.raises(duckdb.IOException):
        load.open_db(tmp_path / "w.duckdb", wait=0)


def test_open_db_raises_other_errors_at_once(monkeypatch, tmp_path):
    calls = []

    def broken(path, read_only=False):
        calls.append(1)
        raise duckdb.IOException("Cannot open file: permission denied")

    monkeypatch.setattr(load.duckdb, "connect", broken)
    with pytest.raises(duckdb.IOException):
        load.open_db(tmp_path / "w.duckdb")
    assert calls == [1]


def test_reader_waits_for_a_real_writer(tmp_path):
    """Real DuckDB: a read-only open succeeds once another connection to the file closes."""
    path = tmp_path / "w.duckdb"
    writer = duckdb.connect(str(path))
    writer.execute("CREATE TABLE t AS SELECT 1 AS a")
    writer.close()
    con = load.open_db(path, read_only=True, wait=1)
    assert con.execute("SELECT a FROM t").fetchone() == (1,)
    con.close()
