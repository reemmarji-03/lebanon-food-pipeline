"""Dash application; reads only the DuckDB warehouse (dashboard/data.py).

Run:  python dashboard/app.py          then open http://127.0.0.1:8050

Tab "Prices and hunger"
  Filters (one row): governorate, district, currency LBP/USD, years, items (max 5).
  Chart 1  basket index for the chosen area over time; in LBP with the market exchange rate and CPI, all
           indexed Jan 2019 = 100 on one axis; crisis events marked; chosen items as grey lines    Q1, Q2
  Chart 2  change since Jan 2019 by governorate (or by district inside the chosen governorate), ranked  Q3
  Treemap  price change per item since 2019, grouped by category                                    Q3
  Chart 3  basket rise vs Phase 3+ share per district for one IPC analysis                            Q4
  Map      governorates (9 shapes, Keserwan-Jbeil computed from its districts) shaded by Phase 3+     Q4
  Phases   IPC phases 1-5 per governorate for the same analysis                                      Q4
  Chart 4  national Phase 3+ share per IPC period (projections dashed) above the national basket index  Q5
Tab "Currency": official vs market exchange rate; the basket in USD at each rate (why D5, data test T9).
Separate page /engineering ("Data engineering" link in the header), kept apart from the results:
  Tab "Pipeline": live pipeline monitor with run buttons (dashboard/monitor.py, Reem).
  Tab "Alerts & checks": current alerts and every data test of the latest run (dashboard/quality_ui.py).
  Tab "Failure drills": break the pipeline on purpose in a sandbox and watch the safeguards (dashboard/drills_ui.py).
  Both pages: an alert bar at the top when something needs attention (red critical, amber warning).
  Tab "Health": last runs (run_log) and quarantined rows by test.

Callbacks: governorate -> district options; the filters update charts 1-2 and the treemap; the analysis picker
and governorate update chart 3, the map and the phase bars; clicking a district on the scatter or a governorate
on the map sets the governorate filter.

The map, phase bars, treemap and the Currency charts adapt charts from Karim's earlier data-visualisation
project (same boundary file, geoBoundaries LBN ADM1, CC BY 4.0), rebuilt on this warehouse's standardised data.

Design rules (dataviz skill): one y-axis per chart (several measures are indexed to one base or split into
panels), categorical colours in fixed order (basket, exchange rate, CPI), thin lines, recessive grid,
hover on every mark, every figure built by a plain function of DataFrames so it can be unit-tested.
"""

from __future__ import annotations

import sys
from pathlib import Path

if __package__ in (None, ""):                       # `python dashboard/app.py`
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import math

import dash
import pandas as pd
import plotly.graph_objects as go
from dash import Input, Output, State, ctx, dash_table, dcc, html
from plotly.subplots import make_subplots

from dashboard import data, drills_ui, monitor, quality_ui

# ----------------------------------------------------------------------------------------- style

C = {
    "basket": "#257de0", "fx": "#f47230", "cpi": "#00b894",            # categorical slots 1-3, fixed order
    "rise": "#ec4647", "fall": "#257de0",                              # diverging pair (red up, blue down)
    "muted": "#bdbdbd", "item": "#8c8c8c",
    "text": "#191919", "text2": "#666666", "grid": "#ececec", "surface": "#ffffff",
}
SEQ = [[0, "#cce3fd"], [0.5, "#519ced"], [1, "#0e3d7e"]]               # sequential blue
FONT = "system-ui, -apple-system, 'Segoe UI', Roboto, sans-serif"
MAX_ITEMS = 5
NATIONAL = "LBN"


def styled(fig: go.Figure, title: str, subtitle: str = "", height: int = 380) -> go.Figure:
    text = f"<b>{title}</b>" + (f"<br><span style='font-size:12px;color:{C['text2']}'>{subtitle}</span>" if subtitle else "")
    fig.update_layout(
        title=dict(text=text, x=0, xanchor="left", font=dict(size=15, color=C["text"])),
        font=dict(family=FONT, size=12, color=C["text"]), height=height,
        paper_bgcolor=C["surface"], plot_bgcolor=C["surface"],
        margin=dict(l=56, r=24, t=76, b=56), hoverlabel=dict(font=dict(family=FONT)),
        legend=dict(orientation="h", yanchor="top", y=-0.12, x=0, xanchor="left", font=dict(size=11)),
    )
    fig.update_xaxes(showgrid=False, linecolor=C["grid"], ticks="outside", tickcolor=C["grid"])
    fig.update_yaxes(gridcolor=C["grid"], zeroline=False, linecolor=C["grid"])
    return fig


def empty(title: str, message: str, height: int = 380) -> go.Figure:
    fig = styled(go.Figure(), title, height=height)
    fig.add_annotation(text=message, showarrow=False, x=0.5, y=0.5, xref="paper", yref="paper",
                       font=dict(color=C["text2"], size=13))
    fig.update_xaxes(visible=False)
    fig.update_yaxes(visible=False)
    return fig


def area_name(geo_key: str, names: dict[str, str]) -> str:
    return "Lebanon" if geo_key == NATIONAL else names.get(geo_key, geo_key)


# ----------------------------------------------------------------------------------------- chart 1

