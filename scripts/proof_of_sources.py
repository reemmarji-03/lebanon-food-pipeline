"""
DSC 620 proposal: proof that each source can be pulled by code.

Sources:
1. WFP food prices for Lebanon (CSV file on HDX)
2. World Bank Indicators API (JSON API)
3. World Bank Real Time Prices, Lebanon (CSV file(s) on HDX)

Each source is pulled with code, saved untouched in data/raw/ with a manifest,
and a small CSV sample goes to proof/ for the proposal screenshots. The RTP step
also prints the dataset URL, licence and file list.

Setup: pip install requests pandas
Run:   python scripts/proof_of_sources.py   (set CONTACT_EMAIL in .env or the environment)
"""

import csv
import io
import os
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd
import requests

CONTACT = os.getenv("CONTACT_EMAIL", "reem.marji@lau.edu")
UA = f"DSC620-LAU-student-project (course project; contact: {CONTACT})"
HEADERS = {"User-Agent": UA}
RAW = Path("data/raw")
PROOF = Path("proof")
MANIFEST = RAW / "manifest.csv"
TIMEOUT = 60
HDX = "https://data.humdata.org/api/3/action"


def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def get(url, **kw):
    r = requests.get(url, headers=HEADERS, timeout=TIMEOUT, **kw)
    r.raise_for_status()
    return r


def save_raw(source, name, content, url, n_records):
    """Save a response untouched and add a line to the manifest."""
    path = RAW / source / name
    path.parent.mkdir(parents=True, exist_ok=True)
    if isinstance(content, bytes):
        path.write_bytes(content)
    else:
        path.write_text(content, encoding="utf-8")
    new = not MANIFEST.exists()
    with open(MANIFEST, "a", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        if new:
            w.writerow(["source", "url", "retrieved_at_utc", "records", "file"])
        w.writerow([source, url, now(), n_records, str(path)])


def read_hdx_csv(content):
    """HDX files carry a second header row of HXL tags (#date, #adm1+name ...)."""
    df = pd.read_csv(io.BytesIO(content), low_memory=False)
    first = df.columns[0]
    return df[~df[first].astype(str).str.startswith("#")]


# --------------------------------------------------------------------------
# 1. WFP food prices for Lebanon
# --------------------------------------------------------------------------
def wfp():
    meta = get(f"{HDX}/package_show", params={"id": "wfp-food-prices-for-lebanon"}).json()
    csvs = [
        r for r in meta["result"]["resources"]
        if str(r.get("format", "")).upper() == "CSV"
        and "quick" not in r.get("name", "").lower()
        and "_qc" not in r.get("url", "").lower()
    ]
    if not csvs:
        raise RuntimeError("No full CSV resource found in the HDX package.")
    url = csvs[0].get("download_url") or csvs[0]["url"]
    content = get(url).content
    df = read_hdx_csv(content)
    save_raw("wfp", "wfp_food_prices_lbn.csv", content, url, len(df))
    PROOF.mkdir(exist_ok=True)
    df.head(50).to_csv(PROOF / "wfp_sample_50.csv", index=False)
    print(f"[WFP] {len(df)} records from {url}")
    if "date" in df.columns:
        print(f"[WFP] dates {df['date'].min()} -> {df['date'].max()}")
    print(df.head(5).to_string(index=False))
    return len(df)


# --------------------------------------------------------------------------
# 2. World Bank Indicators API
# --------------------------------------------------------------------------
def worldbank():
    indicators = {"FP.CPI.TOTL.ZG": "inflation_cpi_pct", "PA.NUS.FCRF": "official_fx_lcu_per_usd"}
    rows = []
    for code, label in indicators.items():
        r = get(f"https://api.worldbank.org/v2/country/LBN/indicator/{code}",
                params={"format": "json", "per_page": 200})
        data = r.json()[1] or []
        save_raw("worldbank", f"LBN_{code}.json", r.text, r.url, len(data))
        rows += [{"indicator": label, "year": d["date"], "value": d["value"]} for d in data]
    df = pd.DataFrame(rows)
    non_null = df.dropna(subset=["value"])
    PROOF.mkdir(exist_ok=True)
    non_null.head(50).to_csv(PROOF / "worldbank_sample.csv", index=False)
    print(f"[World Bank API] {len(df)} records ({len(non_null)} with a value)")
    print(non_null.head(5).to_string(index=False))
    return len(non_null)


# --------------------------------------------------------------------------
# 3. World Bank Real Time Prices (RTP) for Lebanon, via HDX
# --------------------------------------------------------------------------
def rtp():
    res = get(f"{HDX}/package_search",
              params={"q": "Lebanon Real Time Prices", "rows": 10}).json()["result"]["results"]
    pkgs = [p for p in res
            if "real time" in p.get("title", "").lower() and "lebanon" in p.get("title", "").lower()]
    if not pkgs:
        print("[RTP] no match. HDX returned:", [p.get("title") for p in res])
        raise RuntimeError("RTP dataset not found on HDX.")
    pkg = pkgs[0]
    print(f"[RTP] dataset: https://data.humdata.org/dataset/{pkg['name']}")
    print(f"[RTP] title: {pkg.get('title')} | licence: {pkg.get('license_title')} "
          f"| update frequency: {pkg.get('data_update_frequency')}")
    best = 0
    PROOF.mkdir(exist_ok=True)
    for r in pkg["resources"]:
        fmt = str(r.get("format", "")).upper()
        print(f"[RTP] file: {r.get('name')} ({fmt})")
        url = r.get("download_url") or r.get("url")
        if fmt != "CSV":
            print("    not a CSV: skipped")
            continue
        content = get(url).content
        df = read_hdx_csv(content)
        fname = Path(r.get("name") or "rtp.csv").name
        save_raw("rtp", fname, content, url, len(df))
        df.head(50).to_csv(PROOF / f"rtp_sample_{Path(fname).stem}.csv", index=False)
        print(f"    {len(df)} records; columns: {list(df.columns)[:10]}")
        print(df.head(3).to_string(index=False))
        best = max(best, len(df))
    return best


def main():
    results = {}
    for name, fn in (("WFP", wfp), ("World Bank API", worldbank), ("World Bank RTP", rtp)):
        try:
            results[name] = fn()
        except Exception as e:  # keep going so the summary always prints
            print(f"[{name}] FAILED: {e}")
            results[name] = 0
    print("\n=== PROOF SUMMARY (>= 50 records needed per source) ===")
    for k, v in results.items():
        print(f"{k:16s} {v:7d} {'OK' if v >= 50 else 'NOT ENOUGH'}")


if __name__ == "__main__":
    main()
