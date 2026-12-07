"""Failure drills: break the pipeline on purpose, in a sandbox, and check that every safeguard did its job.

Each drill runs the REAL pipeline (`python run_pipeline.py`, separate processes) on a sandbox copy of the data:

    data/drills/<drill>/data/   raw files, state and warehouse of the drill (PIPELINE_DATA_DIR)
    data/drills/<drill>/logs/   the drill's pipeline logs, run_status.json and alerts.json (PIPELINE_LOGS_DIR)
    data/drills/<drill>/drill.json   progress and result, read by the dashboard's "Failure drills" tab

data/ and logs/ of the real project are never touched (data/ is in .gitignore, so drills never reach git).

Steps of every drill
  1. prepare    copy the newest raw file of every source from data/raw (or, with no real raw data yet, write
                the small CI data set, scripts/ci_fixture_data.py) into the sandbox
  2. baseline   a full run, then an incremental run: a healthy warehouse, and a run to compare against
  3. fault      plant one fault (a new raw file, or a broken source address) and run the pipeline again
  4. verify     check what happened against what must happen, item by item

Drills
  source_down    The World Bank API stops answering (its address points at a closed port). Must: retry with
                 backoff, then fail the extract stage, mark the run failed, raise a critical alert, and leave the
                 warehouse and the watermarks exactly as they were.
  bad_rows       A new WFP file arrives with five broken rows (missing price, negative price, a price 1,000x too
                 high, an unknown unit, an unknown market). Must: quarantine each with the right test and a reason,
                 keep the row accounting exact, load nothing broken, finish the run, raise a warning.
  volume_drop    A new WFP file arrives with half the rows missing. Must: stop at the tests stage (T7, severity
                 stop), load nothing, raise a critical alert, leave the warehouse and watermarks untouched.
  schema_change  A new WFP file arrives with the `price` column renamed. Must: stop at staging with a clear
                 "source changed its format" message (SchemaDrift), load nothing, leave the warehouse untouched.

Run:  python -m src.quality.drills --list
      python -m src.quality.drills bad_rows            one drill (exit 1 if a check fails)
      python -m src.quality.drills --all               every drill (CI runs this)
"""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import os
import shutil
import subprocess
import sys
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

from src.extract import common
from src.transform import raw

PHASES = ["prepare", "baseline", "fault", "verify"]
CLOSED_PORT_URL = "http://127.0.0.1:9/v2/country/LBN/indicator"     # port 9 (discard): nothing listens
RUN_TIMEOUT = 900


@dataclass(frozen=True)
class Drill:
    id: str
    title: str
    story: str                 # what goes wrong, in one sentence
    expect: tuple[str, ...]    # what the pipeline must do (shown before the run; checked after it)


DRILLS = {d.id: d for d in [
    Drill("source_down", "A source stops answering",
          "The World Bank API cannot be reached (its address points at a closed port).",
          ("retry with backoff, then fail the extract stage", "mark the run failed and raise a critical alert",
           "leave the warehouse and the watermarks exactly as they were")),
    Drill("bad_rows", "Bad rows arrive",
          "A new WFP file has five broken rows: missing price, negative price, a price 1,000x too high, an "
          "unknown unit and an unknown market.",
          ("quarantine each broken row with the right test and a reason", "keep rows in = passed + quarantined",
           "load none of them, finish the run and raise a warning")),
    Drill("volume_drop", "Half the data disappears",
          "A new WFP file arrives with half of its rows missing.",
          ("stop at the tests stage (T7, severity stop)", "load nothing and raise a critical alert",
           "leave the warehouse and the watermarks exactly as they were")),
    Drill("schema_change", "A source changes its format",
          "A new WFP file arrives with the `price` column renamed to `value`.",
          ("stop at staging with a clear 'source changed its format' message", "load nothing",
           "leave the warehouse and the watermarks exactly as they were")),
]}


def drills_root() -> Path:
    return Path(common.ROOT) / "data" / "drills"


def sandbox(drill_id: str) -> Path:
    return drills_root() / drill_id


def progress_path(drill_id: str) -> Path:
    return sandbox(drill_id) / "drill.json"