def fig_trend(index: pd.DataFrame, geo_key: str, currency: str, years: tuple[int, int], names: dict[str, str],
              fx: pd.DataFrame | None = None, cpi: pd.DataFrame | None = None,
              items: pd.DataFrame | None = None, item_names: dict[str, str] | None = None,
              events: pd.DataFrame | None = None) -> go.Figure:
    """Basket index of one area; in LBP also the exchange-rate and CPI indices (Jan 2019 = 100, one axis)."""
    col = f"index_{currency.lower()}"
    lo, hi = pd.Timestamp(f"{years[0]}-01-01"), pd.Timestamp(f"{years[1]}-12-31")
    name = area_name(geo_key, names)
    title = f"Food basket cost in {name}, {currency}"
    s = index[(index["geo_key"] == geo_key) & index["date"].between(lo, hi)].dropna(subset=[col])
    if s.empty:
        return empty(title, f"No basket index for {name} in {years[0]}-{years[1]}: WFP stopped pricing its "
                            "food there (from Jun 2023 only one market per governorate).")
    last = s.iloc[-1]
    change = (f"{last[col] / 100:,.0f} times its Jan 2019 cost" if last[col] >= 300
              else f"{last[col] / 100 - 1:+.0%} since Jan 2019")
    subtitle = (f"Index, Jan 2019 = 100. {month(last['date'])}: {last[col]:,.0f}, {change}. "
                "Old basket to Oct 2022, new basket after (chain-linked).")
    fig = go.Figure()
    for key, it in (items.groupby("commodity_key") if items is not None and len(items) else []):
        price = it.set_index("date")[f"price_{currency.lower()}_std"].dropna()
        price = price[(price.index >= pd.Timestamp("2019-01-01"))]
        if price.empty:
            continue
        base_date = price.index[0]
        rel = 100 * price / price.iloc[0]
        rel = rel[(rel.index >= lo) & (rel.index <= hi)]
        label = f"{(item_names or {}).get(key, key)} (= 100 in {month(base_date)})"
        fig.add_scatter(x=rel.index, y=rel.values, mode="lines", name=label, line=dict(color=C["item"], width=1),
                        opacity=0.8, hovertemplate=f"{label}: %{{y:,.0f}}<extra></extra>")
    if currency == "LBP":
        if fx is not None and len(fx):
            f = fx[fx["date"].between(lo, hi)]
            fig.add_scatter(x=f["date"], y=f["fx_index"], mode="lines", name="Market exchange rate",
                            line=dict(color=C["fx"], width=2),
                            customdata=f["fx_rate"], hovertemplate="Exchange rate: %{y:,.0f} (%{customdata:,.0f} LBP/USD)<extra></extra>")
        if cpi is not None and len(cpi):
            p = cpi[cpi["date"].between(lo, hi)]
            fig.add_scatter(x=p["date"], y=p["cpi_index_2019"], mode="lines+markers", name="Consumer prices (CPI, yearly)",
                            line=dict(color=C["cpi"], width=2, shape="hvh"), marker=dict(size=8),
                            customdata=p["year"], hovertemplate="CPI %{customdata}: %{y:,.0f}<extra></extra>")
    fig.add_scatter(x=s["date"], y=s[col], mode="lines", name="Food basket", line=dict(color=C["basket"], width=2.5),
                    customdata=s[["n_items", "n_districts", "basket"]],
                    hovertemplate="Food basket: %{y:,.0f}<br>%{customdata[2]} basket, %{customdata[0]} items, "
                                  "%{customdata[1]} district(s)<extra></extra>")
    fig.add_hline(y=100, line=dict(color=C["muted"], width=1, dash="dot"))
    styled(fig, title, subtitle, height=420)
    fig.update_layout(hovermode="x unified", showlegend=True)
    if currency == "LBP":
        top = max(float(s[col].max()), float(fx["fx_index"].max()) if fx is not None and len(fx) else 0)
        ticks = [t for t in [50, 100, 200, 500, 1000, 2000, 5000, 10000, 20000] if t <= top * 1.5]
        fig.update_yaxes(type="log", title_text="Index (log scale)", tickvals=ticks, tickformat=",")
    else:
        fig.update_yaxes(title_text="Index")
    mark_events(fig, events, lo, hi)
    return fig


def month(ts) -> str:
    return pd.Timestamp(ts).strftime("%b %Y")


def mark_events(fig: go.Figure, events: pd.DataFrame | None, lo, hi) -> None:
    if events is None:
        return
    shown = events[events["date"].between(lo, hi)].reset_index(drop=True)
    for _, e in shown.iterrows():
        fig.add_vline(x=e["date"], line=dict(color=C["muted"], width=1, dash="dot"))
        fig.add_annotation(x=e["date"], y=0.99, yref="paper", text=e["label"], textangle=-90, showarrow=False,
                           xanchor="right", yanchor="top", xshift=-1, font=dict(size=10, color=C["text2"]),
                           bgcolor="rgba(255,255,255,0.8)")


# ----------------------------------------------------------------------------------------- chart 2

def fig_ranked(index: pd.DataFrame, governorate: str | None, currency: str, end_year: int,
               names: dict[str, str], districts: list[str] | None = None) -> go.Figure:
    """Change since Jan 2019 at the latest month <= end of the chosen years, one bar per area, ranked.
    No governorate: one bar per governorate. A governorate: one bar per district in `districts`."""
    col = f"index_{currency.lower()}"
    if governorate:
        pool = index[(index["level"] == "district") & index["geo_key"].isin(districts or [])]
        what = f"districts of {names.get(governorate, governorate)}"
    else:
        pool = index[index["level"] == "governorate"]
        what = "governorates"
    title = f"Change in food basket cost since Jan 2019, {currency}, by {'district' if governorate else 'governorate'}"
    pool = pool[(pool["date"] <= pd.Timestamp(f"{end_year}-12-31"))].dropna(subset=[col])
    if pool.empty:
        return empty(title, f"No basket index for the {what} up to {end_year}.")
    latest = pool.sort_values("date").groupby("geo_key").tail(1)
    latest = latest.assign(change=latest[col] / 100 - 1, name=latest["geo_key"].map(lambda k: area_name(k, names)))
    latest = latest.sort_values("change")
    newest = latest["date"].max()
    subtitle = f"Latest month with prices up to {end_year} (mostly {month(newest)}). Red = dearer than Jan 2019."
    colors = [C["rise"] if v > 0 else C["fall"] for v in latest["change"]]
    fig = go.Figure(go.Bar(
        x=latest["change"], y=latest["name"], orientation="h", marker=dict(color=colors, cornerradius=4),
        text=[f"{v:+.0%}" for v in latest["change"]], textposition="outside", cliponaxis=False,
        customdata=list(zip(latest["date"].dt.strftime("%b %Y"), latest["n_districts"])),
        hovertemplate="%{y}: %{x:+.1%} (%{customdata[0]}, %{customdata[1]} district(s))<extra></extra>"))
    styled(fig, title, subtitle, height=max(260, 70 + 34 * len(latest)))
    fig.update_xaxes(tickformat="+.0%", zeroline=True, zerolinecolor=C["muted"], showgrid=True, gridcolor=C["grid"])
    fig.update_yaxes(showgrid=False)
    fig.update_layout(showlegend=False, bargap=0.35)
    return fig


