# Project status and handoff

We work one at a time. Whoever finishes a session updates this file in the same pull request,
then tells the other person it is their turn.

**Last updated:** Dec 7, 2026 by Reem (wrap-up) · **Target:** feature complete Dec 1, submission Dec 8, 9:00 AM

**State: complete.** All repository work is done. The report and the slides are written outside this repository
(decided Dec 7 by Reem and Karim), so `docs/report.md` was removed and there will be no `docs/report.pdf` or
`docs/slides.pdf` (change to the plan, sections 10 and 12). The only possible follow-up is optional dashboard UI
changes by Karim.

## Milestones

| Milestone | Target | State |
| --- | --- | --- |
| 1. Every source lands in `data/raw/` from one command | Sun Nov 22 | Done: `python run_pipeline.py` runs all four extractors and logs to `logs/` |
| 2. Full run loads the warehouse; a second run changes nothing | Fri Nov 27 | Done Nov 27: full run loads facts and marts; a second run changes nothing (idempotency test, real data) |
| 3. Feature complete, report and slides done, `v1.0` tagged | Tue Dec 1 | Done Dec 7: feature complete; report and slides are made outside the repository; `v1.0` tag still to be created on `main` |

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
| Basket decision (chain-linked, D2/BR4) and `config/basket.yml` | Karim | `docs/profile-sources` |
| Seeds: `units.csv`, `map_commodity.csv`, `map_market.csv`, `map_ipc_area.csv`, `crisis_events.csv`, checked against the real raw files; 7 consistency tests (`tests/test_seeds.py`) | Karim | `feat/seeds` |
| Dimension loads (`load.load_dimensions`): `dim_date`, `dim_commodity`, `dim_geography` from the seeds, rebuilt with `CREATE OR REPLACE` in one transaction, 9 unit tests | Reem | `feat/load-dims` |
| Staging: `stg_rtp_fx`, `stg_worldbank`, `stg_wfp`, `stg_ipc` (`src/transform/`), latest-raw finder (`raw.py`), rules BR1-BR3, transform stage in `run_pipeline.py`; 16 unit tests | Karim | `feat/staging`, PR #13 |
| Data tests T1-T15 and quarantine (`src/quality/tests.py`, `quarantine.py`): `run_all` after staging (quarantine + `valid_wfp` / `valid_ipc`), `check_facts` for T1/T5/T15; test stage in `run_pipeline.py`; 9 unit tests | Karim | `feat/data-tests` |
| Fact loads: `fact_price`, `fact_food_insecurity`, `dim_ipc_analysis`, `ind_year` (`load.load_facts`, `load.upsert_changed`), load stage in `run_pipeline.py`, 17 unit tests | Reem | `feat/load-facts`, PR #15 |
| Watermarks saved after a successful load (`watermark.loaded_values` / `advance`, stage 5 in `run_pipeline.py`); RTP staged from its own overlap window; 8 unit tests | Reem | `feat/watermark`, PR #16 |
| Full pipeline: five recorded stages, row accounting, `run_log` row per run and new `run_stage` table (`src/load/run_log.py`), 7 unit tests | Reem | `feat/pipeline-full`, PR #17 |
| Idempotency test: full pipeline run twice, table fingerprints compared (`tests/test_idempotency.py`, `src/quality/idempotency.py`), 5 tests incl. one on the real raw files | Reem | `test/idempotency`, PR #18 |
| Rules BR4-BR8 (`src/transform/rules.py`) and three marts (`src/transform/marts.py`: `mart_basket_index`, `mart_ipc_share`, `mart_affordability_vs_ipc`), mart stage in `run_pipeline.py` (stage 5, before the watermark); 9 unit tests | Karim | `feat/marts`, PR #19 |
| HTTP 202 / empty body treated as "no data": retried with backoff, then `common.NoDataResponse` with a clear message; 4 unit tests | Reem | `fix/http-202`, PR #20 |
| Dashboard (`dashboard/app.py`, `dashboard/data.py`): 4 stat tiles, 5 filters, charts 1-4, item treemap, governorate map, IPC phase bars, Currency tab (official vs market rate, basket at both rates), Health tab, 6 callbacks incl. click-to-filter; 8 tests | Karim | `feat/dashboard` |
| Scheduled run (`.github/workflows/daily.yml`): weekly cron, Mondays 04:17 UTC + manual run with optional `--full`, `data/` kept in the Actions cache (saved only after success), log and warehouse as artifact, job summary from `run_log` / `run_stage` (`src/load/run_summary.py`); 5 unit tests | Reem | `ci/daily` |
| README completed (dashboard screenshot, headline, architecture diagram, fresh-clone steps with HAPI key generation, troubleshooting), `docs/architecture.png` (+ editable `.svg`), `docs/report.md` with sections 2, 3, 4, 8 and placeholders for the rest, screenshots in `docs/images/` | Reem | `docs/readme-report-a` |
| Pipeline monitor: separate **Data engineering** page `/engineering` with tabs Pipeline (`dashboard/monitor.py`) and Health (moved from the results page): live stage flow, log tail, run buttons, watermarks / raw files / next schedule, run history; live status file `logs/run_status.json` (`RunTracker`); lock wait `load.open_db` used by pipeline, dashboard and run summary; `tests/conftest.py` keeps tests out of `logs/`; 21 tests | Reem | `feat/pipeline-monitor` |
| MongoDB bonus (`src/nosql/mongo_ipc.py`): raw HAPI pages as documents in `hapi_ipc_pages` (upsert by file path), aggregation pipeline for the national Phase 3+ share per analysis, cross-check with `mart_ipc_share` (13 of 13 identical); report 8.5, README section; 5 tests on `mongomock` | Karim | `feat/nosql`, PR #25 |
| CI (`.github/workflows/ci.yml`): pytest on Python 3.11 and 3.13 + end-to-end job (`scripts/ci_fixture_data.py` hand-made raw data, `run_pipeline.py --full --skip-extract` twice with fingerprints compared, `--check` of the designed numbers, `scripts/ci_dashboard_check.py`); new `--skip-extract` option; report 8.4, README section; 2 tests | Karim | `ci/tests`, PR #26 |
| Wrap-up: report and slides moved outside the repository, `docs/report.md` removed, README links updated, project marked complete | Reem | `docs/wrap-up` |
| Alerts and failure drills: `src/quality/alerts.py` (critical/warning/info after every run, `logs/alerts.json`, optional Slack/Discord webhook), `data_test_result` table (every test result of every run), schema-drift check in staging (`raw.SchemaDrift`), `--sources`, `PIPELINE_DATA_DIR` / `PIPELINE_LOGS_DIR`; `src/quality/drills.py` (source down, bad rows, half the data, renamed column, run in a sandbox and verified); dashboard alert bar on both pages and engineering tabs **Alerts & checks** and **Failure drills** (`dashboard/quality_ui.py`, `dashboard/drills_ui.py`); drills in CI; README sections; 27 tests | Karim | `feat/drills-alerts` |

