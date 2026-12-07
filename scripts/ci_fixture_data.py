"""Write a small hand-made raw data set into data/raw/ for the CI end-to-end run (or into PIPELINE_DATA_DIR/raw:
the failure drills use it as their base data on a machine with no real raw files).

CI has no API keys and must not depend on the sources being up, so the end-to-end job runs
`python run_pipeline.py --skip-extract` on these files. They are shaped exactly like the extractors' output
(raw files + data/raw/manifest.csv) and small, but they reach every stage, including the chain-linked basket:

- WFP: Beirut (1689) and Akkar (1684). Old basket in Jan 2019 and Oct 2022 (prices x2), new basket in Oct 2022
  and Nov 2022 (x1.5) and pita bread to Mar 2023; plus one `aggregate` row that data test T3 must quarantine.
- RTP: market rates for those months. World Bank: CPI and official rate for 2019, 2022, 2023.
- HAPI: one current analysis (Sep 2022) for Beirut district, the country and "Group 1" (quarantined, T15).
Expected (checked by --check after the pipeline ran): LBP basket index 100 in Jan 2019, 200 at the Oct 2022 link
and 300 in Nov 2022 (chain-linked) for Beirut LB11 and Akkar LB51; 54 WFP rows passed + 1 quarantined (T3);
14 IPC rows passed + 7 quarantined (T15); one district-analysis in the affordability mart.

Refuses to write when data/raw/manifest.csv already exists, so real raw data is never overwritten.

Run:  python scripts/ci_fixture_data.py            write the raw files
      python scripts/ci_fixture_data.py --check    after `python run_pipeline.py --skip-extract`: verify the numbers
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import pandas as pd  # noqa: E402

from src.extract import common  # noqa: E402
from tests.test_staging import ipc, row, wfp_rows  # noqa: E402

OLD = {"Lentils (red)": "KG", "Oil (sunflower)": "5 L", "Eggs": "30 pcs", "Cheese (picon)": "160 G",
       "Meat (beef, canned)": "200 G"}
NEW = {"Bread (pita)": "800 G", "Rice (imported, Egyptian)": "900 G", "Sugar (white)": "5 KG",
       "Oil (sunflower)": "5 L", "Eggs": "30 pcs", "Chickpeas": "900 G", "Bulgur (brown)": "900 G",
       "Beans (white)": "900 G"}
RATES = {"2019-01": 1507.5, "2022-10": 38000, "2022-11": 40000, "2023-01": 50000, "2023-02": 60000, "2023-03": 70000}
PHASES = {"1": 400, "2": 300, "3": 200, "4": 80, "5": 20, "3+": 300, "all": 1000}


def wfp_prices() -> pd.DataFrame:
    rows = []
    for market in ["1689", "1684"]:
        for name, unit in OLD.items():
            rows.append(row(date="2019-01-15", market=market, commodity=name, unit=unit, price="10000"))
            rows.append(row(date="2022-10-15", market=market, commodity=name, unit=unit, price="20000"))
        for name, unit in NEW.items():
            if name not in OLD:
                rows.append(row(date="2022-10-15", market=market, commodity=name, unit=unit, price="20000"))
            rows.append(row(date="2022-11-15", market=market, commodity=name, unit=unit, price="30000"))
        for month, price in [("2023-01", "40000"), ("2023-02", "48000"), ("2023-03", "56000")]:
            rows.append(row(date=f"{month}-15", market=market, price=price))
    rows.append(row(date="2023-03-15", market="1689", flag="aggregate"))          # T3: quarantined
    return wfp_rows(*rows)


EXPECTED_INDEX_LBP = {201901: 100.0, 202210: 200.0, 202211: 300.0}


def check() -> int:
    """Compare the warehouse the pipeline built from these files with the numbers they were designed to give."""
    import duckdb
    con = duckdb.connect(str(common.WAREHOUSE), read_only=True)
    try:
        q = lambda sql: con.execute(sql).fetchall()
        problems = []
        for geo in ["LB11", "LB51"]:
            got = dict(q(f"SELECT date_key, round(index_lbp, 6) FROM mart_basket_index WHERE geo_key = '{geo}'"))
            if got != EXPECTED_INDEX_LBP:
                problems.append(f"basket index {geo}: {got} != {EXPECTED_INDEX_LBP}")
        quarantine = dict(q("SELECT test_id, count(*) FROM quarantine GROUP BY 1"))
        if quarantine != {"T3": 1, "T15": 7}:
            problems.append(f"quarantine {quarantine} != {{'T3': 1, 'T15': 7}}")
        facts = q("SELECT (SELECT count(*) FROM fact_price), (SELECT count(*) FROM fact_food_insecurity)")[0]
        if facts != (54, 14):
            problems.append(f"fact rows {facts} != (54, 14)")
        if q("SELECT count(*) FROM mart_affordability_vs_ipc WHERE basket_index_at_ipc IS NOT NULL")[0][0] != 1:
            problems.append("affordability mart: expected 1 district-analysis with a basket index")
    finally:
        con.close()
    for p in problems:
        print("  FAIL", p)
    print("numbers as designed" if not problems else f"{len(problems)} check(s) failed")
    return 1 if problems else 0


def main() -> int:
    if "--check" in sys.argv[1:]:
        return check()
    if common.MANIFEST.exists():
        print(f"{common.MANIFEST.relative_to(common.ROOT)} already exists: refusing to overwrite real raw data.")
        return 1

    def save(source, rel, content, records):
        """rel is relative to the raw folder (data/raw, or a drill's sandbox); the manifest keeps the path from
        the project root, like common.save_raw."""
        path = common.RAW / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
        return {"source": source, "url": "fixture://ci", "retrieved_at_utc": "2026-12-01T10:00:00+00:00",
                "records": records, "bytes": len(content), "sha256": "fixture",
                "file": path.relative_to(common.ROOT).as_posix()}

    rtp = pd.DataFrame({"DATES": [f"{m}-01" for m in RATES], "mkt_name": "Market Average",
                        "exchange_rate_unofficial": [str(v) for v in RATES.values()]})
    wfp = wfp_prices()
    wb = lambda code, values: json.dumps([{"page": 1}, [{"indicator": {"id": code}, "date": y, "value": v}
                                                         for y, v in values.items()]])
    areas = [dict(start="2022-09-01"), dict(level=0, start="2022-09-01"),
             dict(code="LBN-XXX-XXX", name="Group 1", start="2022-09-01")]
    hapi = [ipc(ph, pop, frac=pop / 1000, **a) for a in areas for ph, pop in PHASES.items()]
    entries = [
        save("rtp", "rtp/ci/currency_100000Z.csv", rtp.to_csv(index=False), len(rtp)),
        save("worldbank", "worldbank/ci/LBN_FP.CPI.TOTL.ZG_p1_100000Z.json",
             wb("FP.CPI.TOTL.ZG", {"2019": 3.0, "2022": 171.0, "2023": 221.0}), 3),
        save("worldbank", "worldbank/ci/LBN_PA.NUS.FCRF_p1_100000Z.json",
             wb("PA.NUS.FCRF", {"2019": 1507.5, "2022": 1507.5, "2023": 13900.0}), 3),
        save("wfp", "wfp/ci/prices_100000Z.csv", wfp.to_csv(index=False), len(wfp) - 1),
        save("hapi_ipc", "hapi_ipc/ci/LBN_food_security_p1_100000Z.json", json.dumps({"data": hapi}), len(hapi)),
    ]
    pd.DataFrame(entries).to_csv(common.MANIFEST, index=False)
    print(f"wrote {len(entries)} raw files ({sum(e['records'] for e in entries)} records) and "
          f"{common.MANIFEST.relative_to(common.ROOT)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
