"""Alerts and data-quality views of the dashboard.

  alert_bar()        a strip at the top of both pages: red (critical), amber (warning), blue (a run is going),
                     green on the engineering page when nothing needs attention. Reads logs/alerts.json, written
                     by the pipeline after every run (src/quality/alerts.py), and logs/run_status.json: plain
                     files, so it works even while a run has the warehouse locked.
  alerts_panel()     every current alert with its level, what happened and the run it belongs to
  tests_panel()      every data test (T1-T15) of the latest run that ran the tests: severity, result, rows, detail,
                     and the change since the previous comparable run (data_test_result)

The engineering page refreshes the bar every ALERT_TICK_MS; the results page shows it as of the page load.
"""

from __future__ import annotations

import pandas as pd
from dash import Input, Output, dcc, html

from dashboard import data, monitor
from src.quality import alerts

ALERT_TICK_MS = 5000
LEVEL_STYLE = {   # (background, border/text accent, label)
    "critical": ("#fdecea", "#c62828", "Critical"),
    "warning": ("#fff4e0", "#b26a00", "Warning"),
    "info": ("#eef2f7", "#4b5563", "Info"),
    "running": ("#e8f0fb", "#2f6fb5", "Running"),
    "ok": ("#e9f6ef", "#2f9e66", "All clear"),
}
SEVERITY_ORDER = {"stop": 0, "quarantine": 1, "warn": 2}

CSS = """
.alert-bar { max-width:1192px; margin:16px auto 0 auto; border-radius:10px; padding:10px 16px; display:flex;
             gap:12px; align-items:center; font-size:13px; border:1px solid; }
.alert-bar .lvl { font-weight:700; text-transform:uppercase; font-size:11px; letter-spacing:0.04em; }
.alert-bar a { margin-left:auto; white-space:nowrap; }
.alert-card { border-left:5px solid; border-radius:8px; padding:8px 12px; margin:8px; background:#fff; }
.alert-card .t { font-weight:600; font-size:13px; } .alert-card .d { font-size:12px; color:#374151; margin-top:2px;
               word-break:break-word; }
.alert-card .m { font-size:11px; color:#6b7280; margin-top:2px; }
.badge { display:inline-block; border-radius:10px; padding:1px 8px; font-size:11px; font-weight:600; color:#fff; }
"""


def current() -> tuple[str, list[dict], dict]:
    """(level, alerts, document) with a running pipeline taking precedence over the last run's alerts."""
    doc = alerts.read()
    items = doc.get("alerts", [])
    status = monitor.read_status()
    if monitor.live_state(status) == "running":
        return "running", items, doc
    return doc.get("level", "ok" if doc else "none"), items, doc


def alert_bar(engineering: bool = False) -> html.Div | None:
    """The strip shown above a page, or None when there is nothing to say on the results page."""
    level, items, doc = current()
    loud = [a for a in items if a["level"] in ("critical", "warning")]
    if level == "running":
        status = monitor.read_status() or {}
        stage = next((s["stage"] for s in reversed(status.get("stages") or []) if s.get("status") == "running"), "starting")
        text = f"A pipeline run is going ({stage}). Data on this page refreshes when it finishes."
    elif loud:
        level = loud[0]["level"]
        more = f" (+{len(loud) - 1} more)" if len(loud) > 1 else ""
        text = f"{loud[0]['title']}{more}" + (f": {loud[0]['detail'][:160]}" if loud[0].get("detail") else "")
    elif engineering and doc:
        level = "ok"
        known = sum(a["level"] == "info" for a in items)
        text = f"Nothing needs attention after run {doc.get('run_id')}" + (f" · {known} known issue(s), unchanged" if known else "")
    elif engineering:
        level, text = "info", "No alerts yet: they are written after each pipeline run."
    else:
        return None
    bg, accent, label = LEVEL_STYLE[level]
    link = None if engineering else dcc.Link("Details", href="/engineering", style={"color": accent})
    return html.Div([html.Span(label, className="lvl", style={"color": accent}), html.Span(text), link],
                    className="alert-bar", style={"background": bg, "borderColor": accent}, id="alert-bar-inner")