## Ready next

Nothing required: the project is complete.

- Optional (Karim, only if he decides to): dashboard UI changes in `dashboard/`. Use a `feat/dashboard-...` branch,
  keep `pytest` and CI green, and add a line to "Done" here.

## Alerts and failure drills (Dec 7)

- After every run `alerts.after_run` compares the latest run with the previous run of the same kind (full or
  incremental: they test different rows) and writes `logs/alerts.json`. Unchanged known issues are info, so a new
  problem stands out. Webhook failures are logged only; alerting never changes a run's result.
- Drills run the real `run_pipeline.py` in `data/drills/<drill>/` (gitignored with `data/`): copies of the latest
  raw batches, two healthy runs, the fault, one more run, then checks (exit code, failed stage, error text,
  fact fingerprints and watermarks unchanged, quarantine reasons, row accounting, alert level). All four pass on the
  real data (about 50 s) and on the CI data set (about 40 s).
- The dashboard starts a drill as a background process (one at a time) and follows `drill.json` and the sandbox's
  `run_status.json`; the real warehouse is never opened for writing.

## CI (Dec 3, `.github/workflows/ci.yml`)

- Two jobs on every push and pull request, no secrets, no network to the sources: **unit-tests** (Python 3.11 and
  3.13, 173 tests pass, 1 skipped = the real-data idempotency test) and **end-to-end** (hand-made raw data ->
  `run_pipeline.py --full --skip-extract` -> second run, fingerprints must match -> `ci_fixture_data.py --check`
  -> `ci_dashboard_check.py` -> run summary on the job page).
- **New option `--skip-extract`** in `run_pipeline.py`: no download, the extract stage is recorded with 0 rows and
  the run uses the raw files on disk; fails clearly if there is no manifest. Passed to `run_stages` positionally
  (the monitor test stubs `run_stages` with `lambda *a`; a keyword broke it, which the simulated CI caught).
- `scripts/ci_fixture_data.py` has its own small data set (old basket Jan 2019, both baskets Oct 2022, new basket
  Nov 2022, 2 districts), separate from the idempotency test's `write_project`, so the chain-linked index is
  exercised end to end; `--check` asserts index 100/200/300 (LBP), quarantine T3 1 + T15 7, facts 54 + 14.
  It refuses to write when `data/raw/manifest.csv` exists. Simulated locally on fresh Python 3.11 and 3.13
  installs from `requirements.txt` before pushing; the first real run is on GitHub after the push.