# ----------------------------------------------------------------------------------------- chart 3 + map

def fig_scatter(aff: pd.DataFrame, analysis_key: str, governorate: str | None, names: dict[str, str]) -> go.Figure:
    a = aff[aff["analysis_key"] == analysis_key]
    both = a.dropna(subset=["basket_rise_pct", "phase3plus_share"])
    period = analysis_label(a)
    title = f"Basket rise vs hunger, {period}"
    if both.empty:
        return empty(title, "No district has both a basket index and an IPC share for this analysis.")
    r = both["basket_rise_pct"].corr(both["phase3plus_share"]) if len(both) > 2 else float("nan")
    subtitle = (f"Did food get dearest where hunger is worst? {len(both)} of {len(a)} districts priced; "
                f"r = {r:.2f}." if not math.isnan(r) else f"{len(both)} districts.")
    chosen = both["governorate_pcode"] == governorate if governorate else pd.Series(True, index=both.index)
    label_rows = set(both.nlargest(3, "phase3plus_share").index) | set(both.nlargest(1, "basket_rise_pct").index) \
        | set(both.nsmallest(1, "basket_rise_pct").index)
    fig = go.Figure()
    for is_chosen, part in both.groupby(chosen):
        fig.add_scatter(
            x=part["basket_rise_pct"], y=part["phase3plus_share"], mode="markers+text",
            name=(names.get(governorate, "") if governorate and is_chosen else "Other districts" if governorate else "District"),
            text=[row.district_name if i in label_rows or (governorate and is_chosen) else "" for i, row in part.iterrows()],
            textposition="top center", textfont=dict(size=10, color=C["text2"]),
            marker=dict(size=11, color=C["basket"] if is_chosen else C["muted"], line=dict(color=C["surface"], width=2)),
            customdata=part[["district_name", "governorate_name", "n_months", "governorate_pcode"]],
            hovertemplate="<b>%{customdata[0]}</b> (%{customdata[1]})<br>Basket since Jan 2019: %{x:+.0%} (USD, "
                          "mean of %{customdata[2]} months)<br>Phase 3+: %{y:.0%}<extra></extra>")
    styled(fig, title, subtitle, height=440)
    fig.update_xaxes(title_text="Basket cost change since Jan 2019 (USD)", tickformat="+.0%", showgrid=True,
                     gridcolor=C["grid"], zeroline=True, zerolinecolor=C["muted"])
    fig.update_yaxes(title_text="People in IPC Phase 3+ (crisis or worse)", tickformat=".0%", rangemode="tozero")
    fig.update_layout(showlegend=bool(governorate), clickmode="event", margin=dict(b=90),
                      legend=dict(y=-0.2))
    return fig


def analysis_label(a: pd.DataFrame) -> str:
    if a.empty:
        return ""
    start = pd.Timestamp(a["period_start"].iloc[0])
    end = pd.Timestamp(a["period_end"].iloc[0])
    return f"{start:%b %Y} - {end:%b %Y}"


REGION_CODE = {"Beirut": "LB1", "Bekaa": "LB2", "Mount Lebanon": "LB3", "Keserwan-Jbeil": "LB3", "El Nabatieh": "LB4",
               "North": "LB5", "South": "LB6", "Akkar": "LB7", "Baalbek-El Hermel": "LB8"}
IPC_COLORS = {"1": "#cdfacd", "2": "#fae61e", "3": "#e67800", "4": "#c80000", "5": "#640000"}   # IPC's own scale
IPC_NAMES = {"1": "1 Minimal", "2": "2 Stressed", "3": "3 Crisis", "4": "4 Emergency", "5": "5 Famine"}


def region_shares(phases: pd.DataFrame) -> pd.DataFrame:
    """Phase 3+ share per region from data.ipc_phases_by_region (counts, BR5/BR6)."""
    if phases.empty:
        return pd.DataFrame(columns=["region", "phase3plus_pop", "pop_analysed", "share", "n_areas"])
    p3 = phases[phases["phase"].isin(["3", "4", "5"])].groupby("region")["population"].sum()
    first = phases.groupby("region")[["pop_analysed", "n_areas"]].first()
    out = first.assign(phase3plus_pop=p3.reindex(first.index).fillna(0)).reset_index()
    return out.assign(share=out["phase3plus_pop"] / out["pop_analysed"].where(out["pop_analysed"] > 0))


