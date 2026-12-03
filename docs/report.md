# Lebanese Food Price Pipeline: Project Report

DSC 620 Data Engineering, Lebanese American University · Reem Marji and Karim Hallal · Fall 2026

Repository: <https://github.com/reemmarji-03/lebanon-food-pipeline>

| # | Section | Author |
| --- | --- | --- |
| 1 | Question and users | Reem |
| 2 | Data sources | Reem |
| 3 | Architecture | Reem |
| 4 | Extraction | Reem |
| 5 | Transformation and data quality | Karim |
| 6 | Warehouse model | Karim |
| 7 | Results | Karim |
| 8 | Extensions: scheduling, monitoring, idempotency proof | Reem |
| 9 | Contributions | Reem |
| 10 | Use of AI tools | Reem |

---

## 1. Question and users

> To be written in `docs/report-final` (Reem): the main question, sub-questions Q1–Q5, users and the decision each
> one makes (plan, section 1).

---

## 2. Data sources

The pipeline combines four public sources of two kinds: two files located through an API, and two APIs read
page by page. Three of them change over time and are extracted incrementally.

| Source | Kind and access | Grain | Size (Nov 2026) | Updates | Extraction | Terms |
| --- | --- | --- | --- | --- | --- | --- |
| [WFP food prices for Lebanon](https://data.humdata.org/dataset/wfp-food-prices-for-lebanon) | CSV file, located through the HDX CKAN API by dataset id | market × commodity × unit × price type × month | 40,702 price rows (Aug 2012 – Aug 2026) and a 27-row market list | Monthly; recent months are revised | Incremental | HDX open licence |
| [World Bank Real Time Prices, Lebanon](https://data.humdata.org/dataset/lebanon-real-time-prices) (currency file) | CSV file, located through the HDX CKAN API by dataset id | market × month | 4,928 rows, 28 markets (Jan 2012 – Aug 2026) | Every 14 days | Incremental | CC BY |
| [World Bank Indicators API](https://datahelpdesk.worldbank.org/knowledgebase/articles/889392): `FP.CPI.TOTL.ZG`, `PA.NUS.FCRF` | JSON API, `page` / `per_page` pagination | country × indicator × year | 132 records (66 years × 2 indicators) | Yearly | Full reload | CC BY 4.0 |
| [IPC acute food insecurity via HDX HAPI](https://hapi.humdata.org/docs) (`/api/v2/food-security-nutrition-poverty/food-security`) | JSON API, `limit` / `offset` pagination, free `app_identifier` | analysis period × area × phase × type (current / projection) | 1,721 rows | A few analyses a year | Incremental | IPC data via HDX, cited |

**Why these four.** WFP gives the prices: one observed price per market, item and month, which is the only
source with district detail. Prices in Lebanese pounds (LBP) mean little after 2019 without the exchange
rate, so the RTP file supplies the **market** rate for each month. The World Bank supplies yearly consumer
price inflation (to ask whether food followed general prices) and the official rate (as context only). IPC
supplies the outcome: the share of people in crisis or worse (Phase 3+) by district and analysis period.
All four share either the month or the district P-code, which is what makes them joinable.

**What profiling showed** (details in `docs/profiling/`):

- **WFP.** Mixed units (KG, 900 G, 5 L, 30 pcs) that must be converted before prices compare; `priceflag`
  distinguishes actual, aggregate and forecast prices, and `pricetype` retail from wholesale; a second
  header row of HXL tags (`#date`) must be dropped. WFP changed its item list in 2021–2022, so only three
  items run across the whole period, which led to the two chain-linked baskets (D2). From **June 2023** WFP
  prices food in only 8 markets, one per governorate; the other 19 keep only fuel.
- **Exchange rate.** The official rate stayed at 1,507.5 LBP per USD until 2022, while the market rate
  averaged about 31,700 that year; the official rate only caught up (89,500) in 2024. Converting with the
  official rate makes food look up to 29 times more expensive in dollars than it was (Dec 2022). Every USD
  figure therefore uses the RTP market rate (D5, BR2); the official rate is shown on the Currency tab as
  evidence of the trap.
- **IPC.** All 26 districts have P-codes in the current analyses of Sep 2022, May 2023, Oct 2023 and
  Oct 2024 (16 in Apr 2025). Later analyses merge districts into areas with the placeholder code
  `LBN-XXX-XXX`; one merged area (Rachaya & Hasbaya) spans two governorates, and from the Nov 2025 analysis
  onward Lebanon is reported only as "Group 1" to "Group 7" with no district list. These cannot be placed on
  the map honestly, so they go to quarantine (D12) and only the national rows of those analyses load.
- **World Bank.** Clean, one value per year from 1960 to 2025. Inflation is turned into a yearly CPI index
  (2019 = 100) and joined to months by year (D8), which the dashboard states.

---

## 3. Architecture

![Pipeline architecture](architecture.png)

The pipeline is **ELT**: data is extracted and stored unchanged first, then transformed inside the
warehouse. One command, `python run_pipeline.py`, runs every stage in order and stops at the first failure
with exit code 1:

1. **Extract → raw.** Each source module saves every response exactly as received under
   `data/raw/<source>/<date>/` and adds a line to `data/raw/manifest.csv` (source, URL, retrieval time,
   record count, bytes, SHA-256). Raw files are never edited, so any later step can be re-run from them and
   the checksum proves they are untouched (section 4).
2. **Staging.** One staging table per source (`stg_wfp`, `stg_rtp_fx`, `stg_worldbank`, `stg_ipc`) in six
   fixed steps: rename, cast, standardise, placeholders to NULL, keep the latest version, flag invalid rows.
   Staging never joins or aggregates. Seed tables map WFP markets, WFP commodities and IPC areas to shared
   keys (district P-codes and commodity slugs).
3. **Data tests.** Tests T1–T15 run on every run. A failing row is never dropped: it goes to `quarantine`
   with its test id and reason, and the run checks that rows staged = rows passed + rows quarantined.
4. **Load.** Dimensions are rebuilt; facts are upserted on their primary keys, writing only rows that are new
   or changed. A second run therefore changes nothing (proved in section 8.3).
5. **Marts.** Business rules BR4–BR8 build three tables the dashboard reads directly.
6. **Watermark.** Only after all of the above succeed, the latest month and IPC analysis actually loaded are
   saved, so the next run knows where to start (section 4.4).

The Dash dashboard reads only the warehouse, through short read-only connections.

**Technology choices.** Python with `requests` and `pandas` for extraction and staging; **DuckDB** as the
warehouse (D9): a single file, no server to install, fast analytical SQL, and it reads pandas frames
directly. **Dash/Plotly** for the dashboard. **GitHub Actions** for the schedule. All versions are pinned
in `requirements.txt`.

**Design properties the code enforces**, each with a test:

| Property | How |
| --- | --- |
| Raw data is immutable and traceable | Saved before parsing; SHA-256 in the manifest; new file per download |
| No row is silently lost | Quarantine with test id and reason; row-accounting check stops the run if counts disagree |
| Re-runs are safe | `CREATE OR REPLACE` for dimensions and marts, upsert of changed rows for facts |
| Incremental runs never skip data | Watermark read back from the warehouse and saved only after a successful load |
| Secrets stay out of the repository | Read from `.env` locally and from GitHub secrets in Actions; the HAPI key is removed from manifest URLs |
| Every run is recorded | `run_log` (one row per run) and `run_stage` (one row per stage) |

**Repository layout.** `src/extract/` (one module per source plus the shared HTTP client and watermarks),
`src/transform/` (staging, rules, marts), `src/quality/` (data tests, quarantine, idempotency fingerprint),
`src/load/` (schema, loads, run log), `seeds/` (hand-built mapping tables), `dashboard/`, `tests/`
(146 pytest tests), `.github/workflows/` and `docs/`.

---

## 4. Extraction

### 4.1 Shared HTTP client

All four extractors use one client, `src/extract/common.py`, so every request follows the same rules:

- **Honest User-Agent.** Each request identifies the project and a contact address
  (`DSC620-LAU-student-project (course project; contact: …)`), read from `CONTACT_EMAIL` in `.env`.
- **Retries with exponential backoff** on HTTP 429 and 5xx: up to four retries after 1, 2, 4 and 8 seconds,
  honouring the server's `Retry-After` header (capped at 60 s).
- **Fail fast on other 4xx.** A 400, 401, 403 or 404 will not fix itself, so the run fails immediately with
  the server's own message (for example HAPI's explanation of a missing `app_identifier`).
- **"Accepted" is not data.** During development HDX sometimes answered HTTP 202 Accepted with an empty
  body instead of the file, which a naive client would have saved as an empty CSV. The client treats a 202
  or an empty body as "no data yet", retries with the same backoff, and then fails with a clear
  `NoDataResponse` message rather than storing nothing as if it were data. It never disguises itself to get
  around a server's protection.

### 4.2 Raw layer and manifest

Every response is written to disk **before** it is parsed, exactly as received: CSV bytes for HDX files,
the JSON page for the APIs. Each file gets one manifest line:

| source | url | retrieved_at_utc | records | bytes | sha256 | file |
| --- | --- | --- | --- | --- | --- | --- |
| hapi_ipc | `https://hapi.humdata.org/api/v2/food-security-nutrition-poverty/food-security?location_code=LBN&output_format=json&limit=1000&offset=1000` | 2026-11-25T18:52:14+00:00 | 721 | 296287 | `ae0c1f1d…a3d89a6` | `data/raw/hapi_ipc/2026-11-25/LBN_food_security_p2_185214Z.json` |

This is page 2 of the first full HAPI pull (rows 1,001 to 1,721). The HAPI key is removed from the URL before it is written, so the manifest can be shared. Files are never
overwritten; each download adds a new timestamped file, and staging reads the latest one per source. On
Nov 30 the raw layer held 50 files (9.6 MB) from all runs so far.

### 4.3 Per-source extraction

| Source | How it is located | Pagination | Incremental strategy |
| --- | --- | --- | --- |
| WFP prices and markets | CKAN `package_show` on dataset id `wfp-food-prices-for-lebanon`; the CSVs are chosen by name from the resource list, never by a hard-coded download URL | None (one file) | Downloaded only when HDX reports a new `last_modified` for the file (kept in `data/state/hdx_last_modified.json`); staging then keeps only the months from the watermark minus 3 |
| RTP exchange rate | CKAN `package_show` on `lebanon-real-time-prices`; only the currency file | None | Same as WFP |
| World Bank | Fixed API endpoint per indicator | `page` / `per_page`: page 1 returns `pages` in its metadata, then the loop requests up to the last page. `per_page` is set to 50, so each indicator takes 2 pages and the loop is really exercised | None: always a full reload (132 records); revised values replace old ones on load |
| HAPI IPC | Fixed API endpoint, `location_code=LBN` | `limit` / `offset`: HAPI returns no total count, so the loop asks for the next offset until a page has fewer than `limit` (1,000) rows; 1,721 rows = 2 pages | `start_date` = the watermark: HAPI is asked only for analyses starting on or after the latest one loaded |

Each page is saved as its own raw file as soon as it arrives, so a failure on page 2 keeps page 1.

### 4.4 Watermarks: what "incremental" means here

The watermarks live in `data/state/watermarks.json`, for example
`{"wfp": "2026-08", "rtp_fx": "2026-08", "hapi_ipc": "2026-09-01"}`. Three rules make them safe:

1. **They are read back from the warehouse**, not from the files downloaded: the latest month in
   `fact_price`, the latest month whose market rate was actually used, and the latest *current* IPC analysis
   loaded. A month that was downloaded but failed a test does not move the watermark.
2. **They are saved only after the load succeeds** (the last stage of the run). If a run fails halfway,
   the watermark stays where it was and the next run fetches the same data again. A watermark never moves
   backwards.
3. **Overlap.** WFP revises recent months, so incremental runs re-stage the last 3 months before the
   watermark, and the upsert replaces the revised prices. IPC projections are left out of the HAPI
   watermark on purpose: a projection starts months in the future, and using it would make the next run
   skip a new current analysis that starts earlier.

With no watermark (first run, new machine, or `--full`), every source is extracted in full.

### 4.5 Failures and evidence

If one source fails, the other extractors still run, but the pipeline exits with status 1 before staging,
records the failed stage and error in `run_stage` and `run_log`, and leaves the watermarks untouched.

| Run | Where | Extracted | Notes |
| --- | --- | --- | --- |
| `20261126T102959Z` | Laptop, incremental | WFP 0, RTP 0, World Bank 132, HAPI 112 | WFP and RTP unchanged on HDX, so skipped; HAPI returned only analyses from the 2026-09-01 watermark |
| `20261130T101517Z` | GitHub Actions, first run (no cache) | WFP 40,729, RTP 4,928, World Bank 132, HAPI 1,721 | No watermark yet, so a full extraction; 7.2 s |
| `20261130T101823Z` | GitHub Actions, second run | WFP 0, RTP 0, World Bank 132, HAPI 112 | Same as the laptop run three days earlier |

The extraction code has 35 unit tests (HTTP retries and failures, 202 handling, both pagination loops,
manifest writing, key redaction, skip-if-unchanged and watermark rules), all run against fake responses,
so they need no network.

---

## 5. Transformation and data quality

> To be written in `docs/report-b` (Karim): staging steps per source, rules BR1–BR8, data tests T1–T15 and
> quarantine counts with real numbers.

---

## 6. Warehouse model

> To be written in `docs/report-b` (Karim): star schema (`docs/schema.png`), grain and keys of each table, row
> counts.

---

## 7. Results

> To be written in `docs/report-b` (Karim): answers to Q1–Q5 with dashboard screenshots and the findings
> recorded in `docs/STATUS.md` (Marts).

---

## 8. Extensions

The project brief asks for two extensions, with a third for a bonus. We chose scheduling, continuous
integration and a NoSQL store (D16). This section also covers the monitoring and idempotency proof that the
scheduled runs rely on.

### 8.1 Scheduled runs (GitHub Actions)

`.github/workflows/daily.yml` runs the pipeline every Monday at 04:17 UTC, and on demand from the Actions
tab (with an optional full run). The plan said daily; we changed it to weekly because the sources update
monthly at most, so daily runs would only repeat "nothing new". The setup is the same, and the schedule can
be switched off from the Actions tab without changing any code.

The workflow:

1. checks out the code, installs Python 3.13 and the pinned requirements;
2. **restores `data/` from the cache of the last successful run** (raw files, manifest, watermarks and the
   warehouse, about 24 MB), so the run is incremental;
3. runs `python run_pipeline.py` with `HAPI_APP_IDENTIFIER` and `CONTACT_EMAIL` taken from GitHub
   repository secrets (masked in the logs; no key is ever in a file);
4. writes a summary of the run to the job page;
5. **saves `data/` to the cache only if the run succeeded**, the same rule as the watermark: a failed run is
   never the starting point of the next one;
6. uploads the log and the warehouse as a downloadable artifact (kept 14 days).

A `concurrency` group prevents two runs from writing the same warehouse, and a failed run fails the job,
which makes GitHub notify us by email.

The first run had no cache, so it extracted everything; the second restored the cache and changed nothing:

![First scheduled run on GitHub Actions: full extraction](images/ci-run-1-first.png)

![Second run: WFP and RTP unchanged, no fact row written](images/ci-run-2-rerun.png)

In the second run the load wrote `+0 ~0`: no new and no changed fact rows. Its numbers are identical to the
incremental run on a laptop three days earlier (`20261126T102959Z`), which shows the pipeline behaves the
same on a fresh machine.

### 8.2 Run log and monitoring

Every run writes one row to `run_log` (start, end, status, rows extracted, loaded and quarantined, error)
and one row per stage to `run_stage` (status, times, row count, a one-line detail or the error). A run
interrupted with Ctrl+C is marked `failed` rather than left `running`. Bookkeeping uses short connections
and can never break the data run: if a log write fails, the pipeline only logs a warning.

Three places read these tables: the **Health** tab of the dashboard's Data engineering page (last 20 runs, failures in red, quarantined
rows by source and test), the GitHub job summary shown above (`python -m src.load.run_summary`), and plain
SQL:

```sql
SELECT run_id, status, rows_extracted, rows_loaded, rows_quarantined, error FROM run_log ORDER BY run_id DESC;
```

**Pipeline monitor.** The operational views are kept apart from the results: the dashboard itself shows only
the analysis, and a separate **Data engineering** page (`/engineering`, linked from the header) holds the
**Pipeline** and **Health** tabs. The Pipeline tab shows the run as it happens and lets you start one. The
six stages appear as boxes coloured by status (green done, amber running, red failed with its error, grey not
reached), with row counts and seconds; below them are the log as it is written, the watermarks, the latest raw
download per source, the next scheduled run and the history of all runs. **Run now** and **Full run** start
`run_pipeline.py` in the background; a second click while a run is going is refused.

The live view had to work around a DuckDB property we measured: while one process writes the file, no other
process can open it, not even read-only, and a reader blocks a writer the same way. Polling the warehouse
during a run could therefore have made the run itself fail. So the run tracker also writes a small status file,
`logs/run_status.json`, replaced atomically on every stage change, and the live parts read that file and the
log; the warehouse is read for history only when no run is going. Every connection, in the pipeline and the
dashboard, also waits up to 10 seconds for a lock to clear instead of failing at once (`load.open_db`). A run
whose process disappears while marked running (killed or crashed) is shown as **interrupted**.

![Pipeline tab during a real full run: extract running, later stages not reached](images/pipeline-monitor-running.png)

### 8.3 Idempotency proof

A second run must change nothing. `src/quality/idempotency.py` computes a fingerprint of every warehouse
table: the row count and the sum of a hash of every whole row. Any inserted, deleted or changed row, even a
changed timestamp, changes the fingerprint. Only `run_log` and `run_stage` (which grow by design) and the
"last seen" columns of `quarantine` are left out.

`tests/test_idempotency.py` runs the whole pipeline twice and compares fingerprints, in two cases: full run
then full run, and full run then incremental run. It does this on a small hand-made project (always, also
in CI) and on the real raw files (40,618 price facts): **0 differences**. Making the marts pass this test
required rounding their values to 9 decimals, because floating-point sums changed in the last digits
between runs.

### 8.4 Continuous integration

`.github/workflows/ci.yml` runs on every push and every pull request. It needs no secrets and never calls the
data sources, so it also works on pull requests and cannot fail because a source is down. Two jobs run in
parallel:

1. **Unit tests** on Python 3.11 and 3.13, the oldest and newest versions the README supports
   (`python -m pytest`: 173 tests pass and one is skipped because it needs the real raw files). The test report is kept as
   an artifact.
2. **End-to-end run** of the real pipeline command on a small hand-made data set:
   - `scripts/ci_fixture_data.py` writes 5 raw files (88 records) shaped exactly like the extractors' output:
     WFP prices for Beirut and Akkar with the old basket in Jan 2019, both baskets at the Oct 2022 link and the
     new basket in Nov 2022, RTP rates, both World Bank indicators and one IPC analysis. One WFP row and one IPC
     area are wrong on purpose, so the data tests must quarantine them;
   - `python run_pipeline.py --full --skip-extract` runs every stage except the download (`--skip-extract`, added
     for CI and offline demos, records the extract stage with 0 rows);
   - a second run must leave every table's fingerprint unchanged (section 8.3);
   - `ci_fixture_data.py --check` compares the warehouse with the numbers the data was designed to give: an LBP
     basket index of 100, 200 at the link and 300 a month later (chain-linked) in both districts, 1 WFP row
     quarantined by T3 and 7 IPC rows by T15, 54 price facts and 14 IPC facts;
   - `scripts/ci_dashboard_check.py` builds both dashboard pages and calls every callback on that warehouse.

The run summary (`src.load.run_summary`) is written to the job page, and the logs are kept if a step fails.
A new push cancels the run still going for the previous push on the same branch.

Running these exact steps on fresh Python 3.11 and 3.13 installs before the first push caught a real problem:
when the `--skip-extract` option was added, one monitor test replaced `run_stages` with a stub that took
positional arguments only, and the new keyword argument made it fail. It was fixed before reaching `main`.
The extractors' network code is not exercised in CI; it is covered by unit tests with fake HTTP sessions, and the
real extraction runs in the scheduled workflow (8.1).

### 8.5 NoSQL (bonus)

The HAPI IPC source is semi-structured: each API page is a JSON document holding a list of records whose fields
change with the level of the area (national rows have no district, merged areas share a placeholder code).
`src/nosql/mongo_ipc.py` stores these raw pages in MongoDB and answers one question with an aggregation
pipeline, independently of the warehouse.

**Storage.** Every HAPI page listed in the raw manifest becomes one document of the collection
`hapi_ipc_pages`, exactly as the API returned it (`{"data": [...]}`), with a `_meta` block copied from the
manifest (file, page, URL with the key removed, retrieval time, record count, SHA-256). The document `_id` is
the raw file path, and pages are written with upserts (`ReplaceOne(..., upsert=True)`), so loading the same
files twice replaces each page with itself: the second load reports 0 inserted, 2 replaced, still 2 pages.
Pages from every pull are kept, as in the raw layer.

**Question.** *What share of Lebanon's analysed population is in IPC Phase 3+ (crisis or worse) in each
analysis?* The pipeline (`NATIONAL_PHASE3_PIPELINE`):

1. `$unwind` the records of each page and `$match` the national ones (`admin_level` 0);
2. `$sort` newest pull first and `$group` by the record's key with `$first`: one version of each record, the
   latest. Pulls overlap because the HAPI watermark re-reads the latest analysis every run (D15), so without
   this step a revised analysis would be counted twice;
3. `$group` by analysis (period start and type): the population in phases 3, 4 and 5 summed with `$cond`, the
   population analysed taken from the `all` row;
4. `$project` the share (`$divide`) and `$sort` by period.

This is the same definition as BR5, computed from the raw documents instead of the fact table, so the result
doubles as a check of the whole SQL path. On the Nov 22 raw pages (2 pages, 1,721 records) it returns 13
analyses, from 37.0 % in Phase 3+ (Sep-Dec 2022) to 20.9 % (Sep 2026-Feb 2027, current) and 23.9 % projected
for Mar-Jul 2027, and **all 13 shares are identical to `mart_ipc_share`** (largest difference 5e-10, from the
mart's rounding to 9 decimals).

MongoDB is deliberately not a stage of `run_pipeline.py`: the pipeline must run by following the README
without a database server. The command is `python -m src.nosql.mongo_ipc` (URI from `MONGO_URI` in `.env`).
The 5 unit tests use `mongomock`, an in-memory imitation of MongoDB that runs the same aggregation pipeline,
so they need no server and also run in CI.

---

## 9. Contributions

> To be written in `docs/report-final` (Reem), from the pull-request history.

---

## 10. Use of AI tools

> To be written in `docs/report-final` (Reem).
