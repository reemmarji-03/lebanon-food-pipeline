# Lebanese Food Price Pipeline – Data Engineering Concepts

Each concept in our pipeline: what it is, where it sits in our code, and why we use it. Both of us must be able to explain every part, so read all of it, not just your own modules.

## 1. The big picture: ELT and the three layers

**ETL vs ELT.** Both use the same three verbs: extract, transform, load. ETL transforms before loading, so only the cleaned version is kept. ELT loads the raw data first and transforms it inside the warehouse. We use ELT: the raw files stay on disk, so when a rule changes (a new basket item, a fixed unit conversion), we re-run the transformation instead of re-downloading months of data.

**The three layers.** Data moves in one direction only, and each layer is rebuilt from the one before by code:

1. **Raw** (`data/raw/`): files exactly as the sources sent them. Never edited.
2. **Staging** (`stg_*` tables): one per source, cleaned but at the same grain as the source.
3. **Marts / warehouse** (`fact_*`, `dim_*`, `mart_*`): joined, modelled, ready for the dashboard.

The same idea is sometimes called bronze, silver and gold.

**Batch, not streaming.** Our sources change monthly or every few weeks, and no user needs an answer within seconds, so a daily batch run is enough. Streaming is only worth its complexity when someone must react in real time.

## 2. Extraction: raw data, HTTP, retries, rate limits, secrets

**Keep the raw response.** Each extractor saves the response before parsing it. If a number on the dashboard is disputed, the raw file settles it, and a parsing bug can be fixed without calling the API again.

**The manifest.** Every saved file gets a line in `manifest.csv`: source, URL, time, record count and a SHA-256 hash of the bytes. The hash shows when a source re-publishes a file under the same name with different contents. Test T7 uses the record counts to catch a source that suddenly shrinks.

**HTTP status codes tell you what to do.**

| Code | Meaning | What our client does |
| --- | --- | --- |
| 200 | OK | Save and parse |
| 400, 401, 403, 404 | Our request is wrong (bad parameter, missing or wrong key) | Fail with the server's message; retrying will never fix it |
| 429 | Too many requests (rate limit) | Wait (the `Retry-After` header if present), then retry |
| 500, 502, 503, 504 | The server had a problem | Retry with backoff |

**Retry with exponential backoff.** After a temporary failure, wait 1 s, then 2 s, then 4 s, up to a maximum number of tries. Waiting longer each time gives a struggling server room to recover instead of hammering it. This lives in `src/extract/common.py`.

**Rate limits and politeness.** A rate limit is the maximum number of requests per time window; it counts requests, not records, so large pages mean fewer requests. We also send an honest User-Agent (project name and contact email) and pause briefly between pages.

**Secrets in `.env`.** HAPI needs an `app_identifier` (a base64 encoding of an app name and email). It lives in `.env`, which `.gitignore` excludes; the code reads it with `os.environ["HAPI_APP_IDENTIFIER"]`; `.env.example` lists the variable name with no value so a new user knows what to set. In GitHub Actions the same value is a repository secret. A committed key costs 10 points.

## 3. Pagination: World Bank and HAPI

**What it is.** An API rarely returns thousands of records in one response. It returns one page and expects you to ask for the next until there are none left. Fetching a dataset therefore means a loop.

**Two styles.** *Offset* paging asks for records by position ("give me 1,000 records starting at record 2,000"). *Cursor* paging returns a bookmark with each page ("continue after this id"). Offset is simpler but can skip or repeat records if the data changes while you page; cursor paging cannot. Both our APIs use offset-style paging, and our data changes rarely, so the risk is small, and deduplication on keys (T14) catches any repeat.

**World Bank: `page` and `per_page`.** The response is a list of two items: metadata (`page`, `pages`, `per_page`, `total`) and the records. We loop from page 1 to `pages`.

**HAPI: `limit` and `offset`.** No page count is given, so we ask for `limit=1000` at `offset=0`, `1000`, `2000`… and stop when a page returns fewer than `limit` records. For Lebanon IPC this was 1,721 records in two pages.

```python
def fetch_all(url, params, limit=1000):
    offset, pages = 0, []
    while True:
        page = get(url, {**params, "limit": limit, "offset": offset})
        save_raw(page)                       # raw first, parse later
        rows = page.json()["data"]
        pages.extend(rows)
        if len(rows) < limit:                # last page
            return pages
        offset += limit
        time.sleep(0.5)                      # politeness
```

Each page is saved as its own raw file, so a crash halfway through loses nothing already fetched.

## 4. Incremental extraction: watermarks and overlap

**Full vs incremental.** A full extraction pulls everything every run: simple, but slow and wasteful as data grows. An incremental extraction pulls only what is new since last time.

**The watermark (high-water mark).** The largest value seen last run, stored in `data/state/watermarks.json`: the latest month for WFP and RTP, the latest *current* analysis start date for IPC (projections start months ahead, so they are left out). The next run asks only for records after it.

**The overlap window.** We deliberately go back a little before the watermark: 3 months for WFP and RTP, because WFP revises recent months. Re-reading a few rows is safe only because loading is idempotent (section 8); missing a revised month would be a silent error.