def fig_choropleth(phases: pd.DataFrame, geojson: dict, governorate: str | None, period: str = "") -> go.Figure:
    """Governorates shaded by Phase 3+ share. Drawn as filled polygons on lon/lat axes, so it needs no map
    tiles or topojson download (works offline); hover and click work on the fills."""
    from plotly.colors import sample_colorscale
    shares = region_shares(phases).set_index("region")
    title = f"People in IPC Phase 3+ by governorate{', ' + period if period else ''}"
    if shares.empty:
        return empty(title, "No district IPC data for this analysis.", height=440)
    top = max(0.6, float(shares["share"].max()))
    fig = go.Figure()
    for f in geojson["features"]:
        name = f["properties"]["shapeName"]
        rings = f["geometry"]["coordinates"] if f["geometry"]["type"] == "Polygon" else \
            [r for poly in f["geometry"]["coordinates"] for r in poly][:1]
        lon = [p[0] for p in rings[0]]
        lat = [p[1] for p in rings[0]]
        has = name in shares.index and pd.notna(shares.loc[name, "share"])
        share = float(shares.loc[name, "share"]) if has else None
        fill = sample_colorscale(SEQ, [share / top])[0] if has else "#eeeeee"
        chosen = governorate is not None and REGION_CODE.get(name) == governorate
        hover = (f"<b>{name}</b><br>Phase 3+: {share:.0%} ({int(shares.loc[name, 'phase3plus_pop']):,} of "
                 f"{int(shares.loc[name, 'pop_analysed']):,} people, {int(shares.loc[name, 'n_areas'])} area(s))"
                 if has else f"<b>{name}</b><br>No district IPC data in this analysis")
        fig.add_scatter(x=lon, y=lat, mode="lines", fill="toself", fillcolor=fill, hoveron="fills", name=name,
                        line=dict(color=C["text"] if chosen else C["surface"], width=2.5 if chosen else 1),
                        text=hover, hoverinfo="text", showlegend=False,
                        customdata=[[name, REGION_CODE.get(name, "")]] * len(lon))
        if has and name != "Beirut":                       # Beirut is too small for a label: hover it
            fig.add_annotation(x=sum(lon) / len(lon), y=sum(lat) / len(lat), text=f"{share:.0%}", showarrow=False,
                               font=dict(size=11, color=C["surface"] if share / top > 0.55 else C["text"]))
    fig.add_scatter(x=[None], y=[None], mode="markers", showlegend=False, hoverinfo="skip",
                    marker=dict(colorscale=SEQ, cmin=0, cmax=top, color=[0], showscale=True,
                                colorbar=dict(title=dict(text="Phase 3+", side="right"), tickformat=".0%",
                                              thickness=10, len=0.7)))
    styled(fig, title, "Click a governorate to filter. Keserwan-Jbeil = Jbeil + Kesrwane districts.", height=440)
    fig.update_xaxes(visible=False)
    fig.update_yaxes(visible=False, scaleanchor="x", scaleratio=1.2)  # 1 / cos(34 deg): keeps the shape
    fig.update_layout(margin=dict(l=8, r=8, t=76, b=8), clickmode="event", hovermode="closest")
    return fig


def fig_phase_bars(phases: pd.DataFrame, governorate: str | None, period: str = "") -> go.Figure:
    title = f"IPC phases by governorate{', ' + period if period else ''}"
    if phases.empty:
        return empty(title, "No district IPC data for this analysis.", height=360)
    share = phases.assign(pct=phases["population"] / phases["pop_analysed"])
    order = region_shares(phases).sort_values("share")["region"].tolist()
    fig = go.Figure()
    for ph in ["1", "2", "3", "4", "5"]:
        part = share[share["phase"] == ph].set_index("region").reindex(order)
        fig.add_bar(y=order, x=part["pct"], orientation="h", name=IPC_NAMES[ph], marker=dict(color=IPC_COLORS[ph],
                    line=dict(color=C["surface"], width=1)),
                    customdata=part["population"], hovertemplate="%{y}: %{x:.0%} in " + IPC_NAMES[ph] +
                    " (%{customdata:,.0f} people)<extra></extra>")
    totals = region_shares(phases).set_index("region")["share"]
    for region in order:
        fig.add_annotation(x=1.0, y=region, xanchor="left", xshift=6, showarrow=False, text=f"<b>{totals[region]:.0%}</b>",
                           font=dict(size=11, color=C["text"] if REGION_CODE.get(region) == governorate or not governorate
                                     else C["text2"]))
    styled(fig, title, "Share of people analysed in each phase; bold = Phase 3+ (crisis or worse). IPC colours.",
           height=max(320, 120 + 34 * len(order)))
    fig.update_layout(barmode="stack", bargap=0.3, margin=dict(r=56))
    fig.update_xaxes(tickformat=".0%", range=[0, 1], showgrid=True, gridcolor=C["grid"])
    fig.update_yaxes(showgrid=False)
    return fig


def fig_treemap(items: pd.DataFrame, currency: str, end_year: int) -> go.Figure:
    """Price change per item since its first price from Jan 2019, grouped by category.
    Tile area = price multiple (always > 0), colour = % change (blue cheaper, red dearer)."""
    col = f"price_{currency.lower()}_std"
    title = f"Which items rose most? Price change since 2019, {currency}"
    end = pd.Timestamp(f"{end_year}-12-31")
    d = items[(items["date"] >= pd.Timestamp("2019-01-01")) & (items["date"] <= end)].dropna(subset=[col])
    if d.empty:
        return empty(title, "No item prices in this period.", height=440)
    first = d.sort_values("date").groupby("commodity_key").head(1).set_index("commodity_key")
    last = d.sort_values("date").groupby("commodity_key").tail(1).set_index("commodity_key")
    newest = last["date"].max()
    recent = last["date"] >= newest - pd.DateOffset(months=12)       # items WFP still priced in the last year
    t = last[recent].assign(base=first[col], base_date=first["date"])
    t = t.assign(multiple=t[col] / t["base"], change=t[col] / t["base"] - 1)
    dropped = int((~recent).sum())
    lim = max(abs(float(t["change"].clip(-1, 3).min())), float(t["change"].clip(-1, 3).max()), 0.1)
    cats = sorted(t["category"].unique())
    n_extra = len(cats) + 1
    fig = go.Figure(go.Treemap(
        ids=t.index.tolist() + cats + ["all"],
        labels=t["name_std"].tolist() + cats + ["All items"],
        parents=t["category"].tolist() + ["all"] * len(cats) + [""],
        values=t["multiple"].tolist() + [0] * n_extra,
        branchvalues="remainder", maxdepth=3,
        marker=dict(colors=t["change"].clip(-lim, lim).tolist() + [0] * n_extra,
                    colorscale=[[0, C["fall"]], [0.5, "#f2f2f2"], [1, C["rise"]]], cmid=0, cmin=-lim, cmax=lim,
                    line=dict(color=C["surface"], width=2), showscale=False),
        text=[f"{v:+.0%}" if v < 10 else f"x{m:,.0f}" for v, m in zip(t["change"], t["multiple"])] + [""] * n_extra,
        customdata=[[b.strftime("%b %Y"), l.strftime("%b %Y")] for b, l in zip(t["base_date"], t["date"])]
        + [["", ""]] * n_extra,
        texttemplate="<b>%{label}</b><br>%{text}", textfont=dict(family=FONT, size=12),
        hovertemplate="<b>%{label}</b><br>%{text}: %{customdata[0]} to %{customdata[1]}<extra></extra>",
        root_color=C["surface"], pathbar=dict(visible=False)))
    note = f"<br>{dropped} items WFP no longer prices are left out." if dropped else ""
    styled(fig, title, f"First price since Jan 2019 to {month(newest)}. Area = price multiple.{note}", height=440)
    fig.update_layout(margin=dict(l=8, r=8, t=92 if dropped else 76, b=8))
    fig.update_traces(root_color=C["surface"], selector=dict(type="treemap"))
    return fig