def read_progress(drill_id: str) -> dict:
    try:
        return json.loads(progress_path(drill_id).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


@dataclass
class Run:
    """One drill in progress: its paths, and the progress file the dashboard reads."""
    drill: Drill
    base: Path = field(init=False)

    def __post_init__(self):
        self.base = sandbox(self.drill.id)
        self.state = {"drill": self.drill.id, "title": self.drill.title, "pid": os.getpid(),
                      "status": "running", "started_at": _now(), "ended_at": None,
                      "phases": {p: "pending" for p in PHASES}, "phase": None, "checks": [], "error": None}

    @property
    def data(self) -> Path:
        return self.base / "data"

    @property
    def logs(self) -> Path:
        return self.base / "logs"

    def env(self, **extra) -> dict:
        return {**os.environ, "PIPELINE_DATA_DIR": str(self.data), "PIPELINE_LOGS_DIR": str(self.logs),
                "ALERT_WEBHOOK_URL": "", **extra}

    def save(self, **changes) -> None:
        self.state.update(changes)
        path = progress_path(self.drill.id)
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.state, indent=1, default=str), encoding="utf-8")
        os.replace(tmp, path)

    def phase(self, name: str, status: str = "running") -> None:
        self.state["phases"][name] = status
        self.save(phase=name)

    def pipeline(self, *args: str, **env) -> int:
        """`python run_pipeline.py <args>` on the sandbox. Returns the exit code."""
        cmd = [sys.executable, str(Path(common.ROOT) / "run_pipeline.py"), *args]
        return subprocess.run(cmd, cwd=common.ROOT, env=self.env(**env), stdin=subprocess.DEVNULL,
                              stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=RUN_TIMEOUT,
                              check=False).returncode


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


# ----------------------------------------------------------------------------------------- prepare

def prepare(run: Run) -> None:
    """A clean sandbox with the newest raw file of every source (or the CI data set if there is no real data)."""
    if run.base.exists():
        shutil.rmtree(run.base)
    raw_dir = run.data / "raw"
    raw_dir.mkdir(parents=True)
    real = raw.read_manifest(common.MANIFEST) if Path(common.MANIFEST).exists() else pd.DataFrame()
    if real.empty:
        subprocess.run([sys.executable, str(Path(common.ROOT) / "scripts" / "ci_fixture_data.py")],
                       cwd=common.ROOT, env=run.env(), check=True, stdout=subprocess.DEVNULL)
        return
    rows = []
    for (source, stem), _g in real.groupby(["source", "stem"]):
        for src in raw.latest_batch(source, stem, common.MANIFEST, common.ROOT):
            rel_in_raw = src.relative_to(Path(common.RAW))
            dst = raw_dir / rel_in_raw
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dst)
            row = real[real["file"] == src.relative_to(common.ROOT).as_posix()].iloc[0]
            rows.append({**{c: row[c] for c in common.MANIFEST_COLUMNS},
                         "file": dst.relative_to(common.ROOT).as_posix()})
    pd.DataFrame(rows, columns=common.MANIFEST_COLUMNS).to_csv(raw_dir / "manifest.csv", index=False)


def add_raw_file(run: Run, source: str, name: str, content: str, url: str, records: int) -> Path:
    """Add a new raw file to the sandbox exactly as an extractor would: a new file + a manifest row,
    retrieved now (so it is the newest and staging reads it)."""
    now = datetime.now(timezone.utc)
    stem, suffix = name.rsplit(".", 1)
    path = run.data / "raw" / source / now.strftime("%Y-%m-%d") / f"{stem}_{now:%H%M%S}Z.{suffix}"
    path.parent.mkdir(parents=True, exist_ok=True)
    data = content.encode("utf-8")
    path.write_bytes(data)
    manifest = run.data / "raw" / "manifest.csv"
    row = pd.DataFrame([{"source": source, "url": url, "retrieved_at_utc": now.isoformat(timespec="seconds"),
                         "records": records, "bytes": len(data), "sha256": hashlib.sha256(data).hexdigest(),
                         "file": path.relative_to(common.ROOT).as_posix()}])
    row.to_csv(manifest, mode="a", header=False, index=False)
    return path