**Write the watermark after the load, never before.** If the watermark moved and the load then failed, those records would never be fetched again: no error, just a permanent gap. So `watermark.py` saves it only once the load has succeeded.

**Incremental for a file.** WFP and RTP are single CSVs, so we download the file but load only months at or after the watermark minus the overlap. We first check the HDX resource's `last_modified` date and skip the download if it has not changed.

**The known limit.** A watermark cannot see deletions: a row removed at the source stays in our warehouse. For our sources that is acceptable (prices are not deleted), and we say so in the report.

## 5. Transformation: profiling, staging, mapping, business rules

**Profiling: measure before you transform.** For each source we record column types, null counts, distinct values, ranges and duplicates (`docs/profiling/`). Every cleaning step must answer a problem profiling found; for example, the 28 duplicate IPC keys and the mixed WFP units.

**The staging layer: six steps, always in this order.** One staging table per source, same grain as the source:

1. **Rename** to clear, consistent names (`admin1` → `governorate_name`).
2. **Cast** to real types (text dates → dates, text prices → numbers). Casting comes before comparing.
3. **Standardise** values (one spelling per market, unit codes upper-case). Standardising comes before counting.
4. **Placeholders → NULL.** A placeholder that looks like a real value is worse than an empty cell, because averages include it. Example: IPC's `LBN-XXX-XXX` code becomes NULL plus a flag.
5. **Keep the latest version** of each record when a source re-issues it.
6. **Flag invalid rows, never delete them.** An `is_valid` flag and a reason; the data tests decide what is quarantined.

Joins and aggregations do not belong in staging; they happen in the marts.

**Mapping tables and P-codes.** Sources name the same thing differently ("Baalbek-El Hermel" vs "Baalbek & El Hermel"). Small hand-checked CSVs in `seeds/` map each source name to one key. For places we use **P-codes**, the official humanitarian codes (LB11 = Beirut district), so joins work on codes, not spellings.

**Conformed dimensions.** `dim_date` and `dim_geography` are shared by both facts, so "district X in month Y" means the same thing on the price side and the IPC side.

**Business rules.** Definitions written once as code and documented (BR1–BR8 in the plan). Example: the basket index only counts a district-month when at least 70 % of basket items are present, so one missing item cannot create a fake jump.

**Row counts around every join.** Before and after each join we log the counts. A join that unexpectedly grows rows means duplicate keys on one side; one that shrinks means unmatched keys. Both are reported, never hidden.

## 6. Data quality: tests, severity, quarantine

**Data tests vs unit tests.** A *data test* checks the data on every run (are keys unique? are prices positive?). A *unit test* (pytest) checks our code once, on small fixed inputs (does BR1 turn 900 G into 0.9 kg?). We need both: 15 data tests and at least 6 unit tests.

**The standard test types:** unique, not null, accepted values, range, relationships (every foreign key exists in its dimension) and row count.

**Severity: what happens when a test fails.**

| Severity | Effect | Example in our pipeline |
| --- | --- | --- |
| stop | The run halts before loading anything | Duplicate keys in `fact_price` (T1) |
| quarantine | The failing rows are set aside, the rest continues | A WFP row with an unknown unit (T4) |
| warn | Logged, nothing is removed | IPC phase fractions summing to 0.96 (T12) |

**Quarantine.** Failing rows go to a `quarantine` table with the test id, the reason, the original values and the run id. Nothing disappears silently, and the report can say exactly how many rows were set aside and why (for example, "Rachaya & Hasbaya: area spans two governorates").

**Row accounting.** Every run checks rows in = rows loaded + rows quarantined, and writes those three numbers to `run_log`. The dashboard's health tab shows them.

## 7. Modelling: star schema, grain, facts and dimensions

**Fact table.** Holds the measurements: numbers you add up or average (a price, a population count), plus keys pointing to dimensions. Our main fact is `fact_price`.

**Dimension table.** Holds the descriptive context you filter and group by: which commodity, which district and governorate, which month. Ours: `dim_date`, `dim_commodity`, `dim_geography`, `dim_ipc_analysis`.

**Star schema.** One fact in the middle with its dimensions around it, joined by keys. It keeps dashboard queries simple: join the fact to the dimensions you need, group, aggregate.

**Grain: the most important sentence in the model.** The grain says what one row of the fact means. Ours: *one observed price per commodity, market and month*. Everything follows from it: the primary key (commodity, market, month), what counts as a duplicate (T1), and why several WFP rows for one key are reduced to their median first (D7). If you cannot state the grain in one sentence, the model is not finished.

**Why IPC has its own fact.** An IPC row describes an analysis period for an area (for example Oct–Nov 2024 for Akkar), not a month for a market. Forcing it into `fact_price` would mean inventing monthly values. So `fact_food_insecurity` has its own grain (area, period, type, phase) and shares `dim_date` and `dim_geography`. Two facts sharing dimensions is called a *constellation* (or galaxy) schema; `fact_price` remains the star schema the brief asks for.