def alerts_panel() -> html.Div:
    _level, items, doc = current()
    if not doc:
        return html.Div([html.Div("Alerts", className="mon-h"),
                         html.P("No alerts file yet: run the pipeline once.", className="note")])
    cards = []
    for a in items:
        bg, accent, label = LEVEL_STYLE[a["level"]]
        cards.append(html.Div([html.Div([html.Span(label, className="badge", style={"background": accent}), " ",
                                         a["title"]], className="t"),
                               html.Div(a.get("detail") or "", className="d"),
                               html.Div(f"{a['code']} · run {a.get('run_id') or '-'}", className="m")],
                              className="alert-card", style={"borderLeftColor": accent, "background": bg}))
    if not cards:
        bg, accent, label = LEVEL_STYLE["ok"]
        cards = [html.Div([html.Div("No alerts", className="t")], className="alert-card",
                          style={"borderLeftColor": accent, "background": bg})]
    return html.Div([
        html.Div(f"Alerts after run {doc.get('run_id')} (generated {str(doc.get('generated_at', ''))[:16].replace('T', ' ')} UTC)",
                 className="mon-h"),
        *cards,
        html.P("Critical and warning alerts fire on a failed run, a failed stop test, or a count that grew since the "
               "previous comparable run; unchanged, documented issues are info. Set ALERT_WEBHOOK_URL in .env to "
               "also get them in Slack or Discord.", className="note"),
    ])


def test_results() -> pd.DataFrame:
    """Latest run with test results, with the previous comparable run's counts (same full/incremental kind)."""
    if not data.available():
        return pd.DataFrame()
    try:
        res = data.query("""
            WITH tested AS (SELECT DISTINCT r.run_id, l.started_at, l.full_run FROM data_test_result r
                            JOIN run_log l USING (run_id)),
                 latest AS (SELECT * FROM tested ORDER BY started_at DESC LIMIT 1),
                 prev AS (SELECT t.run_id FROM tested t, latest l WHERE t.full_run = l.full_run
                          AND t.started_at < l.started_at ORDER BY t.started_at DESC LIMIT 1)
            SELECT c.run_id, c.test_id, c.severity, c.table_name, c.failed, c.passed, c.detail, p.failed AS before
            FROM data_test_result c JOIN latest USING (run_id)
            LEFT JOIN data_test_result p ON p.run_id = (SELECT run_id FROM prev)
                 AND p.test_id = c.test_id AND p.severity = c.severity""")
    except Exception:  # noqa: BLE001 - warehouse from before data_test_result existed
        return pd.DataFrame()
    if res.empty:
        return res
    res["order"] = res["test_id"].str[1:].astype(int)
    return res.sort_values(["order", "severity"]).drop(columns="order")


def tests_panel() -> html.Div:
    res = test_results()
    if res.empty:
        return html.Div([html.Div("Data tests", className="mon-h"),
                         html.P("No test results stored yet: run the pipeline once.", className="note")])
    rows = []
    for r in res.itertuples():
        if r.passed:
            badge, color = "pass", "#2f9e66"
        else:
            badge, color = {"stop": ("STOP", "#c62828"), "quarantine": ("quarantined", "#b26a00"),
                            "warn": ("warning", "#6b7280")}[r.severity]
        change = ""
        if pd.notna(r.before):
            diff = int(r.failed) - int(r.before)
            change = "same as before" if diff == 0 else f"{diff:+d} vs previous run"
        rows.append(html.Tr([html.Td(r.test_id, style={"fontWeight": 600}), html.Td(r.severity),
                             html.Td(r.table_name or ""),
                             html.Td(html.Span(badge, className="badge", style={"background": color})),
                             html.Td(f"{int(r.failed):,}", style={"textAlign": "right"}), html.Td(change, style={"whiteSpace": "nowrap"}),
                             html.Td(r.detail or "", style={"fontSize": "11px", "color": "#374151"})]))
    head = html.Tr([html.Th(h) for h in ["Test", "Severity", "Table", "Result", "Rows", "Change", "Detail"]])
    return html.Div([
        html.Div(f"Data tests of run {res['run_id'].iloc[0]}", className="mon-h"),
        html.Table([head, *rows], className="mon-kv"),
        html.P("stop = the run halts before loading; quarantine = failing rows are set aside with a reason; "
               "warn = logged only. Every row is accounted for: rows in = passed + quarantined.", className="note"),
    ])


def register(app) -> None:
    """Live alert bar on the engineering page."""
    app.callback(Output("alert-bar", "children"), Input("alert-tick", "n_intervals"))(
        lambda _n: alert_bar(engineering=True))
