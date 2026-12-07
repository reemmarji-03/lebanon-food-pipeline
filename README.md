# Lebanese Food Price Pipeline

DSC 620 Data Engineering, Lebanese American University · Pair project by **Reem Marji** and **Karim Hallal**

A data pipeline that follows Lebanese food prices since 2019 through to acute food insecurity:
it extracts four public sources, keeps the raw data untouched, stages, tests and models it in
DuckDB, and answers the question in a Dash dashboard. One command runs everything.

![Dashboard](docs/images/dashboard.png)

**Headline (Nov 2026 data):** the basket costs about **77 times** its Jan 2019 price in LBP, but only about
**30 % more** in US dollars at the market rate. Across districts, a steeper rise in food prices was *not*
clearly linked to a larger share of people in IPC Phase 3+ (correlation 0.07 over 60 district-analyses).

Plan and decisions: [docs/plan.md](docs/plan.md) ·
Techniques explained: [docs/concepts.md](docs/concepts.md) · Profiling: [docs/profiling/](docs/profiling/)

## Question

**Since 2019, how much more does a basic food basket cost in each Lebanese district and
governorate, in LBP and in USD, and are the districts where food became least affordable the
ones with the largest share of people in acute food insecurity (IPC Phase 3+)?**

| # | Sub-question | Answer on the dashboard |
|---|---|---|
| Q1 | How much did the basket cost rise since Jan 2019, in LBP and USD? | Basket index (Jan 2019 = 100), LBP/USD toggle, headline x-fold rise |
| Q2 | Did food prices follow the currency or general inflation? | Food index vs market exchange-rate index vs CPI index |
| Q3 | Which governorates, districts and commodities rose most? | Ranked bars, % change since 2019 in USD |
| Q4 | Do the districts with the steepest rise have the most people in IPC Phase 3+? | Scatter, one dot per district per IPC analysis, with a governorate map |
| Q5 | How did the national Phase 3+ share move against the basket cost? | Phase 3+ share over IPC periods (projections dashed) |

**Users:** NGO and WFP analysts sizing cash assistance, targeting teams choosing where to send
it, programme managers choosing the transfer currency, and journalists and economists explaining
the crisis. Q4 shows an association, not a cause.

## Sources

