"""Data tests T1-T15, run on every pipeline run (docs/plan.md, section 6).

Each test has a severity:
- stop        halt the run before loading
- quarantine  move failing rows to the quarantine table with a reason, continue
- warn        log and continue

Two entry points:

run_all(con, run_id)   after staging. Runs T2-T4, T6-T14 and the staging half of T15 on stg_wfp,
                       stg_ipc and the manifest; writes quarantine; builds valid_wfp and valid_ipc
                       (the staged rows that passed, which loading reads); returns the results, whether
                       to stop, and the row accounting: rows in = rows passed + rows quarantined.
check_facts(con, ...)  before facts are written. T1 (unique price key), T5 and T15 (every key exists
                       in its dimension), all severity stop. Pass the candidate tables the loader built.

Decisions recorded here (see docs/STATUS.md):
- T3 also quarantines WFP's non-observed rows (priceflag 'aggregate', D6), so they are counted, not lost.
- T4 is a band, not only a ceiling: outside 0.25x-10x the commodity's median for that month (all markets).
  Profiling found prices of 21.66 LBP/kg for chicken (about 0.2 % of the median): a floor is needed too.
- T6 (warn) reports unmapped commodities, units and markets, and quarantines those rows (they cannot load).
- T9 compares with WFP's usdprice only in months where the official rate is within 5 % of the market rate;
  elsewhere WFP's dollar price uses the official rate and is not comparable (docs/STATUS.md).
- T15 has two halves: IPC areas the seed marks 'quarantine' (merged across governorates, Group 1-7) are
  quarantined here; an area missing from the seed ('unmapped') or a fact row without its dimension stops.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass

import pandas as pd

from src.load import load
from src.quality import quarantine
from src.transform import raw

log = logging.getLogger(__name__)

STOP, QUARANTINE, WARN = "stop", "quarantine", "warn"

ACCEPTED_PRICETYPE = {"Retail"}
ACCEPTED_PRICEFLAG = {"actual"}
ACCEPTED_CURRENCY = {"LBP"}
ACCEPTED_PHASES = {"1", "2", "3", "4", "5", "3+", "all"}
ACCEPTED_IPC_TYPES = {"current", "first projection", "second projection"}
MAPPING_REASONS = {"unmapped_commodity", "unknown_unit", "unmapped_market"}

PRICE_BAND = (0.25, 10.0)       # T4: allowed range around the commodity-month median
VOLUME_DROP = 0.01              # T7: allowed drop in extracted rows between two full pulls
USD_TOLERANCE = 0.10            # T9
RATES_AGREE = 0.05              # T9: official rate within 5 % of the market rate
JUMP_RATIO = 4.0                # T10: a rise above 300 % = more than 4x the previous month
FRACTION_TOLERANCE = 0.03       # T12
PHASE3_TOLERANCE = 0.01         # T13: Phase 3+ vs 3 + 4 + 5, share of population analysed


@dataclass
class Result:
    test_id: str
    severity: str
    table: str
    failed: int
    detail: str = ""

    @property
    def passed(self) -> bool:
        return self.failed == 0

    def __str__(self) -> str:
        state = "pass" if self.passed else f"{self.failed} failed"
        return f"{self.test_id:<4} {self.severity:<10} {self.table:<20} {state}{': ' + self.detail if self.detail else ''}"


# --------------------------------------------------------------------------------------- WFP prices

def t2_not_null(wfp: pd.DataFrame) -> tuple[pd.Series, pd.Series]:
    cols = {"date_key": "date", "price_raw": "price", "commodity_wfp": "commodity", "market_id": "market"}
    missing = pd.DataFrame({name: wfp[col].isna() for col, name in cols.items()})
    mask = missing.any(axis=1)
    reason = missing.apply(lambda r: "missing " + ", ".join(c for c in r.index if r[c]), axis=1) \
        if mask.any() else pd.Series("", index=wfp.index)
    return mask, reason


def t3_accepted_values(wfp: pd.DataFrame) -> tuple[pd.Series, pd.Series]:
    mask = (~wfp["pricetype"].isin(ACCEPTED_PRICETYPE) | ~wfp["priceflag"].isin(ACCEPTED_PRICEFLAG)
            | ~wfp["currency"].isin(ACCEPTED_CURRENCY))
    reason = ("pricetype=" + wfp["pricetype"].astype(str) + ", priceflag=" + wfp["priceflag"].astype(str)
              + ", currency=" + wfp["currency"].astype(str) + "; only Retail/actual/LBP rows are observed prices (D6)")
    return mask, reason


def t6_mapping(wfp: pd.DataFrame) -> tuple[pd.Series, pd.Series]:
    mask = wfp["exclude_reason"].isin(MAPPING_REASONS)
    reason = (wfp["exclude_reason"].astype(str) + ": commodity '" + wfp["commodity_wfp"].astype(str)
              + "', unit '" + wfp["unit_raw"].astype(str) + "', market " + wfp["market_id"].astype(str))
    return mask, reason


def t4_price_band(wfp: pd.DataFrame, eligible: pd.Series) -> tuple[pd.Series, pd.Series]:
    """Price per std unit must be > 0 and within PRICE_BAND x the commodity's median that month."""
    p = wfp["price_lbp_std"].where(eligible)
    median = p.groupby([wfp["commodity_key"], wfp["date_key"]]).transform("median")
    ratio = p / median
    low, high = PRICE_BAND
    mask = eligible & p.notna() & ((p <= 0) | (ratio < low) | (ratio > high))
    reason = ("price " + p.round(2).astype(str) + " LBP per " + wfp["std_unit"].astype(str) + " is "
              + ratio.round(3).astype(str) + "x the median for " + wfp["commodity_key"].astype(str)
              + " in " + wfp["date_key"].astype(str) + f" (allowed {low}x to {high}x)")
    not_positive = "price " + p.round(2).astype(str) + " LBP per " + wfp["std_unit"].astype(str) + " is not positive"
    reason = reason.where(~(p <= 0).fillna(False), not_positive)
    return mask, reason


