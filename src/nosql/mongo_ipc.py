"""Bonus extension (NoSQL): the raw HAPI IPC pages in MongoDB, and one question answered with an
aggregation pipeline.

Store.  Every raw HAPI page listed in data/raw/manifest.csv goes into the collection `hapi_ipc_pages` exactly as
        the API returned it ({"data": [...]}, a semi-structured JSON document with a list of records), plus a
        `_meta` block from the manifest (file, page, url, retrieved_at, records, sha256). `_id` = the raw file path,
        so loading twice replaces each page with itself and never duplicates it (idempotent, like the warehouse).
        Pages from every pull are kept, as in the raw layer.

Answer. "What share of Lebanon's analysed population is in IPC Phase 3+ (crisis or worse) in each analysis?"
        One aggregation pipeline (NATIONAL_PHASE3_PIPELINE) on the raw pages:
          $unwind the records of each page
          -> keep national records (admin_level 0)
          -> $sort newest pull first, $group by the record's key, $first: the latest version of each record
             (later pulls overlap earlier ones: the HAPI watermark re-reads the latest analysis every run)
          -> $group by analysis (period start + type): phases 3 + 4 + 5 summed, population analysed from 'all'
          -> share = phase 3+ / analysed, sorted by period.
        The same definition as BR5 in the warehouse, computed independently from the raw documents, so the
        result is cross-checked against mart_ipc_share (national rows) when the warehouse exists.

Run:   python -m src.nosql.mongo_ipc                 load the pages, print the answer and the cross-check
       python -m src.nosql.mongo_ipc --uri mongodb://localhost:27017 --db lebanon_food
MONGO_URI in .env overrides the default URI. Needs a MongoDB server (Community Server, or
`docker run -d -p 27017:27017 mongo:7`). Not part of run_pipeline.py: the pipeline never depends on MongoDB.
Tests (tests/test_mongo_ipc.py) use mongomock, so they run without a server, also in CI.
"""

from __future__ import annotations

import argparse
import json
import logging
import os
from pathlib import Path

import pandas as pd

from src.extract import common
from src.transform import raw

log = logging.getLogger(__name__)

SOURCE = "hapi_ipc"
DEFAULT_URI = "mongodb://localhost:27017"
DEFAULT_DB = "lebanon_food"
COLLECTION = "hapi_ipc_pages"

# fields that identify one IPC record (an area, an analysis, a phase): the latest pull wins for each
RECORD_KEY = ["location_code", "admin_level", "admin2_code", "admin2_name", "reference_period_start", "ipc_type",
              "ipc_phase"]

NATIONAL_PHASE3_PIPELINE: list[dict] = [
    {"$unwind": "$data"},
    {"$match": {"data.admin_level": 0}},
    {"$sort": {"_meta.retrieved_at": -1}},
    {"$group": {"_id": {k: f"$data.{k}" for k in RECORD_KEY},
                "record": {"$first": "$data"}}},
    {"$group": {
        "_id": {"start": "$record.reference_period_start", "type": "$record.ipc_type"},
        "period_end": {"$max": "$record.reference_period_end"},
        "phase3plus_pop": {"$sum": {"$cond": [{"$in": ["$record.ipc_phase", ["3", "4", "5"]]},
                                              "$record.population_in_phase", 0]}},
        "pop_analysed": {"$max": {"$cond": [{"$eq": ["$record.ipc_phase", "all"]},
                                            "$record.population_in_phase", 0]}},
        "n_records": {"$sum": 1}}},
    {"$match": {"pop_analysed": {"$gt": 0}}},
    {"$project": {"_id": 0, "period_start": "$_id.start", "ipc_type": "$_id.type", "period_end": 1,
                  "phase3plus_pop": 1, "pop_analysed": 1, "n_records": 1,
                  "phase3plus_share": {"$divide": ["$phase3plus_pop", "$pop_analysed"]}}},
    {"$sort": {"period_start": 1, "ipc_type": 1}},
]


class MongoUnavailable(RuntimeError):
    """No MongoDB server answered at the given URI."""


def connect(uri: str | None = None, timeout_ms: int = 3000):
    """A pymongo client that has answered a ping, or MongoUnavailable with what to do."""
    from pymongo import MongoClient
    from pymongo.errors import PyMongoError

    uri = uri or os.getenv("MONGO_URI") or DEFAULT_URI
    client = MongoClient(uri, serverSelectionTimeoutMS=timeout_ms)
    try:
        client.admin.command("ping")
    except PyMongoError as exc:
        raise MongoUnavailable(
            f"No MongoDB server at {uri} ({type(exc).__name__}). Start one (MongoDB Community Server, or "
            "`docker run -d -p 27017:27017 mongo:7`) or set MONGO_URI in .env.") from exc
    return client