| Source | Type and access | Key | Updates | Extraction | Terms |
|---|---|---|---|---|---|
| [WFP food prices for Lebanon](https://data.humdata.org/dataset/wfp-food-prices-for-lebanon) | File (CSV) located through the HDX CKAN API | None | Monthly, recent months revised | Incremental: watermark on month + 3-month overlap | HDX open licence |
| [World Bank Indicators API](https://datahelpdesk.worldbank.org/knowledgebase/articles/889392) `FP.CPI.TOTL.ZG`, `PA.NUS.FCRF` | API (JSON), page / per_page | None | Yearly | Full reload | CC BY 4.0 |
| [World Bank Real Time Prices, Lebanon](https://data.humdata.org/dataset/lebanon-real-time-prices) (exchange-rate file) | File (CSV) located through the HDX CKAN API | None | Every 14 days | Incremental: watermark on month + overlap | CC BY |
| [IPC acute food insecurity via HDX HAPI](https://hapi.humdata.org/docs) `/api/v2/food-security-nutrition-poverty/food-security` | API (JSON), limit / offset | `HAPI_APP_IDENTIFIER` in `.env` | A few analyses a year | Incremental: watermark on analysis start + upsert | IPC data via HDX, cited |

The official exchange rate stayed near 1,507.5 LBP/USD long after the market rate multiplied,
so it is shown as context only; every USD price uses the RTP market rate.

## Architecture

![Pipeline architecture](docs/architecture.png)

ELT, run end to end by `python run_pipeline.py` (stops at the first failing stage, exit code 1):

1. **Extract → raw.** Each response is saved exactly as received to `data/raw/<source>/<date>/`
   with a manifest line (source, URL, time, record count, SHA-256). Raw files are never edited.
2. **Staging.** One staging table per source (`stg_wfp`, `stg_rtp_fx`, `stg_worldbank`, `stg_ipc`); seeds
   map commodities, markets and IPC areas to shared keys (district P-codes).
3. **Data tests.** T1–T15 run on every run; failing rows go to `quarantine` with the test id and reason,
   and rows staged = rows passed + rows quarantined.
4. **Load.** Star schema in DuckDB: `fact_price` (commodity × market × month) and `fact_food_insecurity`
   (IPC analysis × area × phase), with `dim_date`, `dim_geography`, `dim_commodity`, `dim_ipc_analysis` and
   `ind_year`. Dimensions are rebuilt, facts upserted: a second run changes nothing.
5. **Marts.** Rules BR4–BR8 build `mart_basket_index`, `mart_ipc_share` and `mart_affordability_vs_ipc`.
6. **Watermark.** Saved only after everything above succeeded.

The Dash app reads only the warehouse.

**Extensions:** weekly scheduled runs on GitHub Actions with a run log and job summary, continuous
integration, and MongoDB for the raw HAPI pages (bonus). Details: [How to run](#how-to-run) below.

## Repository layout

```
run_pipeline.py        one command: extract, transform, test, load
config/basket.yml      basket items, thresholds, overlap windows
src/extract/           common.py, wfp.py, worldbank.py, rtp_fx.py, hapi_ipc.py, watermark.py
src/transform/         stg_wfp.py, stg_worldbank.py, stg_rtp_fx.py, stg_ipc.py, rules.py, marts.py
src/quality/           tests.py (data tests T1–T15), quarantine.py, idempotency.py, alerts.py, drills.py
src/load/              schema.sql, load.py, run_log.py, run_summary.py
src/nosql/             mongo_ipc.py (bonus)
seeds/                 map_commodity.csv, map_market.csv, map_ipc_area.csv, crisis_events.csv, units.csv
dashboard/             app.py (Dash application), data.py (read-only warehouse queries), monitor.py,
                       quality_ui.py (alerts, data tests), drills_ui.py (failure drills), assets/
tests/                 pytest unit tests and small fixtures
scripts/               proof_of_sources.py (proposal), profile_sources.py
docs/                  plan, concepts, STATUS, profiling notes, architecture diagram, images/
.github/workflows/     ci.yml, daily.yml
```

## How to run

Requires **Python 3.11–3.13** (the pinned pandas and DuckDB versions have no builds for 3.14 yet) and git.
No database server is needed: the warehouse is a single DuckDB file.

**1. Get the code and install**

```bash
git clone https://github.com/reemmarji-03/lebanon-food-pipeline.git
cd lebanon-food-pipeline
python3 --version                                        # must be 3.11, 3.12 or 3.13
python3 -m venv .venv
source .venv/bin/activate                                # Windows: .venv\Scripts\activate
pip install -r requirements.txt
```

**2. Add your two settings.** Copy the template and fill it in:

```bash
cp .env.example .env                                     # Windows: copy .env.example .env
```

- `CONTACT_EMAIL`: your email. It is sent in the User-Agent header so the data providers can reach you.
- `HAPI_APP_IDENTIFIER`: a free key for HDX HAPI. Generate it once by opening
  `https://hapi.humdata.org/api/v2/encode_app_identifier?application=lebanon-food-pipeline&email=<your email>`
  in a browser (or with the "encode_app_identifier" form in the [HAPI docs](https://hapi.humdata.org/docs))
  and paste the `encoded_app_identifier` value it returns.

Never commit `.env`, `data/`, `*.duckdb` or `logs/` (all are in `.gitignore`).

**3. Run the pipeline, then the dashboard**

```bash
python run_pipeline.py --full     # first run: downloads everything (about 7 MB, under a minute)
python dashboard/app.py           # open http://127.0.0.1:8050 ; stop with Ctrl+C
```

The run prints each stage and ends with `pipeline done: ...`; its log is in `logs/`. After that, a plain
`python run_pipeline.py` is incremental and fetches only what is new.

The dashboard shows only the results. The pipeline side is on a separate page, **Data engineering**
(the **Pipeline** button at the top right, or http://127.0.0.1:8050/engineering), with four tabs:

- **Pipeline:** a live monitor. The six stages as coloured boxes (green done, amber running, red failed, grey not
  reached) with rows, seconds and the error; the log as it is written; watermarks and raw files; run history; and
  **Run now** / **Full run** buttons that start the pipeline in the background (one run at a time). On a fresh
  clone with no warehouse yet, start the first run here.
- **Alerts & checks:** the current alerts (see *Alerts* below) and every data test T1–T15 of the latest run: its
  severity, pass/fail badge, failing rows, detail, and the change since the previous comparable run.
- **Failure drills:** break the pipeline on purpose and watch it cope (see *Failure drills* below). Each card has a
  **Run drill** button; the drill's phases, its pipeline run, its log and the final checklist update live.
- **Health:** the last runs from `run_log` and the rows held in quarantine, by data test.

Both pages show an **alert bar** at the top when something needs attention: red for critical, amber for a
warning, blue while a run is going. The engineering page also shows a green bar when all is clear.

**4. Run the tests**

```bash
pytest                            # 201 tests, no network needed; one test uses data/raw and skips without it
```

**Troubleshooting**

| Symptom | Fix |
| --- | --- |
| `pip install` fails building pandas or duckdb | You are on Python 3.14; create the venv with 3.13 |
| `HAPI_APP_IDENTIFIER is not set in .env` | Fill in `.env` (step 2); the file must be in the project folder |
| `NoDataResponse: ... answered 202 Accepted` | HDX was busy and sent no file after five tries; run again later |
| Dashboard says the warehouse is missing, or a `mart_*` table does not exist | Run `python run_pipeline.py --full` first (or `python -m src.transform.marts` to rebuild only the marts) |
| Dashboard errors while the pipeline runs | DuckDB allows one writer; reload the page when the run has finished |

### Incremental and full runs

By default `python run_pipeline.py` is **incremental**: it fetches only what changed since the last
run. `--full` ignores that state and fetches everything again.

| Source | Incremental run (default) | `--full` |
| --- | --- | --- |
| WFP prices and markets, RTP exchange rate | Skips the download when HDX reports the same `last_modified` date as last time (kept in `data/state/hdx_last_modified.json`); the run reports 0 records. Staging keeps only the months from the saved watermark minus 3 (`data/state/watermarks.json`); older months stay in the warehouse | Always downloads the files and stages every month |
| HAPI IPC | Asks only for analyses starting on or after the saved watermark (the latest *current* analysis loaded); everything if none is saved yet | Fetches every analysis |
| World Bank | Always a full reload (two small indicators) | Same |

A run that reports **0 records for WFP or RTP is normal**: the source has not been updated since the
last download, and the earlier raw files in `data/raw/` are still used. Each download is saved as a new
file and nothing is overwritten.

Use `--full` for the first run on a new machine, after deleting or losing files in `data/raw/`, when a
source may have changed without HDX updating its date, or to rebuild everything from scratch before a
demo.

`--skip-extract` downloads nothing and runs the other stages on the raw files already in `data/raw/` (useful
offline, when a source is down, or to rebuild the warehouse after changing a rule). The extract stage is still
recorded, with 0 rows. CI uses it on a small hand-made data set. Deleting raw files alone does not trigger a new download, because the skip decision reads the state
files, not `data/raw/`.

Every run logs to the console and to `logs/pipeline_<UTC time>.log`, and records itself in the warehouse:
one `run_log` row (start, end, status, rows extracted, loaded and quarantined, error) and one `run_stage` row
per stage (extract, staging, tests, load, watermark). If a source fails, the others still run, but the
pipeline exits with status 1 and stops before the later stages; watermarks move only after a successful load.

```sql
SELECT run_id, status, rows_extracted, rows_loaded, rows_quarantined, error FROM run_log ORDER BY run_id DESC;
```

**A second run changes nothing.** `pytest tests/test_idempotency.py` runs the whole pipeline twice and compares
a fingerprint (row count and row-hash checksum) of every warehouse table. To see it on your own warehouse:

```bash
python run_pipeline.py && python -m src.quality.idempotency     # note the numbers
python run_pipeline.py && python -m src.quality.idempotency     # same numbers
```

`--sources worldbank,hapi_ipc` downloads only the listed sources (from `wfp`, `rtp_fx`, `worldbank`, `hapi_ipc`)
and uses the raw files already on disk for the others.

### Alerts

After every run (success or failure) the pipeline evaluates the warehouse and writes `logs/alerts.json`, logs each
alert, and shows them on the dashboard. Run `python -m src.quality.alerts` to see them in the terminal.

| Level | When |
| --- | --- |
| critical | the last run failed (with the stage and error), or a *stop* test failed so nothing was loaded |
| warning | a quarantine or warn count grew since the previous run of the same kind (full vs incremental); no successful run yet; the last success is over 8 days old (the schedule is weekly); the newest food price is over 6 months old |
| info | a known, unchanged issue (for example T15: rows already in quarantine last time) |

Known issues stay *info* so that a real change stands out. Every data test result of every run is kept in the
`data_test_result` table. To get critical and warning alerts in a chat, set `ALERT_WEBHOOK_URL` in `.env` to a
Slack or Discord incoming-webhook URL; a webhook that cannot be reached is logged and never fails the run.

### Failure drills

A drill breaks the pipeline on purpose and checks that every safeguard works. It runs the real
`run_pipeline.py` on a **sandbox copy** of your raw files in `data/drills/<drill>/` (through the
`PIPELINE_DATA_DIR` and `PIPELINE_LOGS_DIR` variables): your warehouse, watermarks, logs and alerts are never
touched, and no network is needed. Each drill prepares the sandbox, makes two healthy runs, plants the fault,
runs again and verifies the result.

| Drill | Fault | The pipeline must |
| --- | --- | --- |
| `source_down` | the World Bank API address points at a closed port | retry with backoff (1, 2, 4, 8 s), fail the extract stage, change nothing, raise a critical alert |
| `bad_rows` | a new WFP file with a price 1,000x too high, a missing price, a negative price, an unknown unit and an unknown market | quarantine each row with the right test and reason, keep rows in = passed + quarantined, finish the run, raise a warning |
| `volume_drop` | a new WFP file with half the rows | stop at the tests stage (T7), load nothing, raise a critical alert |
| `schema_change` | a new WFP file with `price` renamed to `value` | stop at staging with "the source changed its format", load nothing, raise a critical alert |

```bash
python -m src.quality.drills --list          # describe them
python -m src.quality.drills --all           # run all four (about a minute); exit code 1 if a safeguard failed
python -m src.quality.drills bad_rows        # one drill
```

Or use the **Failure drills** tab. Without your own raw files, drills use the small CI data set. CI runs all
four on every push.

### Scheduled run (GitHub Actions)

`.github/workflows/daily.yml` runs `python run_pipeline.py` (incremental) every Monday at 04:17 UTC, and on demand
from the repository's **Actions** tab (**scheduled pipeline -> Run workflow**, with an optional full run). Weekly
is enough: the sources update monthly at most. To stop the schedule, use **Disable workflow** on that page.

- `data/` (raw files and manifest, state files, warehouse) is restored from the Actions cache of the last
  **successful** run and saved again only if the run succeeds, so a failed run is never the next run's starting
  point. With no cache (first run, or none used for 7 days) the run extracts everything.
- The job page shows a summary of the run and each stage (`python -m src.load.run_summary`, which also works
  locally). The log and the warehouse are uploaded as the artifact `pipeline-<run id>` (kept 14 days).
- A failed run fails the job (exit code 1), and GitHub emails the person whose commit last changed the schedule.
- Repository secrets needed (Settings -> Secrets and variables -> Actions): `HAPI_APP_IDENTIFIER` and
  `CONTACT_EMAIL`. They are masked in the logs.
- GitHub runs schedules only from `main`, may start them a few minutes late, and turns them off after 60 days
  without activity in the repository.

### Continuous integration (GitHub Actions)

`.github/workflows/ci.yml` runs on every push and pull request, with no secrets and no network to the sources:

- **Unit tests** (`python -m pytest`) on Python 3.11 and 3.13, the oldest and newest supported versions.
- **End-to-end run** on a small hand-made raw data set (`python scripts/ci_fixture_data.py`): the real command
  `python run_pipeline.py --full --skip-extract`, then a second run that must leave every table unchanged, then
  `python scripts/ci_fixture_data.py --check` (basket index, quarantine and fact counts as designed) and
  `python scripts/ci_dashboard_check.py` (both dashboard pages and every callback on the new warehouse), and
  finally `python -m src.quality.drills --all` (the four failure drills above).

Results show as a check on each commit and pull request (Actions tab for details, with a run summary). To run the
same end-to-end job locally, use a **fresh clone** (the data script refuses to touch an existing `data/raw/`):

```bash
python scripts/ci_fixture_data.py && python run_pipeline.py --full --skip-extract && python scripts/ci_fixture_data.py --check
```

### MongoDB (bonus, optional)

Not needed for the pipeline or the dashboard. With a MongoDB server running (MongoDB Community Server, or
`docker run -d -p 27017:27017 --name mongo mongo:7`):

```bash
python -m src.nosql.mongo_ipc        # loads the raw HAPI pages, prints the Phase 3+ share per analysis
```

It stores every raw HAPI page from `data/raw/manifest.csv` in `lebanon_food.hapi_ipc_pages` (re-running replaces
the pages, never duplicates them), runs one aggregation pipeline, and compares the answer with the warehouse
(`mart_ipc_share`). The URI comes from `MONGO_URI` in `.env` (default `mongodb://localhost:27017`); without a
server it says so and exits. Its tests use `mongomock`, so `pytest` never needs a server.