def t8_fx_rate(wfp: pd.DataFrame, eligible: pd.Series) -> tuple[pd.Series, pd.Series]:
    mask = eligible & wfp["price_lbp_std"].notna() & wfp["fx_rate"].isna()
    reason = "no RTP market rate for month " + wfp["date_key"].astype(str) + " (BR2)"
    return mask, reason


def t9_usd_crosscheck(wfp: pd.DataFrame, valid: pd.Series, worldbank: pd.DataFrame) -> Result:
    official = worldbank.set_index("year")["official_fx"]
    year = wfp["date_key"] // 100
    rates_agree = ((wfp["fx_rate"] / year.map(official) - 1).abs() <= RATES_AGREE).fillna(False)
    wfp_usd_std = wfp["usdprice_wfp"] / wfp["quantity_std"]
    comparable = valid & rates_agree & wfp_usd_std.gt(0) & wfp["price_usd_std"].notna()
    off = comparable & ((wfp["price_usd_std"] / wfp_usd_std - 1).abs() > USD_TOLERANCE)
    skipped = int((valid & ~rates_agree).sum())
    return Result("T9", WARN, "stg_wfp", int(off.sum()),
                  f"{int(comparable.sum())} rows compared, {skipped} skipped where WFP used the official rate")


def t10_jumps(wfp: pd.DataFrame, valid: pd.Series) -> Result:
    v = wfp.loc[valid, ["geo_key", "commodity_key", "date_key", "price_lbp_std"]].dropna()
    v = v.assign(month=pd.PeriodIndex([f"{d // 100}-{d % 100:02d}" for d in v["date_key"]], freq="M"))
    v = v.sort_values(["geo_key", "commodity_key", "month"])
    g = v.groupby(["geo_key", "commodity_key"])
    prev_price, prev_month = g["price_lbp_std"].shift(), g["month"].shift()
    consecutive = (v["month"] - 1) == prev_month
    jumps = v[consecutive & (v["price_lbp_std"] / prev_price > JUMP_RATIO)]
    example = ""
    if len(jumps):
        r = jumps.iloc[0]
        example = f"e.g. {r['commodity_key']} in {r['geo_key']} {r['date_key']}"
    return Result("T10", WARN, "stg_wfp", len(jumps), example)


