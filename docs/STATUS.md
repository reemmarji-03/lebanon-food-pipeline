# Project status and handoff

We work one at a time. Whoever finishes a session updates this file in the same pull request,
then tells the other person it is their turn.

**Last updated:** Nov 22, 2026 by Karim · **Target:** feature complete Dec 1, submission Dec 8, 9:00 AM

## Milestones

| Milestone | Target | State |
| --- | --- | --- |
| 1. Every source lands in `data/raw/` from one command | Sun Nov 22 | Done: `python run_pipeline.py` runs all four extractors and logs to `logs/` |
| 2. Full run loads the warehouse; a second run changes nothing | Fri Nov 27 | In progress (schema done) |
| 3. Feature complete, report and slides done, `v1.0` tagged | Tue Dec 1 | Not started |

## Done

| Task | Who | Branch / PR |
| --- | --- | --- |
| Repository scaffold (layout, stubs, README, `.gitignore`, `.env.example`, requirements) | Reem | `main`, 623292b |
| Proposal proof of access (`scripts/proof_of_sources.py`) | Reem | `main` |
| Plan, concepts guide, agent instructions, this status file | Karim | `docs/plan`, PR #1 |
| Missing `src/quality/tests.py` stub so the smoke test passes | Karim | `fix/smoke-test`, PR #2 |
| HTTP client and raw writer (`src/extract/common.py`) with 8 unit tests | Karim | `feat/extract-common`, PR #3 |
| WFP extractor (`src/extract/wfp.py`): prices and markets CSVs, skip if unchanged on HDX, 6 unit tests | Karim | `feat/extract-wfp`, PR #4 |
| Shared HDX download (`common.extract_hdx_files`), World Bank extractor (`page`/`per_page`), RTP exchange-rate extractor, 5 unit tests | Karim | `feat/extract-worldbank-rtp`, PR #5 |
| HAPI IPC extractor (`src/extract/hapi_ipc.py`): `limit`/`offset` pagination, optional `start_date`, key redacted from the manifest, 7 unit tests | Reem | `feat/extract-hapi`, PR #6 |
| Pipeline extract stage (`run_pipeline.py`) and watermark store (`src/extract/watermark.py` read/save), 6 unit tests | Reem | `feat/pipeline-extract`, PR #7 |
| README: incremental vs `--full` runs explained per source; Python 3.11–3.13 | Reem | `docs/readme-run-modes`, PR #8 |
| Warehouse schema (`src/load/schema.sql`: 5 dimensions, 2 facts, mart, `quarantine`, `run_log` with primary keys and CHECKs), `load.connect` / `load.apply_schema`, 10 unit tests | Reem | `feat/load-schema`, PR #9 |
| Profiling script (`scripts/profile_sources.py`) and the three profiles in `docs/profiling/` (wfp, rtp_worldbank, ipc) | Karim | `docs/profile-sources` |

## Ready next (dependencies already met)

Pick from the top. Full dependency table: `docs/plan.md`, section 12.

1. **Decide the basket index (open decision, see below) with both of us.** It changes D2 and BR4 and blocks BR4 only;
   the seeds and staging can start before it is settled.
2. `seeds/units.csv`, `seeds/map_commodity.csv`, `config/basket.yml`: one unit per commodity (18 units, listed in
   `docs/profiling/wfp.md`); commodity slugs must match the `commodity_key` format in the schema notes below.
3. `seeds/map_market.csv` (27 WFP `market_id` -> district P-code), `seeds/map_ipc_area.csv` (merged IPC areas ->
   governorate, or quarantine), `seeds/crisis_events.csv`. Both P-code lists are in the profiles.
4. `dashboard/app.py`: Dash layout skeleton with filters and four empty charts on fake data.
5. `src/nosql/mongo_ipc.py`: MongoDB bonus (store the raw HAPI pages, aggregation pipeline).
6. `.github/workflows/ci.yml`: run `pytest` on every push and pull request (unit tests exist).

## Open decision: the basket index (D2, BR4)

Profiling (`docs/profiling/wfp.md`, "Commodity coverage by year") shows WFP changed its item list: the older
staples (red and green lentils, chicken, canned beef, cheese, tuna) stop in Dec 2022, and the newer ones (bread,
wheat flour, rice, sugar, beans, chickpeas, pasta...) start in Mar 2021. Only eggs, sunflower oil and cabbage
run the whole period, so a single fixed basket with Jan 2019 = 100 cannot be built.

- **Proposed (Karim): chain-linked index.** Jan 2019 = 100 on the old basket; at a link month inside the overlap
  (Mar 2021 - Dec 2022) switch to the new basket and continue from the old basket's level. This is how official
  price indices handle a basket change, and it keeps "since 2019". The link month and both item lists go in
  `config/basket.yml`.
- Rejected: only the 3 continuous items (too thin to be a basket); baseline Mar 2021 (loses the 2019-2021 collapse,
  when the market rate went from about 1,500 to 9,000 LBP per USD).

Record the agreed choice here and in `docs/plan.md` (D2, BR4) before writing BR4.

