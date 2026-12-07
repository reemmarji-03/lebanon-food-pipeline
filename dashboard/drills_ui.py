"""The "Failure drills" tab of the Data engineering page: break the pipeline on purpose and watch it cope.

Each card describes one drill (src/quality/drills.py): what goes wrong and what the pipeline must do. "Run drill"
starts `python -m src.quality.drills <drill>` in the background (one drill at a time). The live panel follows the
drill through its phases (prepare, baseline runs, fault, verify), shows the sandbox pipeline run as the same
stage boxes as the Pipeline tab and its log as it is written, then the checklist: each expectation passed or
failed, with what was observed.

Everything a drill does happens in data/drills/<drill>/: the real data, warehouse, logs and alerts are never
touched, so drills are safe to run during a demo.
"""

from __future__ import annotations

import os
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

import dash
from dash import Input, Output, State, ctx, dcc, html

from dashboard import monitor
from src.extract import common
from src.quality import drills

TICK_MS = 1500
PHASE_LABEL = {"prepare": "1. Prepare sandbox", "baseline": "2. Healthy baseline runs",
               "fault": "3. Plant the fault and run", "verify": "4. Check the safeguards"}
_launched: subprocess.Popen | None = None

CSS = """
.drill-grid { display:grid; grid-template-columns:repeat(4, 1fr); gap:12px; margin-bottom:16px; }
.drill { background:#fff; border:1px solid #e7e7e7; border-radius:10px; padding:12px; display:flex;
         flex-direction:column; gap:6px; }
.drill .t { font-weight:600; font-size:14px; } .drill .s { font-size:12px; color:#374151; }
.drill ul { margin:0; padding-left:16px; font-size:11px; color:#5f6368; }
.drill .last { font-size:11px; color:#5f6368; margin-top:auto; }
.phases { display:flex; gap:6px; padding:8px; }
.phase { flex:1; border:2px solid; border-radius:10px; padding:8px; font-size:12px; font-weight:600; background:#fff; }
.checklist { width:100%; font-size:12px; border-collapse:collapse; }
.checklist td { padding:5px 6px; border-top:1px solid #eee; vertical-align:top; }
.checklist .mark { font-weight:700; width:18px; }
"""


def running_drill() -> str | None:
    """The drill currently running (by its progress file and process), if any."""
    for drill_id in drills.DRILLS:
        p = drills.read_progress(drill_id)
        if p.get("status") == "running" and monitor.pid_alive(p.get("pid")):
            return drill_id
    return None


def start(drill_ids: list[str]) -> tuple[bool, str]:
    global _launched
    if (_launched is not None and _launched.poll() is None) or running_drill():
        return False, "A drill is already running: wait for it to finish."
    cmd = [sys.executable, "-m", "src.quality.drills", *drill_ids]
    kwargs = {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP} if os.name == "nt" else {"start_new_session": True}
    _launched = subprocess.Popen(cmd, cwd=common.ROOT, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                 stderr=subprocess.DEVNULL, **kwargs)
    return True, f"Started {', '.join(drill_ids)} (process {_launched.pid}). It runs in data/drills/, not on your data."


def last_result(drill_id: str) -> str:
    p = drills.read_progress(drill_id)
    if not p:
        return "Never run"
    when = str(p.get("ended_at") or p.get("started_at") or "")[:16].replace("T", " ")
    passed = sum(c["ok"] for c in p.get("checks", []))
    total = len(p.get("checks", []))
    return {"passed": f"Passed {passed}/{total} checks · {when} UTC",
            "failed": f"FAILED {total - passed} of {total} checks · {when} UTC",
            "error": f"Error · {when} UTC", "running": "Running now..."}.get(p.get("status"), "?")


def cards() -> html.Div:
    out = []
    for d in drills.DRILLS.values():
        out.append(html.Div([
            html.Div(d.title, className="t"), html.Div(d.story, className="s"),
            html.Div("The pipeline must:", className="s", style={"fontWeight": 600}),
            html.Ul([html.Li(e) for e in d.expect]),
            html.Div(last_result(d.id), className="last", id=f"drill-last-{d.id}"),
            html.Button("Run drill", id={"type": "drill-run", "id": d.id}, className="mon-btn"),
        ], className="drill"))
    return html.Div(out, className="drill-grid")