# --------------------------------------------------------------------------------------- IPC

def t11_accepted_values(ipc: pd.DataFrame) -> tuple[pd.Series, pd.Series]:
    mask = ~ipc["ipc_phase"].isin(ACCEPTED_PHASES) | ~ipc["ipc_type"].isin(ACCEPTED_IPC_TYPES)
    reason = "ipc_phase=" + ipc["ipc_phase"].astype(str) + ", ipc_type=" + ipc["ipc_type"].astype(str)
    return mask, reason


def t13_population(ipc: pd.DataFrame) -> tuple[pd.Series, pd.Series]:
    over = ipc["population_in_phase"].gt(ipc["population_analysed"]).fillna(False)
    area = ["analysis_key", "area_code", "area_name"]
    s345 = (ipc["population_in_phase"].where(ipc["ipc_phase"].isin(["3", "4", "5"]))
            .groupby([ipc[c] for c in area]).transform("sum"))
    tol = (ipc["population_analysed"] * PHASE3_TOLERANCE).clip(lower=1)
    bad_3plus = (ipc["ipc_phase"] == "3+") & ((ipc["population_in_phase"] - s345).abs() > tol).fillna(False)
    reason = pd.Series("", index=ipc.index)
    reason[over] = "population in phase " + ipc["population_in_phase"].astype(str) + " > analysed " \
        + ipc["population_analysed"].astype(str)
    reason[bad_3plus] = "Phase 3+ " + ipc["population_in_phase"].astype(str) + " != phases 3+4+5 " \
        + s345.astype(str)
    return over | bad_3plus, reason


def t12_fractions(ipc: pd.DataFrame, valid: pd.Series) -> Result:
    v = ipc[valid & ipc["ipc_phase"].isin(["1", "2", "3", "4", "5"]) & ipc["fraction_in_phase"].notna()]
    sums = v.groupby(["analysis_key", "area_code", "area_name"])["fraction_in_phase"].sum()
    off = sums[(sums - 1).abs() > FRACTION_TOLERANCE]
    detail = f"{len(sums)} area-analyses checked"
    if len(off):
        (a, code, name), s = next(iter(off.items()))
        detail += f"; e.g. {code} {name} {a} sums to {s:.2f}"
    return Result("T12", WARN, "stg_ipc", len(off), detail)


# --------------------------------------------------------------------------------------- manifest

def t7_volume(manifest=None) -> Result:
    """Rows extracted per file stem must not drop more than 1 % between the last two full pulls."""
    df = raw.read_manifest(manifest)
    if df.empty:
        return Result("T7", STOP, "manifest", 0, "no manifest yet")
    df["records"] = pd.to_numeric(df["records"], errors="coerce").fillna(0)
    drops, checked = [], 0
    for (source, stem), rows in df.groupby(["source", "stem"]):
        rows = rows.sort_values("retrieved")
        batch = (rows["page"] == 1).cumsum()          # a new pull starts at each page 1
        pulls = rows.groupby(batch).agg(records=("records", "sum"), url=("url", "first"))
        if len(pulls) < 2:
            continue
        prev, last = pulls.iloc[-2], pulls.iloc[-1]
        if "start_date=" in str(prev["url"]) or "start_date=" in str(last["url"]):
            continue                                 # incremental pull: fewer rows is expected
        checked += 1
        if last["records"] < prev["records"] * (1 - VOLUME_DROP):
            drops.append(f"{source}/{stem} {int(prev['records'])} -> {int(last['records'])}")
    return Result("T7", STOP, "manifest", len(drops), "; ".join(drops) or f"{checked} stems compared")