## Running what exists

- `python run_pipeline.py [--full]` runs the extract stage for all four sources (WFP, RTP, World Bank, HAPI),
  logs to the console and to `logs/pipeline_<UTC time>.log`, and prints a per-source summary. A failing source
  does not stop the others, but the run exits with status 1 and stops before transform. Transform, test and
  load are still placeholders at the end of `main()`.

- `python -m src.extract.wfp` downloads the WFP prices and markets CSVs to `data/raw/wfp/<date>/` and
  adds two manifest lines. A second run skips both files unless HDX reports a new `last_modified`
  (kept in `data/state/hdx_last_modified.json`); `--full` forces a download.
- `python -m src.extract.rtp_fx` downloads the RTP "Real Time Currency Prices for Lebanon" CSV to
  `data/raw/rtp/<date>/` (same skip-if-unchanged rule). Only the currency file of the three RTP files is used.
- `python -m src.extract.worldbank` fetches `FP.CPI.TOTL.ZG` and `PA.NUS.FCRF` page by page
  (`per_page=50`, so about 2 pages each) and saves each page as its own raw JSON. Always a full reload.
- `python -m src.extract.hapi_ipc [--start-date YYYY-MM-DD]` fetches IPC rows for Lebanon from HAPI in pages of
  1,000 (`limit`/`offset`) and saves each page as its own raw JSON in `data/raw/hapi_ipc/<date>/`. Without
  `--start-date` it is a full pull; `extract(start_date=...)` is the hook for the IPC watermark (D15).
- The month watermark and 3-month overlap are applied when staging loads the file, not at download.
- Shared HDX logic lives in `common.extract_hdx_files(source, dataset_id, files, required=..., full=...)`:
  select CSVs by name keyword, skip unchanged files, save raw. Reuse it for any other HDX file.

- `python -m src.load.load` creates `data/warehouse.duckdb` with every table from `src/load/schema.sql` and
  prints row counts (all 0 until loading exists). Safe to re-run: only `CREATE TABLE IF NOT EXISTS`.

## Warehouse schema decisions (for whoever writes staging and loading)

- **Deterministic natural keys, no auto-numbers**, so a rebuilt dimension gives every row the same key:
  `date_key` = YYYYMM integer; `commodity_key` = standard slug from `seeds/map_commodity.csv` (`wheat_flour`);
  `geo_key` = `LBN` (national), governorate P-code (`LB1`), district P-code (`LB11`) or `M<market_id>` for a
  WFP market (`M1684`); `analysis_key` = `<period_start>|<ipc_type>` (`2023-10-01|current`). The seeds
  should produce exactly these keys.
- `dim_geography.level` has four values: market, district, governorate (for merged IPC areas, D12), national.
- **No FOREIGN KEY constraints**: DuckDB will not replace a table another table references, which would block
  `CREATE OR REPLACE` on dimensions. Relationships are checked by T5 and T15 (severity stop) instead.
- `fact_food_insecurity` primary key is (analysis_key, geo_key, ipc_phase), which is D15's
  (area, period start, type, phase) because analysis_key carries period start and type.
- `quarantine` primary key is (source, natural_key, test_id), written with `INSERT OR REPLACE`, so a re-run that
  finds the same bad row does not add a copy. `run_log` is the only table meant to grow every run, so the
  idempotency test should compare every table except `run_log`.
- CHECK constraints are a last safety net (prices > 0, IPC phase and type values, fractions in 0–1). Bad rows
  must be quarantined by the data tests **before** loading; if a CHECK fires, the load fails loudly.
- Dimension rebuild: `CREATE OR REPLACE TABLE ... AS SELECT` would drop the primary key, so either re-run the
  table's DDL from `schema.sql` with `CREATE OR REPLACE TABLE` and insert, or `DELETE` + `INSERT` in one
  transaction. Decide in `feat/load-dims`.
- Observed IPC values (Nov 22): `ipc_type` only `current` and `first projection` so far (`second projection` is
  allowed); phases `1`–`5`, `3+`, `all`; `admin_level` 2 (district) or 0 (national).

## How to use `src/extract/common.py`