**Side tables at a different grain.** World Bank indicators are yearly and national, so they sit in `ind_year` and are joined by year. We never pretend a yearly value is a monthly one.

## 8. DuckDB and idempotent loading

**What DuckDB is.** An analytical SQL database that runs inside our Python process: no server to install or start, and the whole warehouse is one file (`warehouse.duckdb`). It stores data by column and processes it in batches, which makes aggregations (averages by district and month) fast.

**Why DuckDB and not the alternatives.**

|  | DuckDB | SQLite | PostgreSQL |
| --- | --- | --- | --- |
| Runs as | Library inside Python, one file | Library inside Python, one file | Separate server |
| Built for | Analytics: scans, joins, aggregations | Transactions: many small reads and writes | Both, at scale |
| Setup for a demo or fresh clone | `pip install duckdb` | Built into Python | Install, create user, start service |
| Works with pandas | Queries DataFrames, CSV and Parquet directly | Through `to_sql` / `read_sql` | Through a driver |

Our workload is analytical (scan prices, group, average) and must run from a fresh clone with one command, so DuckDB fits best.

**Idempotent loading.** Running the load twice must give exactly the same tables, because pipelines fail and get re-run, and our overlap window re-reads rows on purpose. Two techniques:

- **Rebuild:** dimensions and marts are recreated each run with `CREATE OR REPLACE TABLE … AS SELECT …`.
- **Upsert on the key:** facts have primary keys, and `INSERT OR REPLACE` updates a row whose key already exists instead of adding a second one. That is how a revised WFP month or IPC analysis replaces its old version.

The opposite, a plain `INSERT` (append), duplicates every row on each re-run. `tests/test_idempotency.py` proves ours does not: it runs the pipeline twice and compares row counts and table checksums.

## 9. Running it: orchestration, scheduling, CI, MongoDB, Dash

**Orchestration: one command.** `run_pipeline.py` calls every step in order (extract, stage, test, load, marts), stops on a `stop` failure, writes a log file in `logs/` and one row in `run_log` (start, end, status, rows extracted, loaded, quarantined). Anyone can rebuild everything from a fresh clone with `python run_pipeline.py`.

**Logging.** Python's `logging` module, one line per step with counts and timings. When something breaks at 3 AM in a scheduled run, the log is the only witness.

**Scheduling with GitHub Actions.** A workflow file (`.github/workflows/daily.yml`) with a `schedule: cron` trigger runs the pipeline on GitHub's machines every day. Cron times are in UTC. Secrets such as the HAPI identifier come from the repository's encrypted secrets, never from a file.

**Continuous integration (CI).** A second workflow (`ci.yml`) runs on every push: it installs the requirements, runs `pytest`, and runs the pipeline end to end on small fixture files. A red cross on a pull request means something broke before it reaches `main`.

**MongoDB (bonus).** A document database: it stores JSON documents as they come, without a fixed schema. HAPI already returns JSON, so each raw page goes into a `hapi_ipc` collection. An *aggregation pipeline* is a list of stages run inside MongoDB, here `$match` (current analyses, phase 3+, national) → `$group` (by period) → `$sort`, answering "national Phase 3+ share per analysis" without SQL.

**Dash.** A Python framework for web dashboards built on Plotly. The *layout* lists the components (dropdowns, graphs); a *callback* is a function decorated with `@app.callback(Output(...), Input(...))` that Dash re-runs whenever an input changes, returning a new figure. Our filters and the click-to-drill-down are callbacks. The app reads only the warehouse, never raw files.

## 10. Questions the instructor may ask, with short answers

| Question | Short answer |
| --- | --- |
| Why ELT and not ETL? | We keep the raw data, so a changed rule is a re-run, not a re-download. |
| What happens if the pipeline crashes halfway and you re-run it? | Raw pages already saved are kept; the watermark did not move because the load never finished; the load is idempotent, so the re-run gives the same tables. |
| Why is the watermark saved after the load? | Saved before, a failed load would leave a permanent, silent gap. |
| Why an overlap window if it re-reads rows? | WFP revises recent months; re-reading is safe because we upsert on keys. |
| What is the grain of your fact table? | One observed price per commodity, market and month. |
| Why two fact tables? | IPC describes periods per area, not months per market; forcing it into the price fact would invent data. |
| Why DuckDB? | Analytical workload, one file, no server, reads pandas directly. |
| Offset or cursor pagination, and what can go wrong? | Both our APIs use offset; it can skip or repeat rows if data changes mid-run, which our unique-key test catches. |
| What does your client do with a 429? A 404? | 429: wait and retry. 404: fail with the message, because retrying cannot fix our mistake. |
| Why not use the official exchange rate? | It stayed near 1,507.5 LBP per USD long after the market rate multiplied, so USD prices would be absurd. |
| How many rows did you drop, and why? | None dropped: quarantined rows are counted by reason in the report and on the health tab. |
| What can a watermark not detect? | Rows deleted at the source. |
| How do you know a second run changes nothing? | `test_idempotency.py` runs twice and compares counts and checksums; we also show it live. |