def fig_fx_gap(fx: pd.DataFrame, official: pd.DataFrame) -> go.Figure:
    """Market rate (monthly, RTP) vs official rate (yearly, World Bank): same unit, one log axis."""
    title = "Two exchange rates: the official one barely moved"
    if fx.empty:
        return empty(title, "No exchange-rate data.")
    f = fx[fx["date"] >= pd.Timestamp("2019-01-01")]
    o = official[official["year"] >= 2019]
    last = f.iloc[-1]
    off_last = o.iloc[-1] if len(o) else None
    subtitle = (f"LBP per USD, log scale. {month(last['date'])}: market {last['fx_rate']:,.0f}"
                + (f"; official {off_last['official_fx']:,.0f} in {int(off_last['year'])}" if off_last is not None else "")
                + ". The two only met again when the official rate was unified with the market in 2024.")
    fig = go.Figure()
    fig.add_scatter(x=pd.to_datetime(o["year"].astype(str) + "-01-01"), y=o["official_fx"], mode="lines+markers",
                    name="Official rate (World Bank, yearly)", line=dict(color=C["text2"], width=2, shape="hv"),
                    marker=dict(size=8), hovertemplate="%{x|%Y} official: %{y:,.0f} LBP/USD<extra></extra>")
    fig.add_scatter(x=f["date"], y=f["fx_rate"], mode="lines", name="Market rate (RTP, monthly)",
                    line=dict(color=C["fx"], width=2.5), hovertemplate="%{x|%b %Y} market: %{y:,.0f} LBP/USD<extra></extra>")
    styled(fig, title, subtitle, height=400)
    fig.update_yaxes(type="log", title_text="LBP per USD", tickvals=[1000, 2000, 5000, 10000, 20000, 50000, 100000],
                     tickformat=",")
    fig.update_layout(hovermode="x unified")
    return fig


def fig_price_gap(index: pd.DataFrame, official: pd.DataFrame) -> go.Figure:
    """National basket in USD converted at the market rate vs at the official rate, both Jan 2019 = 100.

    At the official rate: index_lbp x official(2019) / official(year). This is how WFP's own `usdprice`
    column converts until 2023 (data test T9), and why the project converts at the market rate (D5)."""
    title = "The same basket in USD: market rate vs official rate"
    nat = index[(index["geo_key"] == NATIONAL)].dropna(subset=["index_lbp", "index_usd"])
    off = official.set_index("year")["official_fx"]
    if nat.empty or 2019 not in off.index:
        return empty(title, "Not enough data.")
    nat = nat[nat["date"] >= pd.Timestamp("2019-01-01")]
    nat = nat.assign(at_official=nat["index_lbp"] * off[2019] / nat["date"].dt.year.map(off))
    ratio = nat["at_official"] / nat["index_usd"]
    peak, peak_row = ratio.max(), nat.loc[ratio.idxmax()]
    subtitle = (f"Index, Jan 2019 = 100, log scale. At the official rate the basket looks up to {peak:,.0f} times dearer "
                f"in dollars than it was ({month(peak_row['date'])}). WFP's own USD prices used the official rate until 2023.")
    fig = go.Figure()
    fig.add_scatter(x=nat["date"], y=nat["at_official"], mode="lines", name="At the official rate",
                    line=dict(color=C["text2"], width=2, dash="dash"),
                    hovertemplate="%{x|%b %Y} at official rate: %{y:,.0f}<extra></extra>")
    fig.add_scatter(x=nat["date"], y=nat["index_usd"].where(nat["at_official"].notna()), mode="lines", showlegend=False,
                    line=dict(width=0), fill="tonexty", fillcolor="rgba(236,70,71,0.08)", hoverinfo="skip")
    fig.add_scatter(x=nat["date"], y=nat["index_usd"], mode="lines", name="At the market rate (used here)",
                    line=dict(color=C["basket"], width=2.5),
                    hovertemplate="%{x|%b %Y} at market rate: %{y:,.0f}<extra></extra>")
    fig.add_hline(y=100, line=dict(color=C["muted"], width=1, dash="dot"))
    styled(fig, title, subtitle, height=420)
    fig.update_yaxes(type="log", title_text="Index (log scale)", tickvals=[50, 100, 200, 500, 1000, 2000, 5000],
                     tickformat=",")
    fig.update_layout(hovermode="x unified")
    return fig


# ----------------------------------------------------------------------------------------- chart 4

