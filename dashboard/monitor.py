"""Pipeline monitor: the "Pipeline" tab of the dashboard's Data engineering page (/engineering).

What it shows
  Banner       idle / running (which stage, for how long) / succeeded / failed (where, why) / interrupted
  Run buttons  start `python run_pipeline.py` (incremental or --full) in the background, one run at a time
  Flow         the six stages as boxes coloured by status, with rows, seconds and the one-line detail or error;
               the current run updates live, any earlier run can be picked from the list
  Log          the last lines of the run's log file, updating live
  State        watermarks, latest raw file per source (manifest), next scheduled GitHub Actions run
  History      every logged run: when it ran, how long it took, success or failure

Where the data comes from, and why
  While a run is going, DuckDB lets no other process open the warehouse, not even read-only. So the live parts
  (banner, flow of the current run, log) read two plain files the pipeline writes: logs/run_status.json
  (src/load/run_log.py, replaced atomically on every stage change) and the run's log file. The history and
  earlier runs come from run_log / run_stage in the warehouse, read only when no run is going.

The run button only exists for the local dashboard (http://127.0.0.1:8050); it starts the same command a person
would type, from the project folder, and the run records itself like any other.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import dash
import pandas as pd
import plotly.graph_objects as go
from dash import Input, Output, ctx, dcc, html

from dashboard import data
from src.extract import common
from src.load.run_log import status_path

STAGES = ["extract", "staging", "tests", "load", "mart", "watermark"]
STAGE_HELP = {
    "extract": "download new data to data/raw/",
    "staging": "clean each source into stg_* tables",
    "tests": "data tests T1-T15, quarantine",
    "load": "upsert facts, rebuild dimensions",
    "mart": "rules BR4-BR8, dashboard tables",
    "watermark": "remember what was loaded",
}
STATUS_COLOR = {"success": "#2f9e66", "failed": "#c62828", "running": "#c98a12", "interrupted": "#c62828",
                "pending": "#9ca3af"}
SCHEDULE_UTC = (0, 4, 17)          # .github/workflows/daily.yml: cron "17 4 * * 1" = Mondays 04:17 UTC
TICK_MS = 1500
LOG_LINES = 30

_launched: subprocess.Popen | None = None     # the run started from this dashboard, if any

CSS = """
.mon-banner { display:flex; align-items:center; gap:16px; flex-wrap:wrap; background:#fff; border:1px solid #e7e7e7;
              border-radius:10px; padding:12px 16px; margin-bottom:16px; }