def layout() -> html.Div:
    return html.Div([
        dcc.Interval(id="drill-tick", interval=TICK_MS),
        html.Div([html.Div([html.Div("Failure drills", className="mon-state"),
                            html.Div("Break the pipeline on purpose, on a sandbox copy of the data, and check that "
                                     "every safeguard works: retries, quarantine, stop tests, schema checks, alerts. "
                                     "Your real data and warehouse are never touched.", className="mon-sub")]),
                  html.Div([html.Button("Run all four", id="drill-run-all", className="mon-btn alt")],
                           className="mon-buttons"),
                  html.Div(id="drill-msg", className="mon-msg")], className="mon-banner"),
        html.Div(id="drill-cards", children=cards()),
        html.Div([html.Div([html.Span("Follow drill", className="mon-h"),
                            dcc.Dropdown(id="drill-pick", value="source_down", clearable=False, style={"width": "300px"},
                                         options=[{"label": d.title, "value": d.id} for d in drills.DRILLS.values()])],
                           className="picker"),
                  html.Div(id="drill-phases"), html.Div(id="drill-flow")], className="card"),
        html.Div([html.Div([html.Div(id="drill-log-title", className="mon-h"),
                            html.Pre(id="drill-log", className="mon-log")], className="card"),
                  html.Div(id="drill-checks", className="card")], className="row2 mon-row"),
    ])


def phases_view(progress: dict) -> html.Div:
    boxes = []
    for name in drills.PHASES:
        status = (progress.get("phases") or {}).get(name, "pending")
        color = monitor.STATUS_COLOR.get(status, monitor.STATUS_COLOR["pending"])
        label = {"pending": "waiting", "running": "running..."}.get(status, status)
        boxes.append(html.Div([html.Div(PHASE_LABEL[name]), html.Div(label, style={"color": color})],
                              className="phase", style={"borderColor": color}))
    return html.Div(boxes, className="phases")


def checks_view(progress: dict) -> html.Div:
    if not progress:
        return html.Div([html.Div("Checks", className="mon-h"), html.P("Not run yet.", className="note")])
    rows = [html.Tr([html.Td("✓" if c["ok"] else "✗", className="mark",
                             style={"color": "#2f9e66" if c["ok"] else "#c62828"}),
                     html.Td(c["check"], style={"fontWeight": 600}), html.Td(c["observed"])])
            for c in progress.get("checks", [])]
    status = progress.get("status")
    head = {"passed": "Every safeguard worked", "failed": "A safeguard did NOT work",
            "error": f"The drill could not run: {progress.get('error')}", "running": "Checks appear when the drill ends"}
    color = {"passed": "#2f9e66", "failed": "#c62828", "error": "#c62828"}.get(status, "#5f6368")
    return html.Div([html.Div(head.get(status, ""), className="mon-h", style={"color": color}),
                     html.Table(rows, className="checklist")])


def on_tick(_n, pick, now: datetime | None = None):
    now = now or datetime.now(timezone.utc)
    drill_id = running_drill() or pick
    progress = drills.read_progress(drill_id)
    status_file = drills.sandbox(drill_id) / "logs" / "run_status.json"
    run_status = monitor.read_json(status_file) if status_file.exists() else {}
    live = monitor.live_state(run_status) if run_status else "none"
    flow = monitor.flow(run_status.get("stages") or [], interrupted=live == "interrupted", now=now) if run_status \
        else html.Div("The pipeline run of this drill appears here.", className="note")
    log_file = run_status.get("log_file")
    title = f"{drills.DRILLS[drill_id].title}: log {Path(log_file).name if log_file else '-'}"
    lasts = [last_result(d) for d in drills.DRILLS]
    busy = running_drill() is not None
    return (phases_view(progress), flow, title, monitor.log_tail(log_file) if log_file else "No log yet.",
            checks_view(progress), drill_id, busy, *lasts)


def on_click(_clicks, _all):
    trigger = ctx.triggered_id
    if trigger == "drill-run-all":
        _ok, msg = start(list(drills.DRILLS))
    elif isinstance(trigger, dict) and trigger.get("type") == "drill-run":
        _ok, msg = start([trigger["id"]])
    else:
        return dash.no_update, dash.no_update
    first = next(iter(drills.DRILLS)) if trigger == "drill-run-all" else trigger["id"]
    return msg, first


def register(app: dash.Dash) -> None:
    app.callback(Output("drill-phases", "children"), Output("drill-flow", "children"),
                 Output("drill-log-title", "children"), Output("drill-log", "children"),
                 Output("drill-checks", "children"), Output("drill-pick", "value", allow_duplicate=True),
                 Output("drill-run-all", "disabled"),
                 *[Output(f"drill-last-{d}", "children") for d in drills.DRILLS],
                 Input("drill-tick", "n_intervals"), State("drill-pick", "value"), prevent_initial_call="initial_duplicate")(on_tick)
    app.callback(Output("drill-msg", "children"), Output("drill-pick", "value", allow_duplicate=True),
                 Input({"type": "drill-run", "id": dash.ALL}, "n_clicks"), Input("drill-run-all", "n_clicks"),
                 prevent_initial_call=True)(on_click)