def fig_national(shares: pd.DataFrame, index: pd.DataFrame) -> go.Figure:
    nat = shares[shares["geo_key"] == NATIONAL].sort_values("period_start")
    basket = index[index["geo_key"] == NATIONAL]
    title = "Lebanon: food insecurity and food basket cost"
    if nat.empty:
        return empty(title, "No national IPC data.")
    fig = make_subplots(rows=2, cols=1, shared_xaxes=True, vertical_spacing=0.12, row_heights=[0.55, 0.45],
                        subplot_titles=("People in IPC Phase 3+ (each line spans the analysis period)",
                                        "Food basket index, USD (Jan 2019 = 100)"))
    for kind, dash_style, show in [("current", "solid", True), ("first projection", "dash", True),
                                   ("second projection", "dot", True)]:
        part = nat[nat["ipc_type"] == kind]
        if part.empty:
            continue
        xs, ys, cd = [], [], []
        for _, r in part.iterrows():
            xs += [r["period_start"], r["period_end"], None]
            ys += [r["phase3plus_share"], r["phase3plus_share"], None]
            cd += [[r["period_start"].strftime("%b %Y"), r["period_end"].strftime("%b %Y"), r["phase3plus_pop"]]] * 2 + [[None] * 3]
        fig.add_scatter(x=xs, y=ys, mode="lines", name="Analysis (observed)" if kind == "current" else f"{kind.capitalize()}",
                        line=dict(color=C["basket"], width=4 if kind == "current" else 2.5, dash=dash_style),
                        customdata=cd, connectgaps=False,
                        hovertemplate="%{customdata[0]} - %{customdata[1]}: %{y:.0%} (%{customdata[2]:,.0f} people)<extra></extra>",
                        row=1, col=1)
    fig.add_scatter(x=basket["date"], y=basket["index_usd"], mode="lines", name="Food basket (USD)", showlegend=False,
                    line=dict(color=C["basket"], width=2), customdata=basket["n_districts"],
                    hovertemplate="%{x|%b %Y}: %{y:,.0f} (%{customdata} districts)<extra></extra>", row=2, col=1)
    fig.add_hline(y=100, line=dict(color=C["muted"], width=1, dash="dot"), row=2, col=1)
    latest = nat[nat["ipc_type"] == "current"].iloc[-1]
    subtitle = (f"Latest observed analysis ({latest['period_start']:%b %Y}): {latest['phase3plus_share']:.0%} of people "
                f"analysed in crisis or worse. Dashed = IPC projection, not an observation.")
    styled(fig, title, subtitle, height=560)
    fig.update_layout(margin=dict(t=110))
    fig.update_yaxes(tickformat=".0%", rangemode="tozero", row=1, col=1)
    fig.update_xaxes(range=["2019-01-01", (nat["period_end"].max() + pd.DateOffset(months=1)).strftime("%Y-%m-%d")])
    for a in fig.layout.annotations:
        a.update(font=dict(size=12, color=C["text2"]), x=0, xanchor="left", yshift=6)
    return fig


# ----------------------------------------------------------------------------------------- health

def fig_quarantine(counts: pd.DataFrame) -> go.Figure:
    title = "Quarantined rows by data test"
    if counts.empty:
        return empty(title, "Nothing in quarantine.", height=300)
    c = counts.assign(label=counts["source"] + " " + counts["test_id"]).sort_values("n_rows")
    fig = go.Figure(go.Bar(x=c["n_rows"], y=c["label"], orientation="h", marker=dict(color=C["basket"], cornerradius=4),
                           text=c["n_rows"], textposition="outside", cliponaxis=False, customdata=c["example_reason"],
                           hovertemplate="%{y}: %{x} rows<br>e.g. %{customdata}<extra></extra>"))
    styled(fig, title, "Rows held back with a reason; nothing is deleted. Hover for an example reason.",
           height=max(260, 90 + 36 * len(c)))
    fig.update_layout(showlegend=False)
    return fig


# ----------------------------------------------------------------------------------------- layout

def stat(label: str, value: str, note: str) -> html.Div:
    return html.Div([html.Div(label, className="stat-label"), html.Div(value, className="stat-value"),
                     html.Div(note, className="stat-note")], className="stat")


def card(*children) -> html.Div:
    return html.Div(list(children), className="card")


CSS = """
body { margin:0; background:#f5f5f4; font-family:%s; color:%s; }
.page { max-width:1240px; margin:0 auto; padding:24px; }
h1 { font-size:22px; margin:0 0 4px 0; } .lead { color:%s; margin:0 0 16px 0; font-size:14px; }
.stats { display:grid; grid-template-columns:repeat(4, 1fr); gap:12px; margin-bottom:16px; }
.stat { background:#fff; border-radius:10px; padding:14px 16px; border:1px solid #e7e7e7; }
.stat-label { font-size:12px; color:%s; } .stat-value { font-size:26px; font-weight:600; margin:2px 0; }
.stat-note { font-size:12px; color:%s; }
.filters { display:grid; grid-template-columns:1.1fr 1.1fr 0.7fr 1.6fr 1.8fr; gap:12px; align-items:end;
           background:#fff; border:1px solid #e7e7e7; border-radius:10px; padding:12px 16px; margin-bottom:16px; }
.filters label { font-size:12px; color:%s; display:block; margin-bottom:4px; }
.card { background:#fff; border:1px solid #e7e7e7; border-radius:10px; padding:8px; margin-bottom:16px; }
.row2 { display:grid; grid-template-columns:1fr 1fr; gap:16px; } .row2 > .card { margin-bottom:16px; }
.picker { display:flex; gap:12px; align-items:center; margin:0 0 8px 8px; font-size:13px; color:%s; }
.bar { background:#fff; border:1px solid #e7e7e7; border-radius:10px; padding:8px 12px; margin:0 0 16px 0; }
.note { font-size:12px; color:%s; margin:4px 8px; }
.top { display:flex; justify-content:space-between; align-items:flex-start; gap:16px; }
.nav-link { font-size:13px; color:#2f6fb5; background:#fff; border:1px solid #d7dde5; border-radius:8px;
            padding:6px 12px; text-decoration:none; white-space:nowrap; margin-top:2px; }
""" % (FONT, C["text"], C["text2"], C["text2"], C["text2"], C["text2"], C["text2"], C["text2"])


