"""Alerts (src/quality/alerts.py), stored test results, schema-drift checks, sandbox paths and --sources."""
import json
import os
import subprocess
import sys
from datetime import datetime, timezone

import pytest

import run_pipeline
from src.extract import common
from src.load import load
from src.quality import alerts, tests
from src.transform import raw

NOW = datetime(2026, 12, 7, 12, 0, tzinfo=timezone.utc)


@pytest.fixture
def con(tmp_path, monkeypatch):
    monkeypatch.setattr(common, "WAREHOUSE", tmp_path / "warehouse.duckdb")
    c = load.connect(tmp_path / "warehouse.duckdb")
    load.apply_schema(c)
    yield c
    c.close()


def add_run(con, run_id, status="success", full=False, started="2026-12-07 10:00:00", error=None):
    con.execute("INSERT INTO run_log (run_id, started_at, ended_at, status, full_run, error) VALUES (?, ?, ?, ?, ?, ?)",
                [run_id, started, started, status, full, error])


def add_result(con, run_id, test_id, severity, failed, detail=None):
    tests.save_results(con, run_id, [tests.Result(test_id, severity, "stg_wfp", failed, detail)])


def codes(found):
    return {a.code: a.level for a in found}


# ----------------------------------------------------------------------------------------- rules

def test_no_runs_is_info(con):
    assert codes(alerts.evaluate(con, NOW)) == {"no_runs": "info"}


def test_failed_run_is_critical_and_names_the_stage(con):
    add_run(con, "r1", "success", started="2026-12-06 10:00:00")
    add_run(con, "r2", "failed", error="StageFailed: extract failed for worldbank")
    con.execute("INSERT INTO run_stage (run_id, stage, status, started_at) VALUES ('r2', 'extract', 'failed', now())")
    found = alerts.evaluate(con, NOW)
    assert found[0].level == "critical" and found[0].title == "Last run failed at extract"
    assert "worldbank" in found[0].detail and alerts.worst(found) == "critical"


def test_quarantine_growth_warns_but_known_counts_are_info(con):
    add_run(con, "r1", started="2026-12-06 10:00:00")
    add_run(con, "r2")
    for run_id, t3, t4 in [("r1", 4, 0), ("r2", 4, 5)]:
        add_result(con, run_id, "T3", "quarantine", t3)
        add_result(con, run_id, "T4", "quarantine", t4)
    found = codes(alerts.evaluate(con, NOW))
    assert found["quarantine_grew:T4"] == "warning"
    assert found["quarantine_known:T3"] == "info"


def test_compares_only_with_the_same_kind_of_run(con):
    add_run(con, "full", full=True, started="2026-12-06 09:00:00")
    add_run(con, "inc", full=False)
    add_result(con, "full", "T6", "warn", 0)       # a full run checks other rows than an incremental one
    add_result(con, "inc", "T6", "warn", 3)
    assert codes(alerts.evaluate(con, NOW))["warn_known:T6"] == "info"


def test_failed_stop_test_is_critical(con):
    add_run(con, "r1", "failed")
    add_result(con, "r1", "T7", "stop", 1, "wfp_prices: 50% fewer rows")
    found = codes(alerts.evaluate(con, NOW))
    assert found["stop_test:T7"] == "critical" and found["never_succeeded"] == "warning"


def test_stale_run_and_stale_prices(con):
    add_run(con, "r1", started="2026-11-01 10:00:00")
    con.execute("CREATE OR REPLACE TABLE fact_price AS SELECT 202501 AS date_key")
    found = codes(alerts.evaluate(con, NOW))
    assert found["stale_run"] == "warning" and found["stale_prices"] == "warning"


