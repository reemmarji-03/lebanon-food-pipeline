"""MongoDB bonus (src/nosql/mongo_ipc.py) on mongomock: no MongoDB server needed, so it also runs in CI."""
import json

import pandas as pd
import pytest

mongomock = pytest.importorskip("mongomock")

from src.nosql import mongo_ipc as M  # noqa: E402


def record(phase, pop, start="2023-10-01", kind="current", level=0, area=None):
    return {"location_code": "LBN", "location_name": "Lebanon", "admin1_code": None,
            "admin2_code": area, "admin2_name": area, "admin_level": level, "resource_hdx_id": "r",
            "ipc_phase": phase, "ipc_type": kind, "population_in_phase": pop,
            "population_fraction_in_phase": None, "reference_period_start": f"{start}T00:00:00",
            "reference_period_end": "2024-03-31T23:59:59"}


def write_pulls(tmp_path, pulls):
    """pulls: [(retrieved_at, [page records, ...]), ...] -> raw files + manifest, like the extractor writes."""
    rows = []
    for i, (retrieved, pages) in enumerate(pulls):
        for page, recs in enumerate(pages, start=1):
            rel = f"data/raw/hapi_ipc/d{i}/LBN_food_security_p{page}_1{i}000{page}Z.json"
            path = tmp_path / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps({"data": recs}), encoding="utf-8")
            rows.append({"source": "hapi_ipc", "url": "https://hapi/x?limit=1000", "retrieved_at_utc": retrieved,
                         "records": len(recs), "bytes": 1, "sha256": f"s{i}{page}", "file": rel})
    manifest = tmp_path / "manifest.csv"
    pd.DataFrame(rows).to_csv(manifest, index=False)
    return manifest


@pytest.fixture
def db():
    return mongomock.MongoClient()["lebanon_food_test"]


def test_pages_stored_as_documents_and_reloading_never_duplicates(tmp_path, db):
    m = write_pulls(tmp_path, [("2026-11-22T12:30:21+00:00", [[record("all", 100), record("3", 20)],
                                                               [record("4", 5)]])])
    pages = M.raw_pages(m, tmp_path)
    assert [p["_meta"]["page"] for p in pages] == [1, 2] and len(pages[0]["data"]) == 2
    assert M.store(db, pages) == {"inserted": 2, "replaced": 0, "pages_in_collection": 2}
    assert M.store(db, pages) == {"inserted": 0, "replaced": 2, "pages_in_collection": 2}
    doc = db[M.COLLECTION].find_one({"_meta.page": 1})
    assert doc["data"][1]["ipc_phase"] == "3" and doc["_meta"]["sha256"] == "s01"   # stored as the API sent it


def test_aggregation_answers_phase3plus_share_per_analysis(tmp_path, db):
    m = write_pulls(tmp_path, [("2026-11-22T12:30:21+00:00", [[
        record("all", 1000), record("1", 300), record("2", 400), record("3", 200), record("4", 80), record("5", 20),
        record("3+", 300),                                                   # HAPI's own total: not added again
        record("all", 999, level=2, area="LB11"), record("3", 999, level=2, area="LB11"),   # districts: ignored
        record("all", 2000, start="2024-04-01", kind="first projection"), record("3", 500, start="2024-04-01",
                                                                                  kind="first projection"),
    ]])])
    M.store(db, M.raw_pages(m, tmp_path))
    ans = M.national_phase3(db)
    assert ans["ipc_type"].tolist() == ["current", "first projection"]
    assert ans.loc[0, "phase3plus_pop"] == 300 and ans.loc[0, "pop_analysed"] == 1000
    assert ans.loc[0, "phase3plus_share"] == pytest.approx(0.3)
    assert ans.loc[1, "phase3plus_share"] == pytest.approx(0.25)


def test_latest_pull_wins_when_pulls_overlap(tmp_path, db):
    # the second pull revises the same analysis (the HAPI watermark re-reads it every run)
    m = write_pulls(tmp_path, [
        ("2026-11-22T12:30:21+00:00", [[record("all", 1000), record("3", 100)]]),
        ("2026-11-29T12:30:21+00:00", [[record("all", 1000), record("3", 150)]]),
    ])
    M.store(db, M.raw_pages(m, tmp_path))
    assert db[M.COLLECTION].count_documents({}) == 2                      # both raw pages kept
    ans = M.national_phase3(db)
    assert len(ans) == 1 and ans.loc[0, "phase3plus_share"] == pytest.approx(0.15)


def test_cross_check_against_the_warehouse(tmp_path):
    import duckdb
    path = tmp_path / "w.duckdb"
    con = duckdb.connect(str(path))
    con.execute("CREATE TABLE mart_ipc_share AS SELECT 'LBN' AS geo_key, DATE '2023-10-01' AS period_start, "
                "'current' AS ipc_type, 0.3 AS phase3plus_share")
    con.close()
    answer = pd.DataFrame({"period_start": [pd.Timestamp("2023-10-01").date()], "ipc_type": ["current"],
                           "phase3plus_share": [0.3]})
    check = M.cross_check(answer, path)
    assert check.loc[0, "diff"] == pytest.approx(0)
    assert M.cross_check(answer, tmp_path / "missing.duckdb") is None


def test_no_server_gives_a_clear_message():
    with pytest.raises(M.MongoUnavailable, match="docker run"):
        M.connect("mongodb://127.0.0.1:1", timeout_ms=200)
