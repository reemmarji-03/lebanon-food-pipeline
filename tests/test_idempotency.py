"""Idempotency: running the pipeline a second time changes nothing (plan, section 6; milestone 2).

Each test runs run_pipeline.main() end to end (staging, tests, load, watermark) twice with the extractors
replaced by "nothing new upstream", which is exactly the situation of a re-run, and compares the
fingerprint of every warehouse table (src/quality/idempotency.py) after each run.

1. A small hand-made project (raw files + manifest in a temp folder): always runs, also in CI.
2. The real raw files in data/raw/: skipped when there are none (fresh clone, CI). It writes to a temporary
   warehouse and state folder, never to data/warehouse.duckdb or data/state/.
"""
import json
import logging

import pandas as pd
import pytest

import run_pipeline
from src.extract import common
from src.load import load
from src.quality import idempotency
from tests.test_staging import ipc, row, wfp_rows

REAL_MANIFEST = common.MANIFEST
PHASES = {"1": 400, "2": 300, "3": 200, "4": 80, "5": 20, "3+": 300, "all": 1000}


@pytest.fixture
def isolated(tmp_path, monkeypatch):
    """Warehouse, state and logs in tmp_path; extractors report nothing new."""
    monkeypatch.setattr(common, "WAREHOUSE", tmp_path / "warehouse.duckdb")
    monkeypatch.setattr(common, "DATA", tmp_path / "data")          # watermarks.json goes here
    monkeypatch.setattr(common, "LOGS", tmp_path / "logs")
    monkeypatch.setattr(run_pipeline, "run_extract", lambda full=False, sources=None: {
        s: {"status": "ok", "records": 0, "error": None, "seconds": 0.0} for s in run_pipeline.SOURCES})
    root = logging.getLogger()
    before = list(root.handlers)
    yield tmp_path
    for h in root.handlers[len(before):]:
        h.close()
        root.removeHandler(h)


def run(args):
    """One pipeline run; returns its exit code and the warehouse fingerprint afterwards."""
    code = run_pipeline.main(args)
    con = load.connect()
    try:
        return code, idempotency.fingerprint(con), con.execute(
            "SELECT status FROM run_log ORDER BY started_at DESC LIMIT 1").fetchone()[0]
    finally:
        con.close()


def assert_second_run_changes_nothing(first_args, second_args):
    code1, before, status1 = run(first_args)
    assert (code1, status1) == (0, "success")
    assert before["fact_price"][0] > 0 and before["fact_food_insecurity"][0] > 0
    code2, after, status2 = run(second_args)
    assert (code2, status2) == (0, "success")
    assert idempotency.differences(before, after) == []
    return before


# ------------------------------------------------------------------------------- hand-made project

def write_project(root):
    """Raw files for every source plus their manifest, as the extractors would leave them."""
    def save(source, rel, content):
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
        return {"source": source, "url": "u", "retrieved_at_utc": "2026-11-25T10:00:00+00:00", "records": 1,
                "bytes": 1, "sha256": "x", "file": rel}

    rtp = pd.DataFrame({"DATES": ["2023-01-01", "2023-02-01", "2023-03-01"], "mkt_name": ["Market Average"] * 3,
                        "exchange_rate_unofficial": ["50000", "60000", "70000"]})
    wfp = wfp_rows(row(date="2023-01-15"), row(date="2023-02-15", price="48000"),
                   row(date="2023-03-15", price="56000"), row(date="2023-03-15", market="1684", price="60000"),
                   row(date="2023-03-15", flag="aggregate"))                         # T3: quarantined
    wb = lambda code, v: json.dumps([{"page": 1}, [{"indicator": {"id": code}, "date": y, "value": v}
                                                   for y in ["2022", "2023"]]])
    areas = [dict(), dict(level=0), dict(code="LBN-XXX-XXX", name="Group 1")]       # Group 1: quarantined
    hapi = [ipc(ph, pop, frac=pop / 1000, **a) for a in areas for ph, pop in PHASES.items()]
    entries = [
        save("rtp", "data/raw/rtp/d/currency_100000Z.csv", rtp.to_csv(index=False)),
        save("worldbank", "data/raw/worldbank/d/LBN_FP.CPI.TOTL.ZG_p1_100000Z.json", wb("FP.CPI.TOTL.ZG", 200.0)),
        save("worldbank", "data/raw/worldbank/d/LBN_PA.NUS.FCRF_p1_100000Z.json", wb("PA.NUS.FCRF", 1507.5)),
        save("wfp", "data/raw/wfp/d/prices_100000Z.csv", wfp.to_csv(index=False)),
        save("hapi_ipc", "data/raw/hapi_ipc/d/LBN_food_security_p1_100000Z.json", json.dumps({"data": hapi})),
    ]
    manifest = root / "data/raw/manifest.csv"
    pd.DataFrame(entries).to_csv(manifest, index=False)
    return manifest


@pytest.fixture
def project(isolated, monkeypatch):
    monkeypatch.setattr(common, "ROOT", isolated)
    monkeypatch.setattr(common, "MANIFEST", write_project(isolated))
    return isolated


def test_second_full_run_changes_nothing(project):
    before = assert_second_run_changes_nothing(["--full"], ["--full"])
    assert before["fact_price"][0] == 4                         # 3 months in M1689 + 1 in M1684
    assert before["quarantine"][0] == 8                         # 1 WFP aggregate row + 7 Group 1 rows


def test_incremental_run_after_a_full_run_changes_nothing(project):
    assert_second_run_changes_nothing(["--full"], [])


def test_fingerprint_sees_a_changed_value(project):
    run(["--full"])
    con = load.connect()
    try:
        before = idempotency.fingerprint(con)
        con.execute("UPDATE fact_price SET run_id = 'other' WHERE geo_key = 'M1684'")   # one field, one row
        after = idempotency.fingerprint(con)
    finally:
        con.close()
    assert [d.split(":")[0] for d in idempotency.differences(before, after)] == ["fact_price"]


def test_fingerprint_ignores_quarantine_run_id_only(project):
    run(["--full"])
    con = load.connect()
    try:
        before = idempotency.fingerprint(con)
        con.execute("UPDATE quarantine SET run_id = 'later', quarantined_at = now()")
        assert idempotency.fingerprint(con) == before
        con.execute("UPDATE quarantine SET reason = 'changed' WHERE test_id = 'T3'")
        assert idempotency.differences(before, idempotency.fingerprint(con))
    finally:
        con.close()


# ------------------------------------------------------------------------------- real raw files

@pytest.mark.skipif(not REAL_MANIFEST.exists(), reason="no raw files in data/raw (run the extractors first)")
def test_real_data_second_run_changes_nothing(isolated):
    """Uses the real data/raw files; full run, then the incremental run the daily schedule would do."""
    before = assert_second_run_changes_nothing(["--full"], [])
    assert before["fact_price"][0] > 10_000