.mon-state { font-size:15px; font-weight:600; } .mon-sub { font-size:12px; color:#5f6368; }
.mon-dot { display:inline-block; width:10px; height:10px; border-radius:50%; margin-right:8px; }
.mon-buttons { margin-left:auto; display:flex; gap:8px; align-items:center; }
.mon-btn { border:1px solid #2f6fb5; background:#2f6fb5; color:#fff; border-radius:8px; padding:7px 14px;
           font-size:13px; cursor:pointer; } .mon-btn.alt { background:#fff; color:#2f6fb5; }
.mon-btn:disabled { opacity:0.45; cursor:not-allowed; }
.mon-msg { font-size:12px; color:#5f6368; width:100%; text-align:right; }
.mon-flow { display:flex; align-items:stretch; gap:6px; padding:8px; overflow-x:auto; }
.mon-stage { flex:1; min-width:140px; border:2px solid; border-radius:10px; padding:10px; background:#fff; }
.mon-stage .name { font-weight:600; font-size:14px; } .mon-stage .help { font-size:11px; color:#5f6368; }
.mon-stage .st { font-size:13px; font-weight:600; margin-top:6px; } .mon-stage .num { font-size:12px; }
.mon-stage .detail { font-size:11px; color:#374151; margin-top:4px; overflow:hidden; display:-webkit-box;
                     -webkit-line-clamp:3; -webkit-box-orient:vertical; word-break:break-word; }
.mon-arrow { align-self:center; color:#9ca3af; font-size:18px; }
.mon-log { background:#111827; color:#e5e7eb; font-size:11px; line-height:1.45; padding:10px; border-radius:8px;
           height:330px; overflow:auto; white-space:pre; margin:0; }
.mon-kv { width:100%; font-size:12px; border-collapse:collapse; } .mon-kv td { padding:4px 6px; border-top:1px solid #eee; }
.mon-kv td:first-child { color:#5f6368; white-space:nowrap; }
.mon-h { font-size:13px; font-weight:600; margin:6px 6px 6px 6px; }
.mon-row > .card { min-width:0; }          /* long log lines scroll inside the card, not the page */
"""


# ----------------------------------------------------------------------------------------- files and processes

def read_status() -> dict | None:
    """logs/run_status.json, or None when no run has written it yet (or it cannot be read)."""
    try:
        return json.loads(status_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def pid_alive(pid: int | None) -> bool:
    """Is the process still running? (Never sends a signal that could stop it.)"""
    if not pid:
        return False
    if os.name == "nt":                                   # os.kill(pid, 0) would send Ctrl+C on Windows
        import ctypes
        handle = ctypes.windll.kernel32.OpenProcess(0x1000, False, int(pid))   # QUERY_LIMITED_INFORMATION
        if not handle:
            return False
        code = ctypes.c_ulong()
        ctypes.windll.kernel32.GetExitCodeProcess(handle, ctypes.byref(code))
        ctypes.windll.kernel32.CloseHandle(handle)
        return code.value == 259                          # STILL_ACTIVE
    try:
        os.kill(int(pid), 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def live_state(status: dict | None) -> str:
    """'none', 'running', 'interrupted' (process gone while 'running'), or the finished run's status."""
    if not status:
        return "none"
    if status.get("status") == "running":
        return "running" if pid_alive(status.get("pid")) else "interrupted"
    return status.get("status") or "none"


def start_run(full: bool = False) -> tuple[bool, str]:
    """Start run_pipeline.py in the background unless a run is already going. Returns (started, message)."""
    global _launched
    if _launched is not None and _launched.poll() is None:
        return False, "A run started from this page is still going."
    if live_state(read_status()) == "running":
        return False, "A run is already going (started elsewhere, e.g. a terminal)."
    cmd = [sys.executable, str(Path(common.ROOT) / "run_pipeline.py")] + (["--full"] if full else [])
    kwargs = {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP} if os.name == "nt" else {"start_new_session": True}
    _launched = subprocess.Popen(cmd, cwd=common.ROOT, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                 stderr=subprocess.DEVNULL, **kwargs)
    return True, f"Started {'a full' if full else 'an incremental'} run (process {_launched.pid})."


def latest_log() -> Path | None:
    logs = sorted(Path(common.LOGS).glob("pipeline_*.log"))
    return logs[-1] if logs else None


def log_tail(path: str | Path | None, n: int = LOG_LINES) -> str:
    """Last n lines of the log file (the latest pipeline log when path is None)."""
    path = Path(path) if path else latest_log()
    if path is None or not path.exists():
        return "No log file yet."
    with open(path, encoding="utf-8", errors="replace") as f:
        lines = f.readlines()
    return "".join(lines[-n:]) or "(empty log)"


def next_scheduled(now: datetime) -> datetime:
    """Next GitHub Actions schedule time after `now` (UTC), from SCHEDULE_UTC."""
    weekday, hour, minute = SCHEDULE_UTC
    now = now.astimezone(timezone.utc)
    candidate = now.replace(hour=hour, minute=minute, second=0, microsecond=0) + timedelta(days=(weekday - now.weekday()) % 7)
    return candidate if candidate > now else candidate + timedelta(days=7)


def raw_summary() -> pd.DataFrame:
    """Per source: when it was last downloaded, files and records in that download, raw files kept in total.

    One download can save several files (WFP prices + markets, one file per API page), so the last download is
    every file retrieved within 5 minutes of the source's latest file (data/raw/manifest.csv).
    """
    cols = ["source", "last_download", "files_last", "records_last", "files"]
    try:
        m = pd.read_csv(common.MANIFEST)
    except (OSError, ValueError):
        return pd.DataFrame(columns=cols)
    m["at"] = pd.to_datetime(m["retrieved_at_utc"], utc=True)
    out = []
    for source, g in m.groupby("source"):
        last = g[(g["at"].max() - g["at"]).dt.total_seconds() <= 300]
        out.append([source, g["at"].max(), len(last), int(last["records"].sum()), len(g)])
    return pd.DataFrame(out, columns=cols)


def read_json(path: Path) -> dict:
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


# ----------------------------------------------------------------------------------------- rendering

def _ts(value) -> pd.Timestamp | None:
    if value is None or (not isinstance(value, str) and pd.isna(value)):
        return None
    return pd.Timestamp(value)


def _seconds(entry: dict, now: datetime | None = None) -> float | None:
    start, end = _ts(entry.get("started_at")), _ts(entry.get("ended_at"))
    if start is None:
        return None
    if end is None:
        if now is None:
            return None
        end = pd.Timestamp(now.astimezone(timezone.utc).replace(tzinfo=None))
    return max((end - start).total_seconds(), 0.0)


def flow(stages: list[dict], interrupted: bool = False, now: datetime | None = None) -> html.Div:
    """The six stages as coloured boxes. Stages with no entry were not reached ('not reached')."""
    by_name = {s.get("stage"): s for s in stages}
    boxes = []
    for i, name in enumerate(STAGES):
        entry = by_name.get(name, {})
        status = entry.get("status") or "pending"
        if status == "running" and interrupted:
            status = "interrupted"
        secs = _seconds(entry, now if status == "running" else None)
        rows = entry.get("rows")
        label = {"pending": "not reached", "running": "running..."}.get(status, status)
        nums = " · ".join(x for x in [f"{int(rows):,} rows" if rows is not None and not pd.isna(rows) else "",
                                      f"{secs:.1f} s" if secs is not None else ""] if x)
        detail = entry.get("detail") or ""
        boxes.append(html.Div([
            html.Div(f"{i + 1}. {name}", className="name"), html.Div(STAGE_HELP[name], className="help"),
            html.Div(label, className="st", style={"color": STATUS_COLOR[status]}),
            html.Div(nums, className="num"), html.Div(detail, className="detail", title=detail),
        ], className="mon-stage", style={"borderColor": STATUS_COLOR[status]}))
        if i < len(STAGES) - 1:
            boxes.append(html.Div("→", className="mon-arrow"))
    return html.Div(boxes, className="mon-flow")


def banner(status: dict | None, state: str, now: datetime) -> tuple[html.Div, str]:
    """Headline of the current or last run: (component, colour)."""
    if state == "none":
        return html.Div([html.Div("No live run status yet", className="mon-state"),
                         html.Div("Start a run with the buttons; earlier runs are in the list below.",
                                  className="mon-sub")]), STATUS_COLOR["pending"]
    run_id = status.get("run_id")
    mode = "full" if status.get("full_run") else "incremental"
    stages = status.get("stages") or []
    current = next((s for s in reversed(stages) if s.get("status") in ("running", "failed")), stages[-1] if stages else {})
    total = _seconds(status, now if state == "running" else None)
    took = f"{total:.0f} s" if total is not None else ""
    if state == "running":
        head = f"Running: {current.get('stage', 'starting')} ({took})"
        sub = f"Run {run_id}, {mode}. Updates every {TICK_MS / 1000:.1f} s."
    elif state == "interrupted":
        head = f"Interrupted during {current.get('stage', '?')}"
        sub = (f"Run {run_id}: the process ended without finishing (stopped or crashed). "
               f"run_log may still show it as running.")
    elif state == "success":
        end = _ts(status.get("ended_at"))
        head = f"Last run succeeded in {took}"
        sub = (f"Run {run_id}, {mode}, finished {end:%Y-%m-%d %H:%M} UTC · extracted {status.get('rows_extracted')}, "
               f"loaded {status.get('rows_loaded')}, quarantined {status.get('rows_quarantined')}")
    else:
        head = f"Last run failed at {current.get('stage', '?')}"
        sub = f"Run {run_id}, {mode}: {status.get('error') or current.get('detail') or 'see the log'}"
    color = STATUS_COLOR.get(state, STATUS_COLOR["pending"])
    return html.Div([html.Div([html.Span(className="mon-dot", style={"background": color}), head],
                              className="mon-state"),
                     html.Div(sub, className="mon-sub")]), color


def fig_runs(runs: pd.DataFrame) -> go.Figure:
    """Every logged run: start time vs duration, coloured by status."""
    fig = go.Figure()
    if runs.empty:
        fig.add_annotation(text="No runs logged yet.", showarrow=False, x=0.5, y=0.5, xref="paper", yref="paper")
    else:
        r = runs.assign(seconds=(pd.to_datetime(runs["ended_at"]) - pd.to_datetime(runs["started_at"]))
                        .dt.total_seconds())
        for status in ["success", "failed", "running"]:
            part = r[r["status"] == status]
            if part.empty:
                continue
            fig.add_trace(go.Scatter(
                x=part["started_at"], y=part["seconds"].fillna(0), mode="markers", name=status,
                marker=dict(color=STATUS_COLOR[status], size=10, line=dict(color="#fff", width=1)),
                customdata=part[["run_id", "full_run", "rows_extracted", "rows_loaded", "rows_quarantined"]]
                .astype(str).values,
                hovertemplate="%{customdata[0]}<br>full: %{customdata[1]}<br>%{y:.0f} s<br>extracted "
                              "%{customdata[2]}, loaded %{customdata[3]}, quarantined %{customdata[4]}<extra></extra>"))
    fig.update_layout(title=dict(text="<b>Run history</b><br><span style='font-size:12px;color:#5f6368'>"
                                      "When each logged run started and how long it took (UTC). Hover for its "
                                      "row counts.</span>", x=0.01),
                      height=300, margin=dict(l=50, r=20, t=70, b=40), plot_bgcolor="#fff", paper_bgcolor="#fff",
                      legend=dict(orientation="h", y=-0.2), font=dict(size=12),
                      yaxis=dict(title="seconds", gridcolor="#eee", rangemode="tozero"), xaxis=dict(gridcolor="#eee"))
    return fig


def state_panel(now: datetime) -> html.Div:
    """Watermarks, HDX change dates, latest raw file per source, next scheduled run."""
    marks = read_json(Path(common.DATA) / "state" / "watermarks.json")
    hdx = read_json(Path(common.DATA) / "state" / "hdx_last_modified.json")
    raw = raw_summary()
    nxt = next_scheduled(now)
    rows = [html.Tr([html.Td("Next scheduled run"),
                     html.Td(f"{nxt:%a %d %b %H:%M} UTC (GitHub Actions, weekly; only if the workflow is enabled)")])]
    rows += [html.Tr([html.Td(f"Watermark {k}"), html.Td(v)]) for k, v in sorted(marks.items())] or \
        [html.Tr([html.Td("Watermarks"), html.Td("none yet: the next run extracts everything")])]
    rows += [html.Tr([html.Td(f"HDX changed {k}"), html.Td(str(v)[:16].replace("T", " "))]) for k, v in sorted(hdx.items())]
    rows += [html.Tr([html.Td(f"Raw {r.source}"),
                      html.Td(f"last download {r.last_download:%Y-%m-%d %H:%M} UTC: {r.files_last} file(s), "
                              f"{r.records_last:,} records · {r.files} files kept")])
             for r in raw.itertuples()]
    return html.Div([html.Div("State carried between runs", className="mon-h"),
                     html.Table(rows, className="mon-kv")])


# ----------------------------------------------------------------------------------------- layout and callbacks

def layout() -> html.Div:
    """Cheap: no warehouse query. The callbacks fill everything on page load and every tick."""
    return html.Div([
        dcc.Interval(id="mon-tick", interval=TICK_MS),
        dcc.Store(id="mon-version"),
        html.Div([html.Div(id="mon-banner"),
                  html.Div([html.Button("Run now", id="mon-run", className="mon-btn",
                                        title="python run_pipeline.py (incremental)"),
                            html.Button("Full run", id="mon-run-full", className="mon-btn alt",
                                        title="python run_pipeline.py --full (downloads everything again)")],
                           className="mon-buttons"),
                  html.Div(id="mon-msg", className="mon-msg")], className="mon-banner"),
        html.Div([html.Div([html.Span("Run flow", className="mon-h"),
                            dcc.Dropdown(id="mon-pick", value="live", clearable=False, style={"width": "360px"},
                                         options=[{"label": "Current / latest run (live)", "value": "live"}])],
                           className="picker"),
                  html.Div(id="mon-flow-live"), html.Div(id="mon-flow-hist", style={"display": "none"})],
                 className="card"),
        html.Div([html.Div([html.Div(id="mon-log-title", className="mon-h"), html.Pre(id="mon-log", className="mon-log")],
                           className="card"),
                  html.Div(id="mon-info", className="card")], className="row2 mon-row"),
        html.Div(dcc.Graph(id="mon-history", config={"displaylogo": False}), className="card"),
        html.P("Live parts read logs/run_status.json and the log file (the warehouse is locked while a run writes); "
               "history reads run_log and run_stage. Go back to the dashboard after a run to see the new data.",
               className="note"),
    ])


def on_tick(_n, pick, now: datetime | None = None):
    """Every tick: banner, live flow, log, buttons, and a version string that changes when a run starts or ends."""
    now = now or datetime.now(timezone.utc)
    status = read_status()
    state = live_state(status)
    head, _color = banner(status, state, now)
    live = pick in (None, "live")
    if status:
        live_flow = flow(status.get("stages") or [], interrupted=state == "interrupted", now=now)
        log_file = status.get("log_file")
    else:
        live_flow = html.Div("No live status file yet (runs before the monitor existed): pick a run from the list.",
                             className="note")
        log_file = None
    log_title = f"Log: {Path(log_file).name if log_file else (latest_log().name if latest_log() else '-')}"
    running = state == "running"
    version = f"{status.get('run_id') if status else '-'}|{state}"
    return (head, live_flow, {"display": "block" if live else "none"}, {"display": "none" if live else "block"},
            log_title, log_tail(log_file), running, running, version)


def on_version(version, pick, now: datetime | None = None):
    """When a run starts or ends (or a run is picked): history chart, run list and the picked run's flow."""
    now = now or datetime.now(timezone.utc)
    info = state_panel(now)
    if (version or "").endswith("|running"):
        busy = html.Div("The warehouse is locked while a run writes; earlier runs show again when it ends.",
                        className="note")
        return dash.no_update, dash.no_update, busy, info
    if not data.available():
        return fig_runs(pd.DataFrame()), [{"label": "Current / latest run (live)", "value": "live"}], \
            html.Div("No warehouse yet.", className="note"), info
    runs = data.query("""SELECT run_id, status, full_run, started_at, ended_at, rows_extracted, rows_loaded,
                                rows_quarantined, error FROM run_log ORDER BY started_at DESC""")
    options = [{"label": "Current / latest run (live)", "value": "live"}] + [
        {"label": f"{r.run_id} · {r.status} · {'full' if r.full_run else 'incremental'}", "value": r.run_id}
        for r in runs.itertuples()]
    hist = dash.no_update
    if pick not in (None, "live"):
        stages = data.query("""SELECT stage, status, started_at, ended_at, rows, detail FROM run_stage
                               WHERE run_id = ? ORDER BY started_at""", [pick])
        hist = flow(stages.to_dict("records")) if len(stages) else \
            html.Div("No stage rows for this run (it ran before run_stage existed).", className="note")
    return fig_runs(runs), options, hist, info


def on_click(_run, _full):
    """Run buttons: start a run in the background."""
    if ctx.triggered_id not in ("mon-run", "mon-run-full"):
        return dash.no_update
    _ok, message = start_run(full=ctx.triggered_id == "mon-run-full")
    return message


def register(app: dash.Dash) -> None:
    app.callback(Output("mon-banner", "children"), Output("mon-flow-live", "children"),
                 Output("mon-flow-live", "style"), Output("mon-flow-hist", "style"),
                 Output("mon-log-title", "children"), Output("mon-log", "children"),
                 Output("mon-run", "disabled"), Output("mon-run-full", "disabled"), Output("mon-version", "data"),
                 Input("mon-tick", "n_intervals"), Input("mon-pick", "value"))(on_tick)
    app.callback(Output("mon-history", "figure"), Output("mon-pick", "options"), Output("mon-flow-hist", "children"),
                 Output("mon-info", "children"),
                 Input("mon-version", "data"), Input("mon-pick", "value"))(on_version)
    app.callback(Output("mon-msg", "children"), Input("mon-run", "n_clicks"), Input("mon-run-full", "n_clicks"),
                 prevent_initial_call=True)(on_click)