def build_layout():
    if not data.available():
        return html.Div([header("Lebanon food prices and hunger", "", engineering=False),
                         html.P(["No warehouse yet. Start a full run on the ",
                                 dcc.Link("Pipeline", href=ENGINEERING_PATH),
                                 " page, or run `python run_pipeline.py --full` in a terminal."], className="lead")],
                        className="page")
    geo = data.areas()
    govs = geo[geo["level"] == "governorate"].sort_values("governorate_name")
    items = data.commodities()
    index = data.basket_index()
    shares = data.ipc_share()
    aff = data.affordability()
    runs = data.run_log()
    nat = index[index["geo_key"] == NATIONAL].dropna(subset=["index_usd"])
    nat_ipc = shares[(shares["geo_key"] == NATIONAL) & (shares["ipc_type"] == "current")]
    analyses = (aff[["analysis_key", "period_start"]].drop_duplicates().sort_values("period_start"))
    analysis_options = [{"label": f"{r.period_start:%b %Y}", "value": r.analysis_key} for r in analyses.itertuples()]
    default_analysis = "2022-09-01|current" if "2022-09-01|current" in set(analyses["analysis_key"]) else \
        (analyses["analysis_key"].iloc[0] if len(analyses) else None)
    first_year = 2012
    last_year = int(index["date"].dt.year.max()) if len(index) else 2026
    ok_runs = runs[runs["status"] == "success"]

    stats = html.Div([
        stat("Food basket in LBP", f"x{nat['index_lbp'].iloc[-1] / 100:,.0f}" if len(nat) else "-",
             f"vs Jan 2019, {month(nat['date'].iloc[-1])}" if len(nat) else ""),
        stat("Food basket in USD", f"{nat['index_usd'].iloc[-1] / 100 - 1:+.0%}" if len(nat) else "-",
             f"vs Jan 2019, {month(nat['date'].iloc[-1])}" if len(nat) else ""),
        stat("People in IPC Phase 3+", f"{nat_ipc['phase3plus_share'].iloc[-1]:.0%}" if len(nat_ipc) else "-",
             f"analysis from {nat_ipc['period_start'].iloc[-1]:%b %Y}" if len(nat_ipc) else ""),
        stat("Data last refreshed", f"{pd.Timestamp(ok_runs['ended_at'].iloc[0]):%d %b %Y}" if len(ok_runs) else "-",
             "latest successful pipeline run (UTC)" if len(ok_runs) else "no successful run yet"),
    ], className="stats")

    filters = html.Div([
        html.Div([html.Label("Governorate"), dcc.Dropdown(
            id="governorate", placeholder="All of Lebanon",
            options=[{"label": r.governorate_name, "value": r.geo_key} for r in govs.itertuples()])]),
        html.Div([html.Label("District"), dcc.Dropdown(id="district", placeholder="All districts")]),
        html.Div([html.Label("Currency"), dcc.RadioItems(id="currency", value="LBP", inline=True,
                                                         options=["LBP", "USD"], inputStyle={"marginRight": "4px"},
                                                         labelStyle={"marginRight": "12px"})]),
        html.Div([html.Label("Years"), dcc.RangeSlider(
            id="years", min=first_year, max=last_year, step=1, value=[2019, last_year],
            marks={y: str(y) if y % 2 == 0 or y == last_year else "" for y in range(first_year, last_year + 1)})]),
        html.Div([html.Label(f"Compare items (max {MAX_ITEMS})"), dcc.Dropdown(
            id="items", multi=True, placeholder="e.g. Pita bread",
            options=[{"label": r.name_std, "value": r.commodity_key} for r in items.itertuples()])]),
    ], className="filters")

    prices_tab = html.Div([
        stats, filters,
        card(dcc.Graph(id="trend", config={"displaylogo": False})),
        html.Div([card(dcc.Graph(id="ranked", config={"displaylogo": False})),
                  card(dcc.Graph(id="treemap", config={"displaylogo": False}))], className="row2"),
        html.Div([html.Span("IPC analysis for the three charts below"),
                  dcc.Dropdown(id="analysis", options=analysis_options, value=default_analysis, clearable=False,
                               style={"width": "180px"})], className="picker bar"),
        html.Div([card(dcc.Graph(id="scatter", config={"displaylogo": False})),
                  card(dcc.Graph(id="map", config={"displaylogo": False}))], className="row2"),
        card(dcc.Graph(id="phases", config={"displaylogo": False})),
        card(dcc.Graph(id="national", figure=fig_national(shares, index), config={"displaylogo": False})),
        html.P("Sources: WFP food prices and RTP exchange rates (HDX), IPC via HDX HAPI, World Bank CPI. "
               "Basket: chain-linked equal-weight index (docs/plan.md, D2). District IPC data ends with the Apr 2025 "
               "analysis; later analyses are national only.", className="note"),
    ])

    official = data.official_fx()
    currency_tab = html.Div([
        html.P("Lebanon had two exchange rates from late 2019 until 2024. This project converts every LBP price at the "
               "market rate of its month (decision D5). WFP's own USD prices used the official rate until 2023, which "
               "the data test T9 detects.", className="lead"),
        card(dcc.Graph(id="fx-gap", figure=fig_fx_gap(data.fx_index(), official), config={"displaylogo": False})),
        card(dcc.Graph(id="price-gap", figure=fig_price_gap(index, official), config={"displaylogo": False})),
    ])

    return html.Div([
        header("Lebanon: food prices and hunger since 2019",
               "How much more does a basic food basket cost in each district, in LBP and USD, and is food "
               "least affordable where people are most food insecure?", engineering=False),
        dcc.Tabs([dcc.Tab(label="Prices and hunger", children=prices_tab),
                  dcc.Tab(label="Currency", children=currency_tab)]),
    ], className="page")


ENGINEERING_PATH = "/engineering"


def header(title: str, lead: str, engineering: bool) -> html.Div:
    """Page title with the link to the other page (results <-> data engineering)."""
    link = dcc.Link("Dashboard", href="/", className="nav-link") if engineering else \
        dcc.Link("Pipeline", href=ENGINEERING_PATH, className="nav-link",
                 title="Pipeline monitor, run log and data quality")
    return html.Div([html.Div([html.H1(title), html.P(lead, className="lead") if lead else None]), link],
                    className="top")


def health_tab() -> html.Div:
    """Last runs and quarantined rows (moved here from the results page)."""
    runs = data.run_log()
    return html.Div([
        card(html.Div("Last runs", className="picker"), dash_table.DataTable(
            data=[{**r, "started_at": f"{pd.Timestamp(r['started_at']):%Y-%m-%d %H:%M}",
                   "ended_at": "" if pd.isna(r["ended_at"]) else f"{pd.Timestamp(r['ended_at']):%H:%M:%S}"}
                  for r in runs.to_dict("records")],
            columns=[{"name": c.replace("_", " "), "id": c} for c in
                     ["run_id", "status", "full_run", "started_at", "ended_at", "rows_extracted", "rows_loaded",
                      "rows_quarantined", "error"]],
            style_cell={"fontFamily": FONT, "fontSize": 12, "padding": "6px", "textAlign": "left",
                        "maxWidth": 320, "overflow": "hidden", "textOverflow": "ellipsis"},
            style_header={"fontWeight": 600, "backgroundColor": "#fafafa"},
            style_data_conditional=[{"if": {"filter_query": "{status} = failed"}, "color": "#c62828"}],
            page_size=10)),
        card(dcc.Graph(figure=fig_quarantine(data.quarantine_counts()), config={"displaylogo": False})),
    ])



