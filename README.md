# Lebanese Food Price Pipeline

DSC 620 Data Engineering, Lebanese American University · Pair project by **Reem Marji** and **Karim Hallal**

A data pipeline that follows Lebanese food prices since 2019 through to acute food insecurity:
it extracts four public sources, keeps the raw data untouched, stages, tests and models it in
DuckDB, and answers the question in a Dash dashboard. One command runs everything.

> **Status:** scaffolding. The structure follows the project plan; modules are stubs and are
> implemented on the schedule in the plan.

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

ELT in three layers, run end to end by `python run_pipeline.py`:

```
WFP (CSV) ─┐
World Bank ┤  extract   ┌──────────────┐ transform ┌─────────┐  test   ┌──────────────┐  load  ┌───────────┐
RTP FX ────┼──────────► │  data/raw/   │ ────────► │ staging │ ──────► │  quarantine  │ ─────► │  DuckDB   │ ──► Dash
HAPI IPC ──┘            │ + manifest   │           │ stg_*   │         │  + run_log   │        │ warehouse │
                        └──────────────┘           └─────────┘         └──────────────┘        └───────────┘
```

1. **Extract → raw.** Each response is saved exactly as received to `data/raw/<source>/<date>/`
   with a manifest line (source, URL, time, record count, SHA-256).
2. **Transform → staging.** One staging table per source; seeds map commodities, markets and
   IPC areas to shared keys (district P-codes).
3. **Test.** Data tests T1–T15 run on every run with a severity (stop / quarantine / warn);
   rows in = rows loaded + rows quarantined.
4. **Load → warehouse.** `fact_price` (one observed price per commodity, market and month) and
   `fact_food_insecurity` (one row per IPC area, period, type and phase), sharing `dim_date` and
   `dim_geography`, plus `dim_commodity`, `dim_ipc_analysis`, `ind_year` and
   `mart_affordability_vs_ipc`. Loading is idempotent; watermarks are saved only after a
   successful load.
5. **Serve.** The Dash app reads only the warehouse.

**Extensions:** daily scheduled runs (GitHub Actions) with a run log, continuous integration,
and MongoDB for the raw HAPI pages (bonus).

## Repository layout

```
run_pipeline.py        one command: extract, transform, test, load
config/basket.yml      basket items, thresholds, overlap windows
src/extract/           common.py, wfp.py, worldbank.py, rtp_fx.py, hapi_ipc.py, watermark.py
src/transform/         stg_wfp.py, stg_worldbank.py, stg_rtp_fx.py, stg_ipc.py, rules.py, marts.py
src/quality/           tests.py (data tests T1–T15), quarantine.py
src/load/              schema.sql, load.py, run_log.py, run_summary.py
src/nosql/             mongo_ipc.py (bonus)
seeds/                 map_commodity.csv, map_market.csv, map_ipc_area.csv, crisis_events.csv, units.csv
dashboard/              app.py (Dash application), data.py (read-only warehouse queries)
tests/                 pytest unit tests and small fixtures
scripts/               proof_of_sources.py (proposal: proof of access)
docs/                  plan, profiling notes, diagrams, report, slides
.github/workflows/     ci.yml, daily.yml
```

## How to run

Requires Python 3.11–3.13 (the pinned pandas and DuckDB versions have no builds for 3.14 yet).

```bash
git clone https://github.com/reemmarji-03/lebanon-food-pipeline.git
cd lebanon-food-pipeline
python -m venv .venv && source .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env                                     # fill in CONTACT_EMAIL and HAPI_APP_IDENTIFIER

python run_pipeline.py            # incremental run
python run_pipeline.py --full     # full extraction
python dashboard/app.py           # dashboard at http://127.0.0.1:8050 (after a pipeline run)
pytest                            # unit tests
```

`HAPI_APP_IDENTIFIER` is a free identifier generated once from your app name and email through
the HAPI `encode_app_identifier` endpoint (see the [HAPI docs](https://hapi.humdata.org/docs)).
Never commit `.env`, `data/`, `*.duckdb` or `logs/`.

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
demo. Deleting raw files alone does not trigger a new download, because the skip decision reads the state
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