- `get(url, params=None)`: GET with the project User-Agent; retries 429, 5xx, timeouts and connection
  errors with exponential backoff (1, 2, 4, 8 s, or the server's `Retry-After`); any other 4xx raises
  `requests.HTTPError` at once with the server's message.
- `save_raw(source, name, content, url, n_records)`: writes the bytes untouched to
  `data/raw/<source>/<YYYY-MM-DD>/<stem>_<HHMMSS>Z<suffix>` (a re-run never overwrites) and appends a
  manifest line: source, url, retrieved_at_utc, records, bytes, sha256, file. Returns the path.
- `hdx_resources(dataset_id)`: the dataset's file list from the HDX CKAN API (`package_show`).
- Constants: `RAW`, `MANIFEST`, `WAREHOUSE`, `LOGS`, `HDX_API`, `HAPI_API`. `.env` is loaded on import.
- Tests (`tests/test_common.py`) use a fake session and patch `common._sleep`, so they need no network.
  Use the same pattern for extractor tests.

## Handoff notes

- `scripts/proof_of_sources.py` already pulls WFP, World Bank and RTP; reuse its logic in the extractors
  (it handles the HDX package lookup and the HXL tag row), but call `common.get` / `common.save_raw`.
- Live check (Nov 20): `common.hdx_resources('wfp-food-prices-for-lebanon')` works against the real HDX API and
  returns 2 files: "Lebanon - Food Prices" (the prices CSV) and "Lebanon - Markets" (markets with governorate,
  district and coordinates). The WFP extractor should save both; the markets file feeds `seeds/map_market.csv`.
- First real WFP pull (Nov 21): 40,702 price rows and 27 markets; HDX last updated the prices file on Oct 18, 2026.
- RTP currency file (checked Nov 21): dataset `lebanon-real-time-prices`, CC BY, every 14 days; 4,928 rows,
  one per market and month from Jan 2012 to Aug 2026 plus a "Market Average" national row each month; column
  `exchange_rate_unofficial` (1,507.5 in 2012, about 89,500 in 2026); no HXL row. It also has wage columns
  (`wage_non_qualified_labour`, `wage_qualified_labour`) worth a look for the optional minimum-wage addition.
- Profiling findings (Nov 22, details in `docs/profiling/`):
  - WFP: no duplicate keys, no prices <= 0, one unit per commodity, every row `Retail`/`LBP`; the 76 `aggregate`
    rows are WFP's own exchange rate (Beirut, from May 2020 only), excluded from `fact_price`. After Jun 2024 WFP
    prices only 8 markets, so Q4 has 26 districts for the Sep 2022, May 2023 and Oct 2023 analyses but about 8
    afterwards: roughly 90 district-analysis points, not 130. Baabda district has two markets (1686 until Jun 2024,
    10076 "Mount Lebanon" from Jan 2023). WFP's `market` name is often a governorate name: map by `market_id`.
  - IPC: **no duplicate keys and no phase-sum errors** once areas are keyed on code *and* name (the earlier
    "28 duplicates / 4 fraction errors" came from keying on the placeholder code `LBN-XXX-XXX` alone, which
    several merged areas share). Staging must key areas on (code, name) for placeholders. 7 of 26 district names
    are spelled differently in WFP (list in `docs/profiling/ipc.md`). The Sep 2026 analysis has only "Group 1-7"
    areas: national rows only for that period.
  - RTP: complete monthly national rate 2012-2026, no gaps or duplicates; its wage columns are empty in every row,
    so the minimum-wage option needs another source. World Bank: the official rate was 1,507.5 until 2022,
    about 13,900 in 2023 and 89,500 (unified with the market rate) since 2024.
  - Run `python scripts/profile_sources.py` after any new extraction to refresh the profiles.
- `.env` needs `CONTACT_EMAIL` and `HAPI_APP_IDENTIFIER`. The identifier is generated once from an app name
  and email through HAPI's `encode_app_identifier` endpoint; every HAPI request is refused without it.
- Watermarks (`src/extract/watermark.py`): `read(source)` / `save(source, value)` in `data/state/watermarks.json`
  (atomic write). The pipeline only **reads** them so far: HAPI gets its watermark as `start_date` unless `--full`.
  Nothing calls `save()` yet; that belongs to `feat/watermark`, after the IPC load exists. Until then every run
  re-downloads all 1,721 HAPI rows and both World Bank indicators (one new raw copy per run, by design), so
  staging must read the **latest** raw file per source/page, e.g. via the manifest.
- HAPI live check (Nov 22): the response is `{"data": [...]}` with **no total count**, so the loop stops at the
  first page shorter than `limit` (an exactly full last page costs one extra empty request). 1,721 rows = 1,000 + 721.
  Fields per row: location/admin1/admin2 code and name, `admin_level`, `resource_hdx_id`, `ipc_phase` (string,
  includes "3+" and "all"), `ipc_type`, `population_in_phase`, `population_fraction_in_phase`,
  `reference_period_start`/`_end` (ISO datetimes). `start_date=2025-01-01` returns 605 rows.
- The HAPI app identifier is sent as a query parameter, so `hapi_ipc.redact()` strips it from the URL written to
  the manifest; reuse it if another module logs HAPI URLs.
- Local setup: the pinned pandas/duckdb have no Python 3.14 builds; use Python 3.11–3.13 in `.venv`
  (Reem uses Homebrew `python@3.13`).
- HAPI IPC for Lebanon (checked Nov 18): 1,721 rows in two pages of 1,000; district P-codes for the Sep 2022,
  May 2023, Oct 2023 and Oct 2024 analyses; merged areas with code `LBN-XXX-XXX`;
  no population-group field. Details in `docs/plan.md`, section 2.
- Git identity: commits count only if the commit email is verified on the author's GitHub account.
  Reem's commits so far use two emails (`reem@stretchai.com`, `reem.marji2112@gmail.com`); both should be on her account.
- Merge pull requests with **merge commits**, not squash, so each commit keeps its author.