def build_engineering() -> html.Div:
    """The /engineering page: how the data gets into the dashboard, kept apart from the results."""
    health = health_tab() if data.available() else html.P("No warehouse yet: start a full run on the Pipeline tab.",
                                                           className="lead")
    return html.Div([
        header("Data engineering",
               "How the data behind the dashboard is extracted, tested and loaded: live runs, run history and "
               "data quality.", engineering=True),
        dcc.Tabs([dcc.Tab(label="Pipeline", children=monitor.layout()),
                  dcc.Tab(label="Alerts & checks", children=html.Div([
                      html.Div([html.Div(quality_ui.alerts_panel(), className="card"),
                                html.Div(quality_ui.tests_panel(), className="card")], className="row2 mon-row")])),
                  dcc.Tab(label="Failure drills", children=drills_ui.layout()),
                  dcc.Tab(label="Health", children=health)]),
    ], className="page")


def page_for(pathname: str | None) -> html.Div:
    """Which page a URL shows: /engineering, anything else the results dashboard."""
    if (pathname or "/").rstrip("/") == ENGINEERING_PATH:
        return html.Div([dcc.Interval(id="alert-tick", interval=quality_ui.ALERT_TICK_MS),
                         html.Div(quality_ui.alert_bar(engineering=True), id="alert-bar"), build_engineering()])
    return html.Div([quality_ui.alert_bar(engineering=False), build_layout()])


# ----------------------------------------------------------------------------------------- app + callbacks

app = dash.Dash(__name__, title="Lebanon food prices and hunger",
                suppress_callback_exceptions=True)   # each page holds only its own components
app.index_string = app.index_string.replace("</head>", f"<style>{CSS}{monitor.CSS}{quality_ui.CSS}{drills_ui.CSS}</style></head>")
app.layout = html.Div([dcc.Location(id="url"), html.Div(id="page")])
monitor.register(app)
quality_ui.register(app)
drills_ui.register(app)


@app.callback(Output("page", "children"), Input("url", "pathname"))
def show_page(pathname):
    """Rendered on every visit, so data is re-read each time a page is opened."""
    return page_for(pathname)


def _names() -> dict[str, str]:
    geo = data.areas()
    return {r.geo_key: (r.district_name if r.level == "district" else r.governorate_name) for r in geo.itertuples()}


def _districts_of(governorate: str | None) -> list[str]:
    geo = data.areas()
    return geo.loc[(geo["level"] == "district") & (geo["governorate_pcode"] == governorate), "geo_key"].tolist()


@app.callback(Output("district", "options"), Output("district", "value"), Input("governorate", "value"))
def district_options(governorate):
    geo = data.areas()
    d = geo[(geo["level"] == "district") & ((geo["governorate_pcode"] == governorate) if governorate else True)]
    return [{"label": r.district_name, "value": r.geo_key} for r in d.itertuples()], None


@app.callback(Output("trend", "figure"),
              Input("governorate", "value"), Input("district", "value"), Input("currency", "value"),
              Input("years", "value"), Input("items", "value"))
def update_trend(governorate, district, currency, years, items):
    names = _names()
    geo_key = district or governorate or NATIONAL
    items = (items or [])[:MAX_ITEMS]
    item_names = data.commodities().set_index("commodity_key")["name_std"].to_dict()
    area = [district] if district else [governorate] if governorate else []
    return fig_trend(data.basket_index(), geo_key, currency, tuple(years), names, fx=data.fx_index(),
                     cpi=data.cpi_index(), items=data.item_prices(area, items), item_names=item_names,
                     events=data.crisis_events())


@app.callback(Output("ranked", "figure"),
              Input("governorate", "value"), Input("currency", "value"), Input("years", "value"))
def update_ranked(governorate, currency, years):
    names = _names()
    return fig_ranked(data.basket_index(), governorate, currency, int(years[1]), names, _districts_of(governorate))


@app.callback(Output("treemap", "figure"), Input("currency", "value"), Input("years", "value"))
def update_treemap(currency, years):
    return fig_treemap(data.item_prices_national(), currency, int(years[1]))


@app.callback(Output("scatter", "figure"), Output("map", "figure"), Output("phases", "figure"),
              Input("analysis", "value"), Input("governorate", "value"))
def update_scatter(analysis_key, governorate):
    names = _names()
    aff = data.affordability()
    phases = data.ipc_phases_by_region(analysis_key)
    period = analysis_label(aff[aff["analysis_key"] == analysis_key])
    return (fig_scatter(aff, analysis_key, governorate, names), fig_choropleth(phases, data.boundaries(), governorate, period),
            fig_phase_bars(phases, governorate, period))


@app.callback(Output("governorate", "value"),
              Input("scatter", "clickData"), Input("map", "clickData"), State("governorate", "value"),
              prevent_initial_call=True)
def click_to_filter(scatter_click, map_click, current):
    """Clicking a district on the scatter or the map selects its governorate; clicking it again clears it."""
    return governorate_from_click(scatter_click if ctx.triggered_id == "scatter" else map_click, current)


def governorate_from_click(click: dict | None, current: str | None) -> str | None:
    """The governorate P-code carried in a clicked point's customdata; the same one again clears the filter."""
    if not click or not click.get("points"):
        return current
    custom = click["points"][0].get("customdata") or []
    governorate = next((v for v in custom if isinstance(v, str) and v.startswith("LB") and len(v) == 3), None)
    if governorate is None:
        return current
    return None if governorate == current else governorate


if __name__ == "__main__":
    app.run(debug=False, port=8050)