# --------------------------------------------------------------------------------------- run

def _apply(con, source, df, bad, results, test_id, severity, table, mask_reason, run_id, detail=""):
    mask, reason = mask_reason
    mask = mask.fillna(False).astype(bool)
    quarantine.write(con, source, df[mask], test_id, reason[mask], run_id)
    results.append(Result(test_id, severity, table, int(mask.sum()), detail))
    return bad | mask


def run_all(con, run_id: str, manifest=None, config_path=None) -> dict:
    """Run the staging-level tests. Returns {"results", "stop", "accounting"}."""
    results: list[Result] = []
    wfp = con.execute("SELECT * FROM stg_wfp").df()
    ipc = con.execute("SELECT * FROM stg_ipc").df()
    worldbank = con.execute("SELECT * FROM stg_worldbank").df()

    results.append(t7_volume(manifest))

    # WFP: each row-level test sees only rows no earlier test rejected, so one cause = one reason
    bad = pd.Series(False, index=wfp.index)
    bad = _apply(con, "wfp", wfp, bad, results, "T2", QUARANTINE, "stg_wfp", t2_not_null(wfp), run_id)
    m, r = t3_accepted_values(wfp)
    bad = _apply(con, "wfp", wfp, bad, results, "T3", QUARANTINE, "stg_wfp", (m & ~bad, r), run_id)
    m, r = t6_mapping(wfp)
    basket_missing = sorted(load.basket_items(config_path) - set(wfp["commodity_key"].dropna()))
    detail = f"basket items with no WFP rows: {basket_missing}" if basket_missing else ""
    unmapped = int(wfp.loc[m & ~bad, ["commodity_wfp", "unit_raw", "market_id"]].drop_duplicates().shape[0])
    bad = _apply(con, "wfp", wfp, bad, results, "T6", WARN, "stg_wfp", (m & ~bad, r), run_id, detail)
    results[-1].failed = unmapped + len(basket_missing)
    bad = _apply(con, "wfp", wfp, bad, results, "T4", QUARANTINE, "stg_wfp", t4_price_band(wfp, ~bad), run_id)
    bad = _apply(con, "wfp", wfp, bad, results, "T8", QUARANTINE, "stg_wfp", t8_fx_rate(wfp, ~bad), run_id)
    results.append(t9_usd_crosscheck(wfp, ~bad, worldbank))
    results.append(t10_jumps(wfp, ~bad))

    # IPC
    ibad = pd.Series(False, index=ipc.index)
    ibad = _apply(con, "hapi_ipc", ipc, ibad, results, "T11", QUARANTINE, "stg_ipc", t11_accepted_values(ipc), run_id)
    dup = ipc["is_duplicate"].fillna(False).astype(bool) & ~ibad
    ibad = _apply(con, "hapi_ipc", ipc, ibad, results, "T14", QUARANTINE, "stg_ipc",
                  (dup, pd.Series("key (area, period start, type, phase) appears more than once", index=ipc.index)), run_id)
    m, r = t13_population(ipc)
    ibad = _apply(con, "hapi_ipc", ipc, ibad, results, "T13", QUARANTINE, "stg_ipc", (m & ~ibad, r), run_id)
    seeded = (ipc["map_action"] == "quarantine") & ~ibad
    ibad = _apply(con, "hapi_ipc", ipc, ibad, results, "T15", QUARANTINE, "stg_ipc",
                  (seeded, "seed map_ipc_area: " + ipc["map_reason"].astype(str) + " (D12)"), run_id)
    unmapped_ipc = (ipc["map_action"] == "unmapped") & ~ibad
    names = sorted(set(ipc.loc[unmapped_ipc, "area_code"] + " " + ipc.loc[unmapped_ipc, "area_name"]))
    ibad = _apply(con, "hapi_ipc", ipc, ibad, results, "T15", STOP, "stg_ipc",
                  (unmapped_ipc, pd.Series("IPC area not in seeds/map_ipc_area.csv", index=ipc.index)), run_id,
                  f"add to seeds/map_ipc_area.csv: {names}" if names else "")
    results.append(t12_fractions(ipc, ~ibad))

    raw.write_staging(con, "valid_wfp", wfp[~bad].reset_index(drop=True))
    raw.write_staging(con, "valid_ipc", ipc[~ibad].reset_index(drop=True))

    accounting = {
        "wfp": {"rows_in": len(wfp), "rows_passed": int((~bad).sum()), "rows_quarantined": int(bad.sum())},
        "hapi_ipc": {"rows_in": len(ipc), "rows_passed": int((~ibad).sum()), "rows_quarantined": int(ibad.sum())},
    }
    for source, a in accounting.items():
        if a["rows_in"] != a["rows_passed"] + a["rows_quarantined"]:
            raise AssertionError(f"{source}: rows in != passed + quarantined: {a}")
    stop = any(r.severity == STOP and not r.passed for r in results)
    for r in results:
        (log.error if r.severity == STOP and not r.passed else log.warning if not r.passed else log.info)("%s", r)
    return {"results": results, "stop": stop, "accounting": accounting}