def latest_wfp_prices(run: Run) -> tuple[pd.DataFrame, str]:
    m = raw.read_manifest(run.data / "raw" / "manifest.csv")
    path = raw.latest_file("wfp", "prices", run.data / "raw" / "manifest.csv", common.ROOT)
    url = m.loc[m["file"] == path.relative_to(common.ROOT).as_posix(), "url"].iloc[0]
    return pd.read_csv(path, dtype=str, keep_default_na=False), url


def to_csv(df: pd.DataFrame) -> str:
    buf = io.StringIO()
    df.to_csv(buf, index=False)
    return buf.getvalue()


# ----------------------------------------------------------------------------------------- faults

BAD_ROWS = [  # (what is broken, column -> value, test that must catch it); the first uses a newest-month row
    ("price 1,000x too high", {"price": "x1000"}, "T4"),  # T4 compares with the month's median: needs real prices
    ("missing price", {"price": ""}, "T2"),
    ("negative price", {"price": "-5000"}, "T4"),
    ("unknown unit", {"unit": "3 KG"}, "T6"),
    ("unknown market", {"market_id": "99999"}, "T6"),
]


def plant_bad_rows(run: Run) -> list[dict]:
    """The newest WFP file + five broken copies of real rows, each from a different item and market (so no two
    share a key: staging would keep only the last copy of a repeated key) and all dated the 28th of the newest
    month (so none replaces the real row of its month). Returns what was planted."""
    df, url = latest_wfp_prices(run)
    hxl, rows = df.iloc[:1], df.iloc[1:]
    month = rows["date"].max()[:7]
    ok = rows[(rows["pricetype"] == "Retail") & (rows["priceflag"] == "actual") & (rows["currency"] == "LBP")]
    key = ["commodity", "market_id"]
    newest = ok[ok["date"].str.startswith(month)].drop_duplicates(key)
    older = ok.sort_values("date", ascending=False).drop_duplicates(key)
    older = older[~older.set_index(key).index.isin(newest.set_index(key).index)]
    pool = pd.concat([newest, older]).head(len(BAD_ROWS))
    if len(pool) < len(BAD_ROWS):
        raise RuntimeError(f"the WFP file has only {len(pool)} distinct item/market pairs; need {len(BAD_ROWS)}")
    planted, extra = [], []
    for (what, changes, test), (_, sample) in zip(BAD_ROWS, pool.iterrows()):
        r = sample.copy()
        r["date"] = f"{month}-28"
        for col, value in changes.items():
            r[col] = str(float(sample["price"]) * 1000) if value == "x1000" else value
        extra.append(r)
        planted.append({"what": what, "test": test, "market_id": r["market_id"], "commodity": r["commodity"],
                        "unit": r["unit"], "price": r["price"]})
    new = pd.concat([hxl, rows, pd.DataFrame(extra)], ignore_index=True)
    add_raw_file(run, "wfp", "prices.csv", to_csv(new), url, len(new) - 1)
    return planted


