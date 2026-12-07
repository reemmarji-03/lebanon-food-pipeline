"""Staging model for IPC rows from HAPI: one row per area, analysis and phase.

Source: the latest HAPI pull (every page of it), data/raw/hapi_ipc/...

- Area: national rows (admin_level 0) are area 'LBN'; district rows use admin2 code and name.
  Mapped to geo_key through seeds/map_ipc_area.csv on the code, except the placeholder code
  'LBN-XXX-XXX', which several merged areas share: those join on **(code, name)** (D11, D12).
- map_action: include, quarantine (merged areas spanning two governorates, 'Group 1-7') or
  unmapped (area missing from the seed; T15 stops the run if one reaches the fact).
- Analysis: analysis_key = '<period_start>|<ipc_type>', date_key = month of period start (D10: only
  'current' is used in analysis; projections are kept).
- population_analysed = the area's 'all' row for the same analysis (needed by BR5 and T13).
- Duplicate keys (area, period start, type, phase) are left in place for T14 to quarantine;
  `is_duplicate` marks them.

Columns: natural_key, area_code, area_name, admin_level, geo_key, geo_level, governorate_pcode,
map_action, map_reason, analysis_key, resource_hdx_id, period_start, period_end, ipc_type, date_key,
ipc_phase, population_in_phase, population_analysed, fraction_in_phase, is_duplicate
"""

from __future__ import annotations

import json
import logging

import pandas as pd

from src.load import load
from src.transform import raw

SOURCE, STEM = "hapi_ipc", "LBN_food_security"
TABLE = "stg_ipc"
PLACEHOLDER_CODE = "LBN-XXX-XXX"
NATIONAL = "LBN"

log = logging.getLogger(__name__)


def transform(rows: list[dict], seeds_dir=None) -> pd.DataFrame:
    cols = ["location_code", "admin1_code", "admin2_code", "admin2_name", "admin_level", "resource_hdx_id",
            "ipc_phase", "ipc_type", "population_in_phase", "population_fraction_in_phase",
            "reference_period_start", "reference_period_end"]
    if rows:                    # reindex below would silently turn a renamed field into empty values
        raw.require_columns(set().union(*(r.keys() for r in rows)), cols, "HAPI IPC")
    df = pd.DataFrame(rows).reindex(columns=cols)
    df["admin_level"] = pd.to_numeric(df["admin_level"], errors="coerce").astype("Int64")
    national = df["admin_level"] == 0
    df["area_code"] = df["admin2_code"].where(~national, NATIONAL)
    df["area_name"] = df["admin2_name"].where(~national, "").fillna("")

    areas = load.read_seed("map_ipc_area.csv", seeds_dir).rename(columns={
        "ipc_area_code": "area_code", "ipc_area_name": "area_name", "level": "geo_level",
        "action": "map_action", "reason": "map_reason"})
    by_code = areas[areas["area_code"] != PLACEHOLDER_CODE].drop(columns="area_name")
    by_name = areas[areas["area_code"] == PLACEHOLDER_CODE]
    placeholder = df["area_code"] == PLACEHOLDER_CODE
    a = df[~placeholder].merge(by_code, on="area_code", how="left")
    b = df[placeholder].merge(by_name, on=["area_code", "area_name"], how="left")
    df = pd.concat([a, b], ignore_index=True)
    df["map_action"] = df["map_action"].fillna("unmapped")
    for c in ["geo_key", "geo_level", "governorate_pcode", "map_reason"]:
        df[c] = df[c].replace("", None)

    df["period_start"] = pd.to_datetime(df["reference_period_start"], errors="coerce").dt.normalize()
    df["period_end"] = pd.to_datetime(df["reference_period_end"], errors="coerce").dt.normalize()
    df["ipc_phase"] = df["ipc_phase"].astype("string").str.strip()
    df["ipc_type"] = df["ipc_type"].astype("string").str.strip().str.lower()
    df["analysis_key"] = df["period_start"].dt.strftime("%Y-%m-%d") + "|" + df["ipc_type"]
    ps = df["period_start"]
    df["date_key"] = (ps.dt.year * 100 + ps.dt.month).where(ps.notna()).astype("Int64")
    df["population_in_phase"] = pd.to_numeric(df["population_in_phase"], errors="coerce").astype("Int64")
    df["fraction_in_phase"] = pd.to_numeric(df["population_fraction_in_phase"], errors="coerce")

    area_key = ["analysis_key", "area_code", "area_name"]
    totals = (df[df["ipc_phase"] == "all"].groupby(area_key)["population_in_phase"].max()
              .rename("population_analysed").reset_index())
    df = df.merge(totals, on=area_key, how="left")

    df["natural_key"] = df["area_code"] + "|" + df["area_name"] + "|" + df["analysis_key"] + "|" + df["ipc_phase"]
    df["is_duplicate"] = df.duplicated("natural_key", keep=False)

    out = df[["natural_key", "area_code", "area_name", "admin_level", "geo_key", "geo_level",
              "governorate_pcode", "map_action", "map_reason", "analysis_key", "resource_hdx_id",
              "period_start", "period_end", "ipc_type", "date_key", "ipc_phase", "population_in_phase",
              "population_analysed", "fraction_in_phase", "is_duplicate"]]
    out = out.sort_values(["period_start", "ipc_type", "area_code", "area_name", "ipc_phase"]).reset_index(drop=True)
    out["period_start"] = out["period_start"].dt.date
    out["period_end"] = out["period_end"].dt.date
    return out


def build(con, manifest=None, root=None, seeds_dir=None) -> int:
    rows = []
    for path in raw.latest_batch(SOURCE, STEM, manifest, root):
        rows += json.loads(path.read_text(encoding="utf-8"))["data"]
    out = transform(rows, seeds_dir)
    counts = out["map_action"].value_counts().to_dict()
    log.info("%s: %d raw rows -> %d staged %s, %d duplicate keys",
             TABLE, len(rows), len(out), counts, int(out["is_duplicate"].sum()))
    return raw.write_staging(con, TABLE, out)