def raw_pages(manifest: Path | None = None, root: Path | None = None) -> list[dict]:
    """Every HAPI page in the manifest, as {"_id", "data", "_meta"} documents (all pulls, oldest first)."""
    df = raw.read_manifest(manifest)
    df = df[df["source"] == SOURCE].sort_values("retrieved")
    base = root or common.ROOT
    pages = []
    for row in df.itertuples():
        path = base / row.file
        if not path.exists():
            log.warning("manifest lists %s but the file is missing: skipped", row.file)
            continue
        body = json.loads(path.read_text(encoding="utf-8"))
        pages.append({
            "_id": row.file,
            "data": body.get("data", []),
            "_meta": {"file": row.file, "page": int(row.page), "url": row.url,
                      "retrieved_at": row.retrieved_at_utc, "records": int(row.records), "sha256": row.sha256},
        })
    return pages


def store(db, pages: list[dict]) -> dict[str, int]:
    """Upsert each page by its _id. Returns {"inserted", "replaced", "pages_in_collection"}."""
    from pymongo import ReplaceOne

    if not pages:
        return {"inserted": 0, "replaced": 0, "pages_in_collection": db[COLLECTION].count_documents({})}
    result = db[COLLECTION].bulk_write([ReplaceOne({"_id": p["_id"]}, p, upsert=True) for p in pages])
    return {"inserted": result.upserted_count, "replaced": result.matched_count,
            "pages_in_collection": db[COLLECTION].count_documents({})}


def national_phase3(db) -> pd.DataFrame:
    """The answer: one row per IPC analysis, from the aggregation pipeline."""
    rows = list(db[COLLECTION].aggregate(NATIONAL_PHASE3_PIPELINE))
    cols = ["period_start", "period_end", "ipc_type", "phase3plus_pop", "pop_analysed", "phase3plus_share", "n_records"]
    df = pd.DataFrame(rows, columns=cols)
    for c in ["period_start", "period_end"]:
        df[c] = pd.to_datetime(df[c]).dt.date
    return df


def cross_check(answer: pd.DataFrame, warehouse: Path | None = None) -> pd.DataFrame | None:
    """Compare with the warehouse's national rows (mart_ipc_share). None when there is no warehouse.
    Adds warehouse_share and diff columns."""
    path = Path(warehouse or common.WAREHOUSE)
    if not path.exists():
        return None
    import duckdb
    con = duckdb.connect(str(path), read_only=True)
    try:
        mart = con.execute("""SELECT period_start, ipc_type, phase3plus_share AS warehouse_share
                              FROM mart_ipc_share WHERE geo_key = 'LBN'""").df()
    finally:
        con.close()
    mart["period_start"] = pd.to_datetime(mart["period_start"]).dt.date
    out = answer.merge(mart, on=["period_start", "ipc_type"], how="left")
    return out.assign(diff=(out["phase3plus_share"] - out["warehouse_share"]).abs())


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Load raw HAPI pages into MongoDB and answer with an aggregation.")
    parser.add_argument("--uri", help=f"MongoDB URI (default: MONGO_URI from .env, else {DEFAULT_URI})")
    parser.add_argument("--db", default=DEFAULT_DB)
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    try:
        client = connect(args.uri)
    except MongoUnavailable as exc:
        print(exc)
        return 1
    db = client[args.db]
    pages = raw_pages()
    counts = store(db, pages)
    print(f"{COLLECTION}: {len(pages)} raw pages from the manifest -> {counts['inserted']} inserted, "
          f"{counts['replaced']} replaced (already there); {counts['pages_in_collection']} pages in MongoDB")
    answer = national_phase3(db)
    print("\nShare of Lebanon's analysed population in IPC Phase 3+ (aggregation pipeline on the raw pages):\n")
    print(answer.assign(phase3plus_share=answer["phase3plus_share"].map("{:.1%}".format)).to_string(index=False))
    check = cross_check(answer)
    if check is None:
        print("\nNo warehouse yet: run `python run_pipeline.py` to cross-check with mart_ipc_share.")
    else:
        bad = check[check["diff"].isna() | (check["diff"] > 1e-6)]
        print(f"\nCross-check with the warehouse (mart_ipc_share, national): {len(check) - len(bad)} of {len(check)} "
              "analyses identical" + ("" if bad.empty else f"; different or missing: {bad['period_start'].tolist()}"))
    client.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