def save_results(con, run_id: str, results: list[Result]) -> int:
    """Keep this run's test results in data_test_result (one row per test and severity). Returns rows."""
    rows = {}
    for r in results:                       # T15 appears twice (quarantine half, stop half): one row each
        key = (r.test_id, r.severity)
        prev = rows.get(key)
        rows[key] = r if prev is None else Result(r.test_id, r.severity, r.table, prev.failed + r.failed,
                                                  "; ".join(x for x in [prev.detail, r.detail] if x))
    con.executemany("""INSERT OR REPLACE INTO data_test_result
                       (run_id, test_id, severity, table_name, failed, passed, detail) VALUES (?, ?, ?, ?, ?, ?, ?)""",
                    [[run_id, r.test_id, r.severity, r.table, int(r.failed), r.passed, r.detail or None]
                     for r in rows.values()])
    return len(rows)


# --------------------------------------------------------------------------------------- facts

def _missing_keys(con, table: str, col: str, dim: str, dim_col: str) -> int:
    return con.execute(f"""SELECT count(*) FROM {table} t
                           WHERE NOT EXISTS (SELECT 1 FROM {dim} d WHERE d.{dim_col} = t.{col})""").fetchone()[0]


def check_facts(con, price_table: str = "fact_price", ipc_table: str = "fact_food_insecurity") -> list[Result]:
    """T1, T5, T15 (severity stop) on the given fact tables, or on candidate tables with the same columns."""
    dupes = con.execute(f"""SELECT count(*) FROM (SELECT 1 FROM {price_table}
                            GROUP BY date_key, commodity_key, geo_key HAVING count(*) > 1)""").fetchone()[0]
    t5 = {f"{c} not in {d}": _missing_keys(con, price_table, c, d, c)
          for c, d in [("date_key", "dim_date"), ("commodity_key", "dim_commodity"), ("geo_key", "dim_geography")]}
    t15 = {f"{c} not in {d}": _missing_keys(con, ipc_table, c, d, c)
           for c, d in [("geo_key", "dim_geography"), ("analysis_key", "dim_ipc_analysis"), ("date_key", "dim_date")]}
    fmt = lambda d: "; ".join(f"{k}: {v}" for k, v in d.items() if v)
    return [
        Result("T1", STOP, price_table, dupes, "repeated (date, commodity, market) keys" if dupes else ""),
        Result("T5", STOP, price_table, sum(t5.values()), fmt(t5)),
        Result("T15", STOP, ipc_table, sum(t15.values()), fmt(t15)),
    ]
