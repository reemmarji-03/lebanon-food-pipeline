"""Alerts: after every run, decide what needs a person's attention, and tell them.

Rules (evaluate), from run_log, run_stage, data_test_result and fact_price:
  critical  the latest run failed: at which stage and why; which stop-severity tests failed
  warning   rows quarantined by a test grew since the previous comparable run
  warning   a warn-severity test fails more rows than in the previous comparable run (a new problem)
"Comparable" = the previous run of the same kind (full or incremental) that ran the tests: an incremental run
stages only the last few months, so its counts are not comparable with a full run's.
  warning   no successful run for more than STALE_RUN_DAYS days
  warning   the newest price in the warehouse is older than STALE_PRICE_MONTHS months
  info      quarantine and warnings that are unchanged since the previous run (known, documented issues:
            e.g. WFP's exchange-rate rows, T9 on 2024): shown, but they never raise an alarm
Alerting on *change* is deliberate: T9 and T10 fail on hundreds of real rows every run (docs/STATUS.md), and an
alarm that is always on is an alarm nobody reads.

Where alerts go (publish):
  - logs/alerts.json (current alerts + the run they belong to). The dashboard banner reads this file, because
    while a run is writing the warehouse no other process can open it.
  - the run's log: critical as ERROR, warning as WARNING, info as INFO.
  - optionally a chat webhook: set ALERT_WEBHOOK_URL in .env (a Slack or Discord incoming webhook) and every run
    with a critical or warning alert posts a short message. Unset = no network call. A failed post is only logged.
  - GitHub Actions (daily.yml): a failed scheduled run fails the job, and GitHub emails the repository owner.

Run:  python -m src.quality.alerts     print the current alerts for the warehouse (and rewrite logs/alerts.json)
"""

from __future__ import annotations

import json
import logging
import os
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

from src.extract import common

log = logging.getLogger(__name__)

STALE_RUN_DAYS = 8          # the scheduled run is weekly; more than a week without success is late
STALE_PRICE_MONTHS = 6      # WFP publishes monthly, a few months late; six months means it stopped
LEVELS = ("critical", "warning", "info")


@dataclass
class Alert:
    level: str              # critical | warning | info
    code: str               # stable id, e.g. run_failed, quarantine_grew:T4
    title: str
    detail: str = ""
    run_id: str | None = None


def alerts_path() -> Path:
    return Path(common.LOGS) / "alerts.json"


def _df(con, sql: str, params: list | None = None) -> pd.DataFrame:
    try:
        return con.execute(sql, params or []).df()
    except Exception:  # noqa: BLE001 - a table missing in an old or half-built warehouse: no alert from it
        return pd.DataFrame()