- **Daily vs weekly (open, Reem's call):** the brief's scheduling extension says the pipeline runs "every day";
  `daily.yml` runs weekly. Changing the cron to `17 4 * * *` would match the wording, and daily runs also keep
  the 7-day Actions cache from expiring.

## MongoDB bonus (Dec 3, `src/nosql/mongo_ipc.py`)

- `python -m src.nosql.mongo_ipc` (needs a MongoDB server; `MONGO_URI` in `.env`, default `mongodb://localhost:27017`).
  Not a pipeline stage on purpose: the pipeline and the README must work without a database server.
- **Store:** one document per raw HAPI page from the manifest (all pulls), body as received + `_meta` from the
  manifest; `_id` = raw file path, `ReplaceOne(upsert=True)`: second load = 0 inserted, 2 replaced.
- **Answer:** `NATIONAL_PHASE3_PIPELINE` = `$unwind` -> national `$match` -> `$sort` newest pull + `$group`/`$first`
  per record key (latest version wins; pulls overlap because of the HAPI watermark) -> `$group` per analysis with
  `$cond` sums -> `$project` share. Same definition as BR5, from the raw documents.
- **Result (Nov 22 raw pages):** 13 analyses, 37.0 % (Sep 2022) to 20.9 % (Sep 2026) and 23.9 % projected; all 13
  equal to `mart_ipc_share` (max difference 5e-10 = the marts' 9-decimal rounding).
- Tests: `tests/test_mongo_ipc.py` (5) on `mongomock` (pinned in `requirements.txt`), skipped if it is not
  installed. **Not yet run against a real MongoDB server** (none can be installed in the assistant's sandbox):
  run it once locally and put the output in the report or the slides (both made outside the repository).

## Pipeline monitor (Nov 30, `dashboard/monitor.py`)

- **Two pages (Reem's choice, Nov 30): results and engineering kept apart.** `/` shows only the results (tabs
  Prices and hunger, Currency); `/engineering` ("Pipeline" button top right, "Dashboard" button to go
  back) has tabs **Pipeline** (the monitor) and **Health** (Karim's tab, content unchanged, moved into
  `health_tab()`). Routing: `dcc.Location` + `show_page` callback -> `page_for(pathname)`; the app now uses
  `suppress_callback_exceptions=True` because each page holds only its own components. Each page is rebuilt on
  every visit, so going back to `/` after a run shows the new data. The monitor's 1.5 s timer exists only on
  `/engineering`, so the results page does not poll.
- Results stat tile "Last successful run / N runs logged" became **"Data last refreshed"** (date of the latest
  successful run): run counts belong on the engineering page.
- No warehouse: `/` says so and links to `/engineering`, where the first run can be started.
- **Why a status file:** measured Nov 30 with DuckDB 1.1.3: while one process has the warehouse open for writing,
  another cannot open it even read-only (`IOException: Could not set lock`), and a reader blocks a writer the same
  way. Polling the warehouse during a run could have made a stage fail. So `RunTracker` mirrors every change to
  `logs/run_status.json` (atomic replace), and the live parts (banner, current flow, log) read that file and the
  log file every 1.5 s. History (run list, chart, earlier runs' flows) reads `run_log` / `run_stage` only when the
  status is not `running`.
- **`load.open_db(path, read_only, wait=10)`** (new): `duckdb.connect` that retries for up to 10 s while the file
  is locked, raises any other error at once. `load.connect`, `dashboard/data.query` and `run_summary` use it, so
  the dashboard and the pipeline no longer fail when they touch the file at the same moment.
- Run buttons: `monitor.start_run(full)` starts `python run_pipeline.py [--full]` from the project folder in its own
  process group, output discarded (the pipeline writes its own log). Refused while a run from this page is alive
  or the status file says `running` with a live process id. A `running` status whose process is gone is shown as
  **interrupted** (Ctrl+C is already recorded as failed; this catches kill -9 or a crash).
- Checked for real on Nov 30: a run started through `start_run` went extract -> ... -> watermark live and ended
  `success`; a second click was refused. Screenshots: `docs/images/pipeline-monitor.png` (idle),
  `pipeline-monitor-running.png` (real full run `20261130T110555Z` caught in extract; it then succeeded).
- **Demo idea:** to show a failure live, set a wrong `HAPI_APP_IDENTIFIER` in `.env`, click Run now: extract turns red
  with HAPI's message, later stages stay grey, watermarks do not move. Put the right value back afterwards.
- Log lines are in local time (the pipeline's log format); everything else on the tab is UTC.
- `tests/conftest.py` (new, autouse) points `common.LOGS` at a temporary folder for every test: before it, the
  tracker tests wrote `run_status.json` into the real `logs/`.

## Report and README (Nov 30, updated Dec 7)

- **Dec 7: the report and the slides are written outside this repository**, so `docs/report.md` (which had
  sections 2, 3, 4, 8 and placeholders) was removed; its content stays in the git history if needed
  (`git show d83d0ef:docs/report.md`). The README no longer links to it.
- **Images:** `docs/architecture.png` in `docs/`; everything else in
  `docs/images/` (`dashboard.png` for the README, `dashboard-full.png` whole page, `ci-run-1-first.png` and
  `ci-run-2-rerun.png` = the two GitHub runs of Nov 30). Reference them relative to the file, e.g.
  `docs/images/x.png` from the README.
- **Architecture diagram:** `docs/architecture.svg` is the source (plain SVG, editable by hand); the PNG is a
  1.5x render of it (made with headless Chrome). If you change the SVG, re-render the PNG.
- README: "Status: scaffolding" note removed; headline numbers from the Marts findings below; fresh-clone steps
  now include generating `HAPI_APP_IDENTIFIER` (`/api/v2/encode_app_identifier?application=&email=`, checked
  Nov 30) and a troubleshooting table.

## Scheduled run (Nov 30, `.github/workflows/daily.yml`)

- **Weekly, not daily (change to the plan's `ci/daily`, decided Nov 30 by Reem):** the course cares about the
  setup, not daily data, and the sources update monthly at most. File name kept as in the plan. To stop it after
  the course: Actions -> scheduled pipeline -> ... -> Disable workflow (no commit needed; re-enable the same way).
  A weekly gap can let the 7-day cache expire, so some runs may be full extractions (correct, a few minutes slower).
- Triggers: cron `17 4 * * 1` (UTC, Mondays) and **Actions -> scheduled pipeline -> Run workflow** (checkbox for a full run).
  Scheduled runs only start from `main`, so the schedule is live once this branch is merged.
- Steps: checkout, Python 3.13 + `pip install -r requirements.txt`, restore `data/` from the newest
  `pipeline-data-*` cache, `python run_pipeline.py` with the two secrets as environment variables, job summary,
  save `data/` as a new cache entry **only if the run succeeded**, upload `logs/` + `data/warehouse.duckdb`
  (artifact `pipeline-<run id>`, 14 days). `concurrency` stops two runs overlapping; 30 min timeout.
- Why the cache holds all of `data/` (about 24 MB): incremental runs need the raw files and manifest (staging reads
  the latest raw file per source), `data/state/` (watermarks, HDX `last_modified`) and the warehouse (upserts).
  Cache entries are immutable, so each run saves a new key and the next restores the newest by prefix.
- Secrets `HAPI_APP_IDENTIFIER` and `CONTACT_EMAIL` added by Reem on Nov 30 (repository secrets, masked in logs).
- **To check after merging:** run it once by hand (Actions tab -> Run workflow). The first run has no cache, so it
  is a full extraction; the second should report WFP/RTP skipped and 0 rows changed. If HDX answers 202 from
  GitHub's runners (bot protection), the run fails with `NoDataResponse`; do not work around it, note it.
- `python -m src.load.run_summary` prints the same summary locally.

## Dashboard (Nov 27, `dashboard/`)

`python dashboard/app.py` -> http://127.0.0.1:8050 . Reads only the warehouse (short read-only DuckDB connections per
query, so data is re-read on every page load and callback) plus the event labels in `seeds/crisis_events.csv`.

| Element | Reads | Notes |
| --- | --- | --- |
| Stat tiles | `mart_basket_index`, `mart_ipc_share`, `run_log` | LBP multiple and USD change vs Jan 2019, latest national Phase 3+, last successful run |
| Filters | `dim_geography`, `dim_commodity` | Governorate -> district (callback), currency LBP/USD, years (default 2019 - latest), up to 5 items |
| Chart 1 | `mart_basket_index`, `fact_price` (FX, items), `ind_year` | Basket index of the chosen area. In LBP: market exchange rate and CPI too, **all indexed Jan 2019 = 100 on one log axis** (no dual axis). Items in grey, each = 100 at its first price since 2019 (named in the legend). Crisis events as dotted lines |
| Chart 2 | `mart_basket_index` | Change since Jan 2019 at the latest month up to the end year; governorates, or the districts of the chosen governorate. Red = dearer, blue = cheaper |
| Chart 3 | `mart_affordability_vs_ipc` | One IPC analysis at a time (picker, default Sep 2022: most districts); r and n in the subtitle; chosen governorate in blue |
| Treemap | `fact_price`, `dim_commodity` | Price change per item since its first price from Jan 2019, by category; area = price multiple, colour = change (blue cheaper, red dearer). Items not priced in the last 12 months of the range are left out (count in the subtitle). Follows currency and years |
| Map | `fact_food_insecurity`, `dim_geography`, `dashboard/assets/lbn_adm1.geojson` | 9 governorate shapes (geoBoundaries LBN ADM1, CC BY 4.0, from Karim's data-viz project) shaded by Phase 3+ for the chosen analysis. **Keserwan-Jbeil** (a governorate since 2017, in the file but not in our seeds) is computed from Jbeil LB34 + Kesrwane LB35; Mount Lebanon from its other 4 districts (Sep 2022: 16 % vs 28 %). Drawn as filled polygons on lon/lat axes: **no map tiles or CDN, works offline**. Click a governorate to filter |
| Phase bars | same | IPC phases 1-5 per governorate (IPC's own colours), sorted by Phase 3+ |
| Chart 4 | `mart_ipc_share`, `mart_basket_index` | Two panels, shared time axis: national Phase 3+ per analysis period (solid = current, dashed = projection), USD basket index below |
| Currency tab | `fact_price` (FX), `ind_year`, `mart_basket_index` | Official (yearly) vs market (monthly) LBP/USD on one log axis; the national basket in USD at the market rate vs at the official rate (`index_lbp x official(2019) / official(year)`): up to 29x apart (Dec 2022). Evidence for D5 and T9 |
| Health tab | `run_log`, `quarantine` | Last 20 runs (failed in red), quarantined rows by source and test with an example reason. Reem's planned pipeline monitor can extend this tab |

- Callbacks (6): governorate -> district list; filters -> chart 1; governorate/currency/years -> chart 2;
  currency/years -> treemap; analysis + governorate -> chart 3, map and phase bars; click on a scatter point or a
  governorate shape -> sets the governorate filter (click again to clear; Keserwan-Jbeil selects Mount Lebanon).
- Figures are plain functions of DataFrames (`fig_trend`, `fig_ranked`, `fig_treemap`, `fig_scatter`,
  `fig_choropleth`, `fig_phase_bars`, `fig_national`, `fig_fx_gap`, `fig_price_gap`, `fig_quarantine`); `tests/test_dashboard.py` builds a small warehouse file and calls them and the callbacks directly.
- Not reused from the data-viz project (Nov 28 review): bars and treemaps that averaged package prices across
  different items (mixed units), the dual-axis LBP/USD chart, and charts needing data we dropped (regional inflation,
  GDP, remittances, refugees, population groups, health). The old price-gap chart claimed WFP's `usdprice` uses the
  market rate; our data shows it used the official rate until 2023, and the new chart says so.
- Design rules followed (dataviz guidance): one y-axis per chart, fixed colours (basket blue, exchange rate orange,
  CPI green), thin lines, legend under the plot, hover on every mark.
- While `run_pipeline.py` is writing, DuckDB may refuse the dashboard's read-only connection (one writer locks the
  file on Windows); reload the page after the run.

## Marts (Nov 27, `src/transform/marts.py`, BR4-BR8 in `src/transform/rules.py`)

Stage 5 of `run_pipeline.py` (`run_mart`), after the load and before the watermark. Rebuilt every run from the
**fact tables** (not `valid_*`), each table from its own `schema.sql` definition, all three in one transaction.
`python -m src.transform.marts` rebuilds them alone. Values are rounded to 9 decimals and inputs read in a fixed
order: without that, floating-point sums changed in the last digits between two runs and the idempotency test failed.

| Table | Grain | Rows (real data) | Read by |
| --- | --- | --- | --- |
| `mart_basket_index` | area x month: `index_lbp`, `index_usd` (Jan 2019 = 100), `basket` old/new, `n_items`, `n_districts` | 2,194 (22 districts, 8 governorates, national; Jan 2019 - Aug 2026) | charts 1-2 |
| `mart_ipc_share` | area x IPC analysis: Phase 3+ population, analysed, share, `n_areas`, `method` reported/rollup | 299 | chart 4, governorate map |
| `mart_affordability_vs_ipc` | district x current analysis: BR7 index, BR8 rise (fraction), BR5 share, names, period | 120 (60 with a basket index) | chart 3 |

How the rules are computed:
- **District price** = median of the district's markets (only Baabda has two). Governorate and national index =
  mean of the districts that have an index that month (BR4); `n_districts` travels with every row.
- **BR4** needs the item's own Jan 2019 price (old basket) or Oct 2022 price (new basket) in the same district,
  and >= 70 % of the basket's items (4 of 5, 6 of 8). A district with no old-basket index at the link month has no
  new-basket index either. 22 districts have a Jan 2019 base; 18 reach the Oct 2022 link.
- **BR5** from counts of phases 3 + 4 + 5 (HAPI's `3+` row only as a fallback). **BR6** governorate =
  sum over its districts **and** any merged part mapped to it, divided by the summed population analysed; the
  fact's governorate rows (merged parts) are never shown on their own. National = HAPI's national row (D14).
- **BR7** = mean monthly USD index from the month of `period_start` to the month of `period_end`; **BR8** stored as
  a fraction (0.30 = +30 % since Jan 2019). Only `current` analyses (D10).

Findings for the report (real data, Nov 27):
- **The basket costs about 77x its Jan 2019 price in LBP (national index about 7,660 in Jul 2026) but only about
  1.3x in USD (about 130).** In USD it first *fell* to 44 in Jul 2020 (shop prices lagged the currency collapse),
  was back near 100 by the Oct 2022 link, and has risen since. LBP and USD indices rank districts identically in
  any month (same exchange rate everywhere), so cross-district comparisons can use either.
- **Profiling correction:** from **Jun 2023** (not Jun 2024) WFP prices food in only 8 markets, one per governorate
  (Akkar, Baalbek, Beirut, Zahle, El Nabatieh, Baabda, Tripoli, Saida); the other 19 keep only fuel, except
  May-Jun 2024. So from Jun 2023 district indices exist for these 8 only. The national mean of the 8 stays within
  3 index points of the all-district mean before the drop, so the composition change barely moves it; the
  May -> Jun 2023 jump (82 -> 103 in USD) is in both series, so it is a real price move.
- **The main question, honestly:** across the 60 district-analyses with both values, basket rise (USD) vs Phase 3+
  share has a correlation of **0.07**; per analysis it ranges from -0.09 (Oct 2023, 8 districts) to 0.40 (Oct 2024,
  8 districts). Districts where food got dearest in dollars were not clearly the most food-insecure. Sep 2022 (20
  districts) gives 0.19. Akkar (Phase 3+ 57 %) had one of the *smallest* rises then (index 87).
- Coverage of chart 3 by analysis: Sep 2022 20 of 26 districts, May 2023 17, Oct 2023 8, Oct 2024 8, Apr 2025 7 of 16.

## Idempotency (Nov 26, `tests/test_idempotency.py`, `src/quality/idempotency.py`)

- `idempotency.fingerprint(con)` = per table (row count, sum of the hash of every whole row): any inserted, deleted
  or changed row, even a changed `run_id` or `loaded_at`, changes it. Left out by design: `run_log` and `run_stage`
  (grow per run) and `quarantine.run_id` / `quarantined_at` (refreshed to the last run that saw the problem).
  Staging tables are not compared by default (an incremental run stages only its window).
- The test runs `run_pipeline.main()` end to end twice with the extractors stubbed as "nothing new upstream" and
  compares fingerprints: full then full, and full then incremental, on a hand-made project (always runs, CI) and on
  the real `data/raw` files (skipped when absent). Temporary warehouse, state and logs: the real ones are untouched.
- Result on the real raw files: 0 differences after the second run (fact_price 40,618 rows, quarantine 196).
- Demo: `python run_pipeline.py`, then `python -m src.quality.idempotency`, run again, print again: same numbers.
- Small fix: `main()` no longer crashes when the log folder is outside the project (it printed a relative path).

## Full pipeline (Nov 26, `run_pipeline.py`, `src/load/run_log.py`)

- `python run_pipeline.py` runs five stages in order (extract, staging, tests, load, watermark) and stops at the
  first failure with exit code 1. The mart goes in as a stage between load and watermark (`run_stages`).
- **`run_log`**: one row per run, written as `running` at the start and finished as `success` or `failed` with
  `rows_extracted` (records downloaded this run; 0 when HDX was unchanged), `rows_loaded` (staged rows that passed
  the tests and went to the fact load), `rows_quarantined`, and `error` (`Type: message`). A run interrupted with
  Ctrl+C is marked `failed`, not left `running`.
- **New table `run_stage` (addition to the plan's schema, decided Nov 26):** one row per stage reached, with status,
  start/end, a row count and a one-line `detail` (or the error). The Health tab and the planned pipeline monitor read
  it to show progress and where a run failed. Stages not reached have no row.
- Row accounting: the tests stage checks rows staged = rows passed + rows quarantined and fails the run if not.
- `RunTracker` opens a short connection per write (DuckDB has one writer at a time) and never breaks the run: a
  failed bookkeeping write is only a warning.
- Tests: `tests/test_run_pipeline.py` now points `common.WAREHOUSE` at a temporary file. Before that fix, two test
  rows reached the real `run_log`; they were deleted.
- **First real end-to-end run (Nov 26, `20261126T102959Z`): success.** HDX answered normally again. WFP and RTP
  skipped (unchanged on HDX), World Bank 132 records, HAPI 112 records (only analyses from the 2026-09-01 watermark);
  staged 794, 622 passed + 102 quarantined; facts 0 written, 622 unchanged; watermarks unchanged.
- **Finding for the mart and the report:** HAPI gives district-level IPC only up to the Apr 2025 analysis (26
  districts until Dec 2024; 16 districts + 3 merged governorate rows in Apr 2025). From the Nov 2025 analysis on,
  Lebanon is reported as "Group 1" to "Group 7" with no district list, so those rows are quarantined (T15, D12) and
  only the national rows load.

## Watermarks (Nov 26, `src/extract/watermark.py`)

- Stage 5 of `run_pipeline.py` (`run_watermark`), reached only if extract, staging, tests and load all succeeded;
  a failure anywhere earlier returns before it, so the watermark never moves past data that was not loaded.
- Values are **read back from the warehouse** after the load (`watermark.loaded_values`), not from the raw files:
  `wfp` = latest month in `fact_price`; `rtp_fx` = latest month whose market rate was used in `fact_price`;
  `hapi_ipc` = latest **current** analysis `period_start` in `dim_ipc_analysis`. `advance` never moves one backwards.
- **Refinement of the plan's "watermark on analysis start" (decided Nov 26):** projections are left out of the
  HAPI watermark. A projection starts months ahead (today Mar 2027); with it as the watermark, the next current
  analysis (starting before Mar 2027) would never be fetched. Asking from the latest current start re-reads that
  analysis and its projection each run, which also picks up IPC revisions (D15, upsert).
- RTP now has its own overlap window: `stg_rtp_fx` keeps months from min(WFP window, RTP window), so every staged
  WFP month still has its rate (T8). `staging.earliest` decides; no watermark means stage everything.
- World Bank has no watermark (always a full reload, 2 indicators).
- Real data (Nov 26, offline on the Nov 22 raw files): full run saved `wfp 2026-08`, `rtp_fx 2026-08`,
  `hapi_ipc 2026-09-01`; the incremental run then staged 612 WFP rows and 4 months of rates (May-Aug 2026), loaded
  608 candidates, 0 changed, and kept all 40,618 `fact_price` rows. `--full` ignores the watermarks as before.
- On an incremental run T6 warns that `beef_canned`, `cheese_picon`, `lentils_red` have no WFP rows **in the
  window**: expected (warn only), not a mapping problem.
- Known gap: `stg_ipc.transform([])` crashes on an empty HAPI pull. It cannot happen with this watermark (the
  latest current analysis is always returned), but an empty pull would fail the run before any watermark moved.
- Your `data/state/watermarks.json` now exists, so your next `python run_pipeline.py` is incremental.

## Fact loads (Nov 25, `src/load/load.py`)

- Load stage (`run_pipeline.run_load`): `apply_schema` -> `load_dimensions` (seeds) -> `load_ind_year`
  (`stg_worldbank` as is, 66 years) -> `load_facts` (`fact_price`, then `dim_ipc_analysis` + `fact_food_insecurity`). A failing fact stop test raises
  `load.FactCheckFailed`; the pipeline logs it and exits 1 with the fact untouched.
- `fact_price` from `valid_wfp`: temp table `cand_fact_price` = median per (date_key, commodity_key, geo_key),
  `n_obs` = rows behind it (always 1 on today's data; asserted `sum(n_obs)` = valid rows) -> T1/T5 via
  `tests.check_facts` -> `upsert_changed` in one transaction.
- **`load.upsert_changed(con, target, candidates, key, values, run_id)`**: upserts only rows that are new or whose
  values differ (`IS DISTINCT FROM`), so a second run changes nothing, not even `run_id`/`loaded_at`; `run_id`
  = the run that last changed the row. Returns inserted/updated/unchanged. Reuse it for `fact_food_insecurity`.
  A plain `INSERT OR REPLACE` would rewrite every row's `run_id` each run and break the idempotency test.
- Rows in `fact_price` that are not in this run's candidates are kept (incremental runs stage only recent months).
- `fact_food_insecurity` from `valid_ipc` (`load.load_fact_ipc`): candidates per (analysis_key, geo_key, ipc_phase);
  the two merged areas in `LB5` (El Koura & El Batroun, Zgharta & Bcharre) are **summed**, fraction recomputed as
  population / population analysed (single-area rows keep HAPI's fraction). New column **`source_areas`** names
  the IPC areas behind each row: every `governorate`-level row is built from merged areas only, so it covers only
  those districts (BR6 should roll governorates up from districts instead). Real data: 1,609 valid rows ->
  1,595 fact rows (14 summed), 13 analyses (Sep 2022 to the Mar 2027 projection); second run 0 changed.
- **`dim_ipc_analysis` is upserted, not rebuilt (deviation from the "dimensions CREATE OR REPLACE" rule, decided
  Nov 25):** it is the only dimension built from incremental data; once the HAPI watermark is saved, a run fetches
  only recent analyses, and a rebuild would delete older analyses the fact still references (T15 would stop).
  `resource_hdx_id` lists every HDX file of the analysis, comma-separated (districts, national, merged areas).
  The dimension upsert, T15 and the fact upsert share one transaction.
- Schema changes (Nov 25): `fact_food_insecurity.source_areas` added (`ALTER TABLE ... ADD COLUMN IF NOT EXISTS`
  for older warehouses); `dim_ipc_analysis` lost the redundant `UNIQUE (period_start, ipc_type)` (the key already
  encodes both, and DuckDB cannot upsert UNIQUE columns; `load._migrate` recreates the table if it is still empty).
  `upsert_changed` now uses `INSERT ... ON CONFLICT (key) DO UPDATE` (same effect as `INSERT OR REPLACE`).
- Real data (Nov 25, offline run on the Nov 22 raw files): 40,618 rows, Aug 2012 to Aug 2026, 27 markets,
  32 commodities; second run 0 inserted, 0 updated, 40,618 unchanged.
- `valid_wfp` rows with `exclude_reason` or `is_observed = false` make the load raise instead of being dropped:
  they must be quarantined by the tests first (none today).
- `tests/test_run_pipeline.py` now stubs `run_load`; before that, the `main()` test wrote to the real warehouse.

## Data tests (Nov 25, `src/quality/`)

`tests.run_all(con, run_id)` runs after staging; `run_pipeline.py` stops (exit 1, nothing loaded) if a stop test fails.
Real results on the Nov 21-22 raw data, identical on a second run (196 quarantine rows, refreshed, not copied):

| Test | Severity | Result | Notes |
| --- | --- | --- | --- |
| T2 not null | quarantine | 0 | date, price, commodity, market |
| T3 accepted values | quarantine | 76 | WFP's `aggregate` exchange-rate rows (D6): counted here, not silently dropped |
| T4 price band | quarantine | 8 | Band = 0.25x-10x the commodity-month median: a floor as well as the plan's ceiling. Caught: chicken at 21.66 LBP/kg in Feb 2021 (2 markets, 0.002x); 4 June 2017 prices at 0.11-0.22x (eggs, red lentils, picon cheese, chicken), each followed by a normal July, so they were the false T10 jumps; sunflower oil at 0.21x (Zgharta, Jul 2021) and 0.16x (Minieh-Dannieh, May 2023). The Jul 2021 oil may be a real subsidised price: check before the report |
| T6 mappings | warn | 0 | Unmapped commodity/unit/market rows are also quarantined (they cannot load); also lists basket items with no rows |
| T7 volume | stop | pass | Compares the last two **full** pulls per file stem; skips pulls whose URL has `start_date=` |
| T8 exchange rate | quarantine | 0 | |
| T9 USD vs WFP | warn | 305 | Compared only in months where the official rate is within 5 % of the RTP rate (18,659 rows); 21,959 skipped. The 304 are 2024 months where WFP still used an older rate |
| T10 jumps > 300 % | warn | 50 | Consecutive months only; warn, not quarantine, because real crisis moves must load. 44 are **April 2021: sugar and tomato paste jump 7-15x in about 22 markets at once** while the market rate rose 5 %: an item-specific change (subsidy removal or a WFP pack change), not inflation. Report-worthy; neither item is in the old basket, and the new basket starts at the Oct 2022 link, so the index is unaffected |
| T11, T13, T14 | quarantine | 0 | T13 tolerance: Phase 3+ may differ from 3+4+5 by 1 % of the population analysed (HAPI rounds; max gap seen = 1 person) |
| T12 fractions | warn | 0 | 229 area-analyses |
| T15 (staging half) | quarantine / stop | 112 / 0 | Seed-marked areas quarantined (D12); an area missing from the seed stops the run |
| T1, T5, T15 (facts) | stop | not run yet | `tests.check_facts` on the candidate fact tables, called by the fact load |

- Accounting (asserted every run): WFP 40,702 = 40,618 passed + 84 quarantined; IPC 1,721 = 1,609 + 112.
- **`valid_wfp` and `valid_ipc`** = the staged rows that passed. BR4-BR8 and the fact loads read these.
- `quarantine` keys on (source, natural_key, test_id); `run_id` is refreshed when a re-run finds the same problem.
  "Quarantined by this run" = `quarantine.keys_this_run(con, source, run_id)`; older run_ids are fixed problems.
- `run_id` = the log file's time stamp (`logs/pipeline_<run_id>.log`); the load should write it to `run_log`.

## Staging tables (Nov 25, `src/transform/`)

Built by `staging.build_all(con, watermarks)` into `data/warehouse.duckdb`, rebuilt every run, in this order:

| Table | Rows (Nov 25 data) | Grain | Notes |
| --- | --- | --- | --- |
| `stg_rtp_fx` | 176 | month | `fx_rate` = RTP "Market Average" row; `rate_source` = `median_of_markets` if that row is missing (never so far). Jan 2012 to Aug 2026 |
| `stg_worldbank` | 66 | year | Same columns as `ind_year`; `cpi_index_2019` chains inflation both ways from 2019 = 100 (2023: about 4,100) |
| `stg_wfp` | 40,702 | raw row | Every raw row except the HXL row; `natural_key` = `M<id>\|<commodity_key>\|YYYY-MM`; BR1 `price_lbp_std`, BR2 `price_usd_std`, BR3 `is_observed`; `raw_line` = line in the CSV |
| `stg_ipc` | 1,721 | area x analysis x phase | `natural_key` = `code\|name\|period_start\|type\|phase`; `population_analysed` from the area's `all` row; `is_duplicate` for T14 |

- `stg_wfp.exclude_reason` is set only for rows that must not reach the fact **by design**: `not_observed` (76,
  WFP's exchange-rate rows), `commodity_excluded`, `unmapped_commodity`, `unknown_unit`, `unmapped_market` (0 each
  today). NULL = candidate (40,626). The data tests own the rest: T2 reads NULLs in `date_key`, `price_raw`,
  `commodity_key`, `geo_key`; T4 reads `price_lbp_std`; T8 reads `price_usd_std IS NULL` (0 today); every
  `exclude_reason` row should be logged or quarantined so rows in = loaded + quarantined.
- `stg_ipc.map_action`: `include` 1,609 rows (1,462 district, 56 merged-in-governorate, 91 national),
  `quarantine` 112 (Rachaya & Hasbaya, Group 1-7, reason in `map_reason`), `unmapped` 0 (T15 if any appear).
- **T9 will warn on almost every row from 2020 to 2023, and that is expected.** WFP's `usdprice` uses the
  *official* rate: implied rate about 1,505 through 2022 and 15,000 in 2023, against RTP's 5,400 to 89,700. Our
  USD price is about 5 % of WFP's in 2022; the two agree within 1 % before 2019 and from mid-2024. Suggest T9 only
  compares years where official and market rates agree (<= 2018, >= 2024) and logs the 2019-2023 gap as a count.
  This is the evidence for D5 in the report.
- **Merged IPC areas collide on the fact key:** `El Koura & El Batroun` and `Zgharta & Bcharre` both map to `LB5`,
  so `fact_food_insecurity` needs their rows **summed per (analysis, LB5, phase)** before the upsert, and the
  fraction recomputed as population / population analysed. A governorate built from merged parts covers only
  those districts: label it as partial, or roll the governorate up from all its parts (BR6).
- Incremental: `build_all(con, {"wfp": "YYYY-MM"})` stages WFP only from the watermark minus 3 months; `--full`
  or no watermark stages everything. Nothing saves the WFP watermark yet.

## Seeds (Nov 22, `seeds/`)

- `map_commodity.csv`: 32 WFP commodities -> `commodity_key` slug, category (WFP's own), WFP unit and std unit;
  `Exchange rate (unofficial)` has `include=false`. Names with commas are CSV-quoted: read with a CSV parser.
- `units.csv`: WFP unit -> quantity in std unit (`900 G` -> 0.9 kg, `30 pcs` -> 30 item). Price per std unit =
  price / quantity.
- `map_market.csv`: all 27 markets -> `geo_key` `M<id>`, district and governorate P-codes (IPC spelling), lat/lon.
- **Governorate code trap:** the district prefix is not the governorate for Akkar (LB51 -> LB7) and
  Baalbek / El Hermel (LB21, LB22 -> LB8). Always take `governorate_pcode` from the seed, never `pcode[:3]`.
- `map_ipc_area.csv`: key is **(ipc_area_code, ipc_area_name)**; 26 districts + national `LBN` included; 4 merged
  areas inside one governorate map to that governorate (`level=governorate_part`, summed into the governorate);
  `Rachaya & Hasbaya` (spans two governorates) and `Group 1-7` go to quarantine with the stated reason.
- `crisis_events.csv`: 7 dated events for chart annotations (Oct 2019 to Nov 2024).

## Decision: the basket index is chain-linked (D2, BR4, decided Nov 22)

Profiling (`docs/profiling/wfp.md`, "Commodity coverage by year") showed WFP changed its item list: the older
staples stop in Dec 2022 and the newer ones start in Mar 2021; only eggs, sunflower oil and cabbage run the whole
period, so a single fixed basket with Jan 2019 = 100 cannot be built. Chosen: a chain-linked index, as official
price indices do when a basket changes. Settings in `config/basket.yml`:

- Old basket, Jan 2019 = 100 up to Oct 2022: red lentils, sunflower oil, eggs, picon cheese, canned beef
  (best Jan 2019 coverage: 22 districts with at least 70 % of the items; all run to Dec 2022).
- New basket after Oct 2022: pita bread, rice, sugar, sunflower oil, eggs, chickpeas, bulgur, white beans
  (all unbroken Mar 2021 to Aug 2026).
- Link month Oct 2022: the overlap month where both baskets cover the most districts (25 and 26 of 26).
- Rejected: only the 3 continuous items (too thin); baseline Mar 2021 (loses the 2019-2021 collapse).
- The report should state the link and that the index measures the same type of basket, not identical items.

## Running what exists

- `python run_pipeline.py [--full]` runs the extract stage for all four sources (WFP, RTP, World Bank, HAPI),
  logs to the console and to `logs/pipeline_<UTC time>.log`, and prints a per-source summary. A failing source
  does not stop the others, but the run exits with status 1 and stops before transform. Transform, test and
  load are still placeholders at the end of `main()`.
- After extraction the pipeline runs the transform stage (`run_pipeline.run_transform`: applies the schema and
  rebuilds the four `stg_*` tables), then the data tests (`run_pipeline.run_tests`). An error in either, or a failed
  stop test, exits 1 before anything is loaded. `python -m src.transform.staging` runs only that
  stage on the raw files already on disk (no network), which is the quickest way to test staging changes.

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

- `python -m src.load.load` creates `data/warehouse.duckdb` with every table from `src/load/schema.sql`, loads the
  three seed-based dimensions and prints row counts. Safe to re-run: a second run gives identical tables.
- Dimensions (Nov 23): `dim_geography` = 62 rows (1 national `LBN`, 8 governorates, 26 districts, 27 markets);
  merged IPC areas need no row because their `geo_key` is the governorate's. `dim_commodity` = 32 rows,
  `in_basket` true for items in either basket of `config/basket.yml`. `dim_date` = every month from Jan 2012 to
  Dec of next year (IPC projections may start next year); `crisis_phase` = phase of the latest event on or before
  the month in `seeds/crisis_events.csv`, `pre-crisis` before Oct 2019.
- Dimension rebuild method: `load.replace_table(con, table, df)` re-runs the table's own `schema.sql` definition
  as `CREATE OR REPLACE TABLE` (via `load.table_ddl`), so keys and CHECKs survive, then inserts the DataFrame.
  Reuse it for `dim_ipc_analysis` and `ind_year` once `stg_ipc` and `stg_worldbank` exist.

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

- **HDX/HAPI block (Nov 25, evening):** every request from our client to `data.humdata.org` gets **HTTP 202 with an
  empty `text/html` body**, so all extracts fail with `JSONDecodeError`. Plain `curl` to the same URL got JSON, so it
  looks like bot protection reacting to the client, not an outage. We keep the honest User-Agent (project rule);
  do not change it to look like a browser. Next: retry later; if it persists, check HDX's API guidance or contact
  HDX. Transform, tests and load still run on the raw files already on disk. HDX answered normally again on Nov 26.
  **Fixed Nov 27 (`fix/http-202`):** `common.get` now treats a 202 or an empty success body as "no data": it retries
  with the usual backoff (1, 2, 4, 8 s) and then raises `common.NoDataResponse` ("... answered 202 Accepted 5 time(s)
  without data (text/html) ..."). The extract stage records that message in `run_log` / `run_stage` instead of a
  `JSONDecodeError`. It is a subclass of `requests.HTTPError`, so existing handlers still catch it.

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
    rows are WFP's own exchange rate (Beirut, from May 2020 only), excluded from `fact_price`. **Corrected Nov 27:**
    from Jun 2023 (not Jun 2024) WFP prices food in only 8 markets, one per governorate; the other 19 keep only fuel
    (except May-Jun 2024). So the mart has 60 district-analyses with a basket index, not about 90 (see "Marts"). Baabda district has two markets (1686 until Jun 2024,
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