def plant_volume_drop(run: Run) -> int:
    df, url = latest_wfp_prices(run)
    hxl, rows = df.iloc[:1], df.iloc[1:]
    half = rows.iloc[: len(rows) // 2]
    add_raw_file(run, "wfp", "prices.csv", to_csv(pd.concat([hxl, half])), url, len(half))
    return len(rows) - len(half)


def plant_schema_change(run: Run) -> None:
    df, url = latest_wfp_prices(run)
    add_raw_file(run, "wfp", "prices.csv", to_csv(df.rename(columns={"price": "value"})), url, len(df) - 1)


# ----------------------------------------------------------------------------------------- verify

def snapshot(run: Run) -> dict:
    """What must not change when a run fails: fact row counts and checksums, and the watermarks."""
    from src.load import load
    from src.quality import idempotency
    con = load.open_db(run.data / "warehouse.duckdb", read_only=True)
    try:
        prints = idempotency.fingerprint(con, ["fact_price", "fact_food_insecurity", "dim_ipc_analysis"])
    finally:
        con.close()
    marks = run.data / "state" / "watermarks.json"
    return {"facts": {t: list(v) for t, v in prints.items()},
            "watermarks": marks.read_text(encoding="utf-8") if marks.exists() else ""}


def warehouse_rows(run: Run, sql: str, params: list | None = None) -> list[tuple]:
    from src.load import load
    con = load.open_db(run.data / "warehouse.duckdb", read_only=True)
    try:
        return con.execute(sql, params or []).fetchall()
    finally:
        con.close()


def last_run(run: Run) -> dict:
    rows = warehouse_rows(run, "SELECT run_id, status, error FROM run_log ORDER BY started_at DESC LIMIT 1")
    stages = warehouse_rows(run, "SELECT stage, status, detail FROM run_stage WHERE run_id = ?", [rows[0][0]]) \
        if rows else []
    return {"run_id": rows[0][0] if rows else None, "status": rows[0][1] if rows else None,
            "error": rows[0][2] if rows else None, "stages": {s: (st, d) for s, st, d in stages}}


def alert_level(run: Run) -> tuple[str, list[str]]:
    try:
        doc = json.loads((run.logs / "alerts.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return "none", []
    return doc.get("level", "none"), [a["code"] for a in doc.get("alerts", [])]


def check(label: str, ok: bool, observed: str) -> dict:
    return {"check": label, "ok": bool(ok), "observed": observed}


def verify_failed_run(run: Run, before: dict, stage: str, must_say: str) -> list[dict]:
    """Checks shared by the drills that must stop: failed at `stage`, nothing changed, critical alert."""
    after = snapshot(run)
    lr = last_run(run)
    st = lr["stages"].get(stage, (None, ""))
    level, _codes = alert_level(run)
    return [
        check(f"run marked failed at the {stage} stage", lr["status"] == "failed" and st[0] == "failed",
              f"run {lr['status']}, {stage} {st[0]}"),
        check(f"error says {must_say!r}", must_say.lower() in f"{lr['error']} {st[1]}".lower(),
              str(lr["error"])[:220]),
        check("warehouse facts unchanged (still the last good data)", after["facts"] == before["facts"],
              "identical fingerprints" if after["facts"] == before["facts"] else f"{before['facts']} -> {after['facts']}"),
        check("watermarks unchanged", after["watermarks"] == before["watermarks"],
              "identical" if after["watermarks"] == before["watermarks"] else "changed"),
        check("critical alert raised", level == "critical", f"alert level {level}"),
    ]


def run_drill(drill_id: str) -> dict:
    """Run one drill end to end. Returns the final progress document (also written to drill.json)."""
    run = Run(DRILLS[drill_id])
    run.save()
    try:
        run.phase("prepare")
        prepare(run)
        run.phase("prepare", "success")

        run.phase("baseline")
        codes = [run.pipeline("--full", "--skip-extract"), run.pipeline("--skip-extract")]
        if codes != [0, 0]:
            raise RuntimeError(f"the baseline runs failed (exit codes {codes}): see {run.logs}")
        before = snapshot(run)
        run.phase("baseline", "success")

        run.phase("fault")
        started = time.monotonic()
        if drill_id == "source_down":
            code = run.pipeline("--sources", "worldbank", WORLDBANK_API_URL=CLOSED_PORT_URL)
        elif drill_id == "bad_rows":
            planted = plant_bad_rows(run)
            code = run.pipeline("--skip-extract")
        elif drill_id == "volume_drop":
            dropped = plant_volume_drop(run)
            code = run.pipeline("--skip-extract")
        else:
            plant_schema_change(run)
            code = run.pipeline("--skip-extract")
        seconds = time.monotonic() - started
        run.phase("fault", "success")

        run.phase("verify")
        if drill_id == "source_down":
            log_file = max(run.logs.glob("pipeline_*.log"))
            retries = log_file.read_text(encoding="utf-8", errors="replace").count("failed (ConnectionError), attempt")
            checks = [check("exit code 1", code == 1, f"exit {code}"),
                      check("retried with backoff before giving up", retries >= 4 and seconds >= 14,
                            f"{retries} failed attempts logged over {seconds:.0f} s (waits 1, 2, 4, 8 s)")]
            checks += verify_failed_run(run, before, "extract", "worldbank")
        elif drill_id == "bad_rows":
            lr = last_run(run)
            quarantined = warehouse_rows(run, "SELECT test_id, reason, raw_values FROM quarantine WHERE run_id = ?",
                                         [lr["run_id"]])
            checks = [check("exit code 0: the run carried on", code == 0, f"exit {code}"),
                      check("run succeeded", lr["status"] == "success", f"run {lr['status']}")]
            for p in planted:
                hits = []
                for test_id, reason, values in quarantined:
                    v = json.loads(values) if isinstance(values, str) else values
                    if (test_id == p["test"] and str(v.get("date", ""))[:10].endswith("-28")
                            and v.get("commodity_wfp") == p["commodity"] and str(v.get("market_id")) == p["market_id"]):
                        hits.append(reason)
                checks.append(check(f"{p['what']} quarantined by {p['test']}", bool(hits),
                                    hits[0][:160] if hits else "not found in quarantine"))
            detail = lr["stages"].get("tests", (None, ""))[1] or ""
            checks.append(check("rows in = passed + quarantined (tests stage)", lr["stages"].get("tests", ("",))[0] == "success",
                                detail))
            bad_prices = warehouse_rows(run, "SELECT count(*) FROM fact_price WHERE price_lbp_std <= 0")[0][0]
            checks.append(check("no broken price reached the warehouse", bad_prices == 0,
                                f"{bad_prices} non-positive prices in fact_price"))
            level, codes_ = alert_level(run)
            checks.append(check("warning alert: quarantine grew", level in ("warning", "critical") and
                                any(c.startswith("quarantine_grew") for c in codes_), f"alert level {level}: "
                                + ", ".join(c for c in codes_ if c.startswith("quarantine_grew"))))
        elif drill_id == "volume_drop":
            checks = [check("exit code 1", code == 1, f"exit {code} ({dropped:,} rows removed from the file)")]
            checks += verify_failed_run(run, before, "tests", "T7")
        else:
            checks = [check("exit code 1", code == 1, f"exit {code}")]
            checks += verify_failed_run(run, before, "staging", "changed its format")
        run.phase("verify", "success")
        passed = all(c["ok"] for c in checks)
        run.save(status="passed" if passed else "failed", checks=checks, ended_at=_now())
    except Exception as exc:  # noqa: BLE001 - recorded for the dashboard, re-raised by the CLI exit code
        if run.state.get("phase"):
            run.state["phases"][run.state["phase"]] = "failed"
        run.save(status="error", error=f"{type(exc).__name__}: {exc}", ended_at=_now())
    return run.state


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Failure drills: break the pipeline on purpose in a sandbox.")
    parser.add_argument("drills", nargs="*", metavar="DRILL", help=f"one or more of: {', '.join(DRILLS)}")
    parser.add_argument("--all", action="store_true", help="run every drill")
    parser.add_argument("--list", action="store_true", help="describe the drills")
    args = parser.parse_args(argv)
    unknown = [d for d in args.drills if d not in DRILLS]
    if unknown:
        parser.error(f"unknown drill(s) {unknown}; choose from {list(DRILLS)}")
    if args.list or not (args.drills or args.all):
        for d in DRILLS.values():
            print(f"{d.id:<14} {d.title}: {d.story}\n{'':<15}must: " + "; ".join(d.expect))
        return 0
    failed = 0
    for drill_id in (list(DRILLS) if args.all else args.drills):
        print(f"\n== {drill_id}: {DRILLS[drill_id].title}")
        result = run_drill(drill_id)
        for c in result["checks"]:
            print(f"  {'PASS' if c['ok'] else 'FAIL'}  {c['check']}  ({c['observed']})")
        if result["status"] == "error":
            print(f"  ERROR {result['error']}")
        print(f"  -> {result['status'].upper()}")
        failed += result["status"] != "passed"
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
