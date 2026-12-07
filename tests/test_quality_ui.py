"""Alert bar, alerts and data-test panels, and the failure-drills tab of the dashboard."""
import json
import os
from datetime import datetime, timezone

import pytest

from dashboard import app as A
from dashboard import data, drills_ui, quality_ui
from src.extract import common
from src.load import load
from src.quality import alerts, drills, tests
from tests.test_monitor import text, write_status

NOW = datetime(2026, 12, 7, 12, 0, tzinfo=timezone.utc)


@pytest.fixture
def project(tmp_path, monkeypatch):
    monkeypatch.setattr(common, "WAREHOUSE", tmp_path / "warehouse.duckdb")
    monkeypatch.setattr(data, "WAREHOUSE", tmp_path / "warehouse.duckdb")
    monkeypatch.setattr(drills, "drills_root", lambda: tmp_path / "drills")
    monkeypatch.setattr(drills_ui, "_launched", None)
    monkeypatch.delenv("ALERT_WEBHOOK_URL", raising=False)
    return tmp_path


def publish(*items):
    alerts.publish([alerts.Alert(*i) for i in items], "r1", now=NOW)


# ----------------------------------------------------------------------------------------- alert bar

def test_bar_on_the_results_page_only_when_something_is_wrong(project):
    assert quality_ui.alert_bar() is None                                  # no alerts file yet
    publish(("info", "quarantine_known:T3", "T3: 4 rows in quarantine"))
    assert quality_ui.alert_bar() is None
    publish(("critical", "run_failed", "Last run failed at extract", "boom"), ("warning", "stale_run", "old"))
    bar = text(quality_ui.alert_bar())
    assert "Critical" in bar and "Last run failed at extract (+1 more)" in bar and "Details" in bar


def test_bar_on_the_engineering_page(project):
    assert "No alerts yet" in text(quality_ui.alert_bar(engineering=True))
    publish(("info", "warn_known:T6", "T6: 3 rows flagged"))
    assert "Nothing needs attention after run r1 · 1 known issue(s), unchanged" in text(quality_ui.alert_bar(True))


def test_a_running_pipeline_takes_precedence(project):
    publish(("critical", "run_failed", "Last run failed at extract"))
    write_status(stages=[{"stage": "staging", "status": "running"}])
    assert "A pipeline run is going (staging)" in text(quality_ui.alert_bar())


def test_pages_include_the_bar(project):
    publish(("warning", "stale_run", "Last successful run was 9 days ago"))
    assert "Last successful run was 9 days ago" in text(A.page_for("/"))
    page = text(A.page_for("/engineering"))
    assert "Last successful run was 9 days ago" in page and "Follow drill" in page and "No test results" in page


# ----------------------------------------------------------------------------------------- panels

def test_alerts_panel(project):
    assert "run the pipeline once" in text(quality_ui.alerts_panel())
    publish(("warning", "quarantine_grew:T4", "T4: 5 rows quarantined, up from 0", "price too high"))
    panel = text(quality_ui.alerts_panel())
    assert "T4: 5 rows quarantined, up from 0" in panel and "quarantine_grew:T4 · run -" in panel


def test_tests_panel_shows_results_and_change(project):
    assert "No test results" in text(quality_ui.tests_panel())
    con = load.connect(project / "warehouse.duckdb")
    load.apply_schema(con)
    for run_id, started, t4 in [("r1", "2026-12-06 10:00", 0), ("r2", "2026-12-07 10:00", 5)]:
        con.execute("INSERT INTO run_log (run_id, started_at, status, full_run) VALUES (?, ?, 'success', false)",
                    [run_id, started])
        tests.save_results(con, run_id, [tests.Result("T4", "quarantine", "stg_wfp", t4),
                                          tests.Result("T7", "stop", "manifest", 0, "2 stems compared")])
    con.close()
    res = quality_ui.test_results()
    assert list(res["test_id"]) == ["T4", "T7"] and set(res["run_id"]) == {"r2"}
    panel = text(quality_ui.tests_panel())
    assert "Data tests of run r2" in panel and "quarantined" in panel and "+5 vs previous run" in panel
    assert "same as before" in panel


# ----------------------------------------------------------------------------------------- drills tab

def test_cards_describe_every_drill(project):
    cards = text(drills_ui.cards())
    assert all(d.title in cards for d in drills.DRILLS.values()) and cards.count("Never run") == len(drills.DRILLS)


def write_progress(drill_id, **fields):
    p = {"drill": drill_id, "pid": os.getpid(), "status": "passed", "started_at": "2026-12-07T10:00:00",
         "ended_at": "2026-12-07T10:01:00", "phases": {p: "success" for p in drills.PHASES},
         "checks": [{"check": "exit code 1", "ok": True, "observed": "exit 1"},
                    {"check": "critical alert raised", "ok": False, "observed": "alert level ok"}]}
    p.update(fields)
    path = drills.progress_path(drill_id)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(p))


def test_last_result_and_checks(project):
    write_progress("source_down", status="failed")
    assert drills_ui.last_result("source_down").startswith("FAILED 1 of 2 checks")
    checks = text(drills_ui.checks_view(drills.read_progress("source_down")))
    assert "A safeguard did NOT work" in checks and "alert level ok" in checks


def test_running_drill_needs_a_live_process(project):
    write_progress("bad_rows", status="running", pid=os.getpid())
    assert drills_ui.running_drill() == "bad_rows"
    write_progress("bad_rows", status="running", pid=999_999_999)
    assert drills_ui.running_drill() is None


def test_on_tick_follows_the_running_drill(project):
    write_progress("volume_drop", status="running", phases={"prepare": "success", "baseline": "running"})
    out = drills_ui.on_tick(1, "source_down", now=NOW)
    assert out[5] == "volume_drop" and out[6] is True and len(out) == 7 + len(drills.DRILLS)
    assert "running..." in text(out[0]) and "Running now..." in out[7 + list(drills.DRILLS).index("volume_drop")]


def test_start_launches_once(project, monkeypatch):
    class FakePopen:
        pid = 4242

        def __init__(self, cmd, **kwargs):
            self.cmd = cmd

        def poll(self):
            return None

    monkeypatch.setattr(drills_ui.subprocess, "Popen", FakePopen)
    ok, msg = drills_ui.start(["schema_change"])
    assert ok and "schema_change" in msg and drills_ui._launched.cmd[-3:] == ["-m", "src.quality.drills", "schema_change"]
    ok, msg = drills_ui.start(["bad_rows"])
    assert not ok and "already running" in msg


def test_drills_cli_lists(capsys):
    assert drills.main(["--list"]) == 0
    assert "source_down" in capsys.readouterr().out
    with pytest.raises(SystemExit):
        drills.main(["nope"])