def test_save_results_merges_the_two_halves_of_a_test(con):
    add_run(con, "r1")
    n = tests.save_results(con, "r1", [tests.Result("T15", "quarantine", "stg_ipc", 2, "a"),
                                       tests.Result("T15", "quarantine", "stg_ipc", 3, "b"),
                                       tests.Result("T15", "stop", "stg_ipc", 0)])
    assert n == 2
    rows = con.execute("SELECT severity, failed, passed, detail FROM data_test_result ORDER BY severity").fetchall()
    assert rows == [("quarantine", 5, False, "a; b"), ("stop", 0, True, None)]
    tests.save_results(con, "r1", [tests.Result("T15", "stop", "stg_ipc", 0)])     # a re-save replaces, never adds
    assert con.execute("SELECT count(*) FROM data_test_result").fetchone()[0] == 2


# ----------------------------------------------------------------------------------------- publish / notify

class FakeResponse:
    def __init__(self, ok=True):
        self.ok = ok

    def raise_for_status(self):
        if not self.ok:
            raise RuntimeError("HTTP 500")


def test_notify_posts_only_loud_alerts():
    sent = []
    post = lambda url, json, timeout: sent.append((url, json)) or FakeResponse()
    info = [alerts.Alert("info", "x", "known")]
    loud = [alerts.Alert("critical", "run_failed", "Last run failed at extract", "boom", "r1")]
    assert not alerts.notify(info, "r1", url="https://hook", post=post)
    assert not alerts.notify(loud, "r1", url="", post=post)
    assert alerts.notify(loud, "r1", url="https://hook", post=post)
    assert "Last run failed at extract" in sent[0][1]["text"] and sent[0][1]["content"]


def test_notify_failure_never_raises():
    loud = [alerts.Alert("warning", "w", "grew")]
    assert not alerts.notify(loud, "r1", url="https://hook", post=lambda *a, **k: FakeResponse(ok=False))


def test_publish_and_read(monkeypatch):
    monkeypatch.delenv("ALERT_WEBHOOK_URL", raising=False)
    path = alerts.publish([alerts.Alert("warning", "stale_run", "old")], "r9", now=NOW)
    doc = json.loads(path.read_text())
    assert doc["level"] == "warning" and doc["run_id"] == "r9" and alerts.read()["alerts"][0]["code"] == "stale_run"


def test_after_run_without_a_warehouse(tmp_path, monkeypatch):
    monkeypatch.setattr(common, "WAREHOUSE", tmp_path / "none.duckdb")
    monkeypatch.delenv("ALERT_WEBHOOK_URL", raising=False)
    found = alerts.after_run("r1")
    assert found[0].level == "critical" and alerts.read()["level"] == "critical"


# ----------------------------------------------------------------------------------------- schema drift, paths, flags

def test_require_columns():
    raw.require_columns(["a", "b"], ["a"], "X")
    with pytest.raises(raw.SchemaDrift, match=r"X: the source changed its format, missing column\(s\) \['price'\]"):
        raw.require_columns(["date", "value"], ["date", "price"], "X")


def test_wfp_staging_rejects_a_renamed_column():
    import pandas as pd

    from src.transform import stg_wfp
    df = pd.DataFrame({c: [] for c in stg_wfp.REQUIRED if c != "price"} | {"value": []})
    with pytest.raises(raw.SchemaDrift):
        stg_wfp.transform(df, pd.DataFrame(), None, None)


def test_data_and_logs_dirs_follow_the_environment(tmp_path):
    env = {**os.environ, "PIPELINE_DATA_DIR": str(tmp_path / "d"), "PIPELINE_LOGS_DIR": str(tmp_path / "l")}
    out = subprocess.run([sys.executable, "-c", "from src.extract import common as c; print(c.WAREHOUSE); print(c.LOGS)"],
                         cwd=common.ROOT, env=env, capture_output=True, text=True, check=True).stdout.split()
    assert out == [str(tmp_path / "d" / "warehouse.duckdb"), str(tmp_path / "l")]


def test_sources_flag_is_validated(capsys):
    with pytest.raises(SystemExit):
        run_pipeline.main(["--sources", "worldbank,nope"])
    assert "unknown source(s) ['nope']" in capsys.readouterr().err