def evaluate(con, now: datetime | None = None) -> list[Alert]:
    """The current alerts for this warehouse, most severe first."""
    now = (now or datetime.now(timezone.utc)).astimezone(timezone.utc).replace(tzinfo=None)
    alerts: list[Alert] = []
    runs = _df(con, "SELECT run_id, status, full_run, started_at, ended_at, error FROM run_log "
                    "ORDER BY started_at DESC")
    if runs.empty:
        return [Alert("info", "no_runs", "No pipeline run logged yet", "Run `python run_pipeline.py --full`.")]
    last = runs.iloc[0]
    run_id = last["run_id"]

    if last["status"] == "failed":
        stage = _df(con, "SELECT stage, detail FROM run_stage WHERE run_id = ? AND status = 'failed'", [run_id])
        where = f" at {stage['stage'].iloc[0]}" if len(stage) else ""
        alerts.append(Alert("critical", "run_failed", f"Last run failed{where}", str(last["error"] or ""), run_id))

    results = _df(con, "SELECT run_id, test_id, severity, failed, detail FROM data_test_result")
    tested = runs[runs["run_id"].isin(set(results["run_id"]))] if len(results) else runs.iloc[0:0]
    if len(tested):
        cur_id = tested["run_id"].iloc[0]
        same_kind = tested[tested["full_run"] == tested["full_run"].iloc[0]]
        prev_id = same_kind["run_id"].iloc[1] if len(same_kind) > 1 else None
        cur = results[results["run_id"] == cur_id].set_index(["test_id", "severity"])
        prev = results[results["run_id"] == prev_id].set_index(["test_id", "severity"]) if prev_id else None
        for (test_id, severity), r in cur.sort_index().iterrows():
            failed = int(r["failed"])
            if failed == 0:
                continue
            before = int(prev.loc[(test_id, severity), "failed"]) if prev is not None and (test_id, severity) in prev.index else None
            change = "" if before is None else f" (previous {'full' if tested['full_run'].iloc[0] else 'incremental'} run: {before})"
            if severity == "stop":
                alerts.append(Alert("critical", f"stop_test:{test_id}", f"Stop test {test_id} failed: nothing loaded",
                                    f"{failed} failing: {r['detail'] or ''}", cur_id))
            elif before is not None and failed > before:
                what = "rows quarantined" if severity == "quarantine" else "rows flagged"
                alerts.append(Alert("warning", f"{severity}_grew:{test_id}",
                                    f"{test_id}: {failed} {what}, up from {before}", r["detail"] or "", cur_id))
            else:
                what = "rows in quarantine" if severity == "quarantine" else "rows flagged (warn only)"
                alerts.append(Alert("info", f"{severity}_known:{test_id}", f"{test_id}: {failed} {what}{change}",
                                    r["detail"] or "", cur_id))

    ok = runs[runs["status"] == "success"]
    if ok.empty:
        alerts.append(Alert("warning", "never_succeeded", "No successful run yet", "The dashboard has no data."))
    else:
        age = (now - pd.Timestamp(ok["ended_at"].iloc[0]).to_pydatetime()).total_seconds() / 86400
        if age > STALE_RUN_DAYS:
            alerts.append(Alert("warning", "stale_run", f"Last successful run was {age:.0f} days ago",
                                f"The scheduled run is weekly: check the Actions tab ({STALE_RUN_DAYS}-day limit)."))
    newest = _df(con, "SELECT max(date_key) AS d FROM fact_price")
    if len(newest) and pd.notna(newest["d"].iloc[0]):
        d = int(newest["d"].iloc[0])
        months = (now.year - d // 100) * 12 + now.month - d % 100
        if months > STALE_PRICE_MONTHS:
            alerts.append(Alert("warning", "stale_prices", f"Newest food price is {months} months old",
                                f"{d // 100}-{d % 100:02d}: WFP may have stopped publishing for Lebanon "
                                f"({STALE_PRICE_MONTHS}-month limit)."))
    return sorted(alerts, key=lambda a: LEVELS.index(a.level))


def worst(alerts: list[Alert]) -> str:
    """'critical', 'warning', 'info' or 'ok' (no alerts at all)."""
    for level in LEVELS:
        if any(a.level == level for a in alerts):
            return level
    return "ok"


def read() -> dict:
    """logs/alerts.json as written by publish, or {} if there is none."""
    try:
        return json.loads(alerts_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def message(alerts: list[Alert], run_id: str | None) -> str:
    loud = [a for a in alerts if a.level != "info"]
    lines = [f"Lebanon food pipeline, run {run_id}: {worst(alerts).upper()}"]
    lines += [f"- [{a.level}] {a.title}" + (f": {a.detail[:200]}" if a.detail else "") for a in loud]
    return "\n".join(lines)


def notify(alerts: list[Alert], run_id: str | None, url: str | None = None, post=None) -> bool:
    """POST critical/warning alerts to ALERT_WEBHOOK_URL (Slack: 'text', Discord: 'content'). Returns sent."""
    url = url if url is not None else os.getenv("ALERT_WEBHOOK_URL", "")
    if not url or not any(a.level in ("critical", "warning") for a in alerts):
        return False
    text = message(alerts, run_id)
    try:
        if post is None:
            import requests
            post = requests.post
        response = post(url, json={"text": text, "content": text[:1900]}, timeout=5)
        response.raise_for_status()
        return True
    except Exception as exc:  # noqa: BLE001 - an unreachable chat must never fail the run
        log.warning("alert webhook not sent (%s: %s)", type(exc).__name__, exc)
        return False


def publish(alerts: list[Alert], run_id: str | None, now: datetime | None = None) -> Path:
    """Write logs/alerts.json, log every alert, and notify the webhook if one is set."""
    now = now or datetime.now(timezone.utc)
    path = alerts_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps({"generated_at": now.isoformat(timespec="seconds"), "run_id": run_id,
                               "level": worst(alerts), "alerts": [asdict(a) for a in alerts]}, indent=1),
                   encoding="utf-8")
    os.replace(tmp, path)
    for a in alerts:
        {"critical": log.error, "warning": log.warning}.get(a.level, log.info)(
            "ALERT %s %s%s", a.level.upper(), a.title, f": {a.detail}" if a.detail else "")
    notify(alerts, run_id)
    return path


def after_run(run_id: str | None = None) -> list[Alert]:
    """Called at the end of run_pipeline.main (success or failure). Never raises."""
    try:
        from src.load import load
        if not Path(common.WAREHOUSE).exists():
            alerts = [Alert("critical", "run_failed", "Last run failed before the warehouse existed",
                            "See the log.", run_id)]
        else:
            con = load.open_db(common.WAREHOUSE, read_only=True)
            try:
                alerts = evaluate(con)
            finally:
                con.close()
        publish(alerts, run_id)
        return alerts
    except Exception as exc:  # noqa: BLE001 - alerting must not change the run's result
        log.warning("alerts not evaluated (%s: %s)", type(exc).__name__, exc)
        return []


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    alerts = after_run(read().get("run_id"))
    print(f"{worst(alerts).upper()}: {len(alerts)} alert(s), written to {alerts_path()}")
    for a in alerts:
        print(f"  [{a.level:<8}] {a.title}" + (f"\n             {a.detail}" if a.detail else ""))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
