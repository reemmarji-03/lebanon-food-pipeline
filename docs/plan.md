# Lebanese Food Price Pipeline – Project Plan

Reem Marji and Karim Hallal · DSC 620 Data Engineering. A pipeline that follows Lebanese food prices since 2019 through to acute food insecurity, feature-complete by Dec 1, 2026 and submitted by Dec 8, 9:00 AM.

## 1. Question, sub-questions and users

**Main question: Since 2019, how much more does a basic food basket cost in each Lebanese district and governorate, in LBP and in USD, and are the districts where food became least affordable the ones with the largest share of people in acute food insecurity (IPC Phase 3+)?**

| # | Sub-question | Answer on the dashboard | Data |
| --- | --- | --- | --- |
| Q1 | How much did the basket cost rise since Jan 2019, in LBP and USD? | Basket index line (Jan 2019 = 100) with an LBP/USD toggle; headline x-fold rise | WFP, RTP exchange rate |
| Q2 | Did food prices follow the currency or general inflation? | Food index vs market exchange-rate index vs CPI index | WFP, RTP exchange rate, World Bank |
| Q3 | Which governorates, districts and commodities rose most? | Ranked bars, % change since 2019 in USD, filterable by commodity | WFP |
| Q4 | Do the districts with the steepest rise have the most people in IPC Phase 3+? | Scatter of basket rise vs Phase 3+ share, one dot per district per IPC analysis; governorate map | WFP, IPC |
| Q5 | How did the national Phase 3+ share move against the basket cost? | National Phase 3+ share over the IPC periods (projections dashed), with basket cost at each date | WFP, IPC |

**Who uses the answer, and for what decision:**

- **NGO and WFP analysts** sizing cash assistance: Q1 and Q3 give the basket cost by district and month, in the currency they pay in.
- **Targeting teams** choosing where to send assistance: Q4 shows where high prices and high food insecurity coincide.
- **Programme managers** choosing the transfer currency: if food tracks the market dollar rate (Q2), paying in USD protects value.
- **Journalists and economists** explaining the crisis: one number ("the basket costs N times its 2019 price") and one trend (Q5).

## 2. Sources

Four sources of two types (2 files, 2 APIs); three of them change over time and are extracted incrementally.

| Source | Type and access | Key | Grain | Updates | Extraction | Terms |
| --- | --- | --- | --- | --- | --- | --- |
| [WFP food prices for Lebanon](https://data.humdata.org/dataset/wfp-food-prices-for-lebanon) | File (CSV), located through the HDX CKAN API | None | market × commodity × unit × price type × month | Monthly; recent months revised | Incremental: watermark on month + 3-month overlap | HDX open licence (state it from the dataset page) |
| [World Bank Indicators API](https://datahelpdesk.worldbank.org/knowledgebase/articles/889392-about-the-indicators-api-documentation): `FP.CPI.TOTL.ZG`, `PA.NUS.FCRF` | API (JSON), `page`/`per_page` pagination | None | country × indicator × year | Yearly | Full reload (small) | CC BY 4.0 |
| [World Bank Real Time Prices, Lebanon](https://data.humdata.org/dataset/lebanon-real-time-prices): exchange-rate file only | File (CSV), located through the HDX CKAN API | None | market × month | Every 14 days | Incremental: watermark on month + overlap | CC BY |
| [IPC acute food insecurity via HDX HAPI](https://docs.humdata.org/build/hdx-apis/hapi/how-to-query-hapi): `/api/v2/food-security-nutrition-poverty/food-security` | API (JSON), `limit`/`offset` pagination | `app_identifier` in `.env` | analysis period × area × phase × type (current / projection) | A few analyses a year | Incremental: watermark on analysis start + upsert | IPC data via HDX, cited |

What profiling already showed:

- **WFP:** 40,702 rows (Aug 2012 – Aug 2026); mixed units (KG, 900 G, 5 L, 30 pcs); `priceflag` (actual / aggregate / forecast) and `pricetype` (retail / wholesale) need rules; a second header row of HXL tags (`#date`) must be dropped; WFP's own unofficial exchange-rate rows start only in May 2020.
- **Exchange rate trap:** the official rate stayed near 1,507.5 LBP per USD long after the market rate multiplied, so the official rate is used as context only, never for conversion.
- **IPC (HAPI, 1,721 rows):** all 26 districts have P-codes in the current analyses of Sep 2022, May 2023, Oct 2023 and Oct 2024 (16 in Apr 2025); later analyses merge districts into areas with the placeholder code `LBN-XXX-XXX`, one of which (Rachaya & Hasbaya) spans two governorates; 7 unnamed areas ("Group 1" to "Group 7"); no duplicate keys and no phase-sum errors once areas are keyed on code and name (several merged areas share the placeholder code); no population-group field. Details: `docs/profiling/`.

## 3. Architecture and repository layout

The pipeline is ELT in three layers, run end to end by `python run_pipeline.py`:

1. **Extract → raw.** Each source module writes the response exactly as received to `data/raw/<source>/<date>/`, with a manifest line (source, URL, time, record count, SHA-256). Raw files are never edited.
2. **Transform → staging.** One staging table per source in DuckDB: rename, cast, standardise, placeholders to NULL, keep the latest version, flag invalid rows. Mapping tables link commodities, markets and IPC areas to shared keys.
3. **Test.** Every data test runs on every run; failing rows go to `quarantine` with the test and reason; the run log records rows in, loaded and quarantined.
4. **Load → warehouse.** Dimensions and facts are rebuilt or upserted on their keys, so a second run produces identical tables. The incremental watermark is saved only after the load succeeds.
5. **Serve.** The Dash app reads only the warehouse.

```
lebanon-food-pipeline/
  README.md              question, sources, how to run, screenshot
  requirements.txt       pinned versions
  .env.example           CONTACT_EMAIL=, HAPI_APP_IDENTIFIER=
  .gitignore             .env, data/, *.duckdb, logs/
  run_pipeline.py        one command: extract, transform, test, load
  config/basket.yml      basket items, thresholds, overlap windows
  src/extract/           common.py, wfp.py, worldbank.py, rtp_fx.py, hapi_ipc.py, watermark.py
  src/transform/         stg_wfp.py, stg_worldbank.py, stg_rtp_fx.py, stg_ipc.py, rules.py, marts.py
  src/quality/           tests.py, quarantine.py
  src/load/              schema.sql, load.py
  src/nosql/             mongo_ipc.py (bonus)
  seeds/                 map_commodity.csv, map_market.csv, map_ipc_area.csv, crisis_events.csv, units.csv
  dashboard/app.py       Dash application
  tests/                 pytest unit tests and small fixtures
  scripts/               proof_of_sources.py (proposal: proof of access)
  docs/                  plan, concepts, profiling notes, diagrams, report, slides
  .github/workflows/     ci.yml, daily.yml
```

## 4. Design decisions

| # | Decision | Choice | Why |
| --- | --- | --- | --- |
| D1 | Time window | Extract and load everything (2012+); dashboard defaults to Jan 2019 onward | Pre-2019 gives a calm baseline at no extra cost |
| D2 | Basket | Two baskets chain-linked in Oct 2022 (`config/basket.yml`): old (red lentils, sunflower oil, eggs, picon cheese, canned beef) from Jan 2019, new (pita bread, rice, sugar, sunflower oil, eggs, chickpeas, bulgur, white beans) after | WFP replaced its item list in 2021-2022; only 3 items run the whole period (profiling) |
| D3 | Geography | Map every WFP market to its district (admin2) P-code in `map_market`; IPC already carries P-codes | One shared geography key for both facts |
| D4 | Units | Convert to LBP per kg, per litre or per item; unknown units go to quarantine | Prices are only comparable per standard unit |
| D5 | USD | LBP price ÷ RTP market rate for that month; WFP's `usdprice` kept as a cross-check; official rate never used | The official rate misstates real USD prices |
| D6 | Observed rows | Retail and actual only in the fact; aggregate, forecast and wholesale kept in staging and excluded with a logged reason | Keeps estimates out of observed prices |
| D7 | Month key | Truncate dates to month (WFP uses the 15th); several rows for one key → median, count logged | One price per commodity, market and month |
| D8 | Inflation | Yearly CPI index (2019 = 100) from `FP.CPI.TOTL.ZG`, joined by year | Yearly data cannot be joined monthly without stating it |
| D9 | Warehouse | DuckDB (one file) | Analytical queries, no server to install, works with pandas |
| D10 | IPC rows | `current` only in analysis; projections kept and shown dashed | Projections are forecasts, not observations |
| D11 | IPC geography | Join at district; roll up to governorate weighting by population analysed | About 130 points for Q4 instead of about 40 |
| D12 | Merged IPC areas | Map to their governorate in `map_ipc_area`; areas spanning two governorates and "Group 1–7" go to quarantine | No honest way to split them |
| D13 | Price at an IPC analysis | Mean basket index over the analysis's current period | The analysis describes a period, not a day |
| D14 | Q5 | HAPI's national rows | HAPI has no population-group field |
| D15 | IPC updates | Upsert on (area, period start, type, phase) | Analyses get revised; a re-run must not duplicate |
| D16 | Extensions | Scheduling, CI, and MongoDB for the bonus | Small, visible in the repo, fit the sources |

## 5. Business rules

Each rule is one function in `src/transform/rules.py` with at least one unit test.

| Rule | Definition | Answers |
| --- | --- | --- |
| BR1 Unit normalisation | `price_std = price / quantity_in_std_unit`, from `seeds/units.csv` (900 G → 0.9 kg, 5 L → 5 L, 30 pcs → 30 items) | All |
| BR2 USD conversion | `price_usd_std = price_lbp_std / market_rate(month)` from RTP | Q1, Q3 |
| BR3 Observed price | A WFP row is observed only if `pricetype = Retail` and `priceflag = actual` | All |
| BR4 Basket index (chain-linked) | Per district and month, equal-weight mean of item relatives, counted only when ≥ 70 % of the basket's items are present. Up to Oct 2022: old basket, item price ÷ its Jan 2019 price × 100. After: index(Oct 2022) × mean(item price ÷ its Oct 2022 price) over the new basket. Governorate and national = mean of districts | Q1, Q3 |
| BR5 Phase 3+ | `phase3plus_share = (pop_phase3 + pop_phase4 + pop_phase5) / pop_analysed`, from counts | Q4, Q5 |
| BR6 Governorate roll-up | `share_gov = Σ phase3plus_pop / Σ pop_analysed` over the governorate's districts | Q4 map |
| BR7 Basket at analysis | `basket_index_at_ipc` = mean BR4 index (USD) for the district over the analysis's current period | Q4 |
| BR8 Basket rise | `basket_rise_pct` = BR7 index ÷ 100 − 1 (rise since Jan 2019) | Q4 x-axis |

## 6. Data tests and quarantine

Tests live in `src/quality/tests.py`, run on every pipeline run and write their counts to the run log. Every run must satisfy: **rows in = rows loaded + rows quarantined**.

| # | Test | Table | Severity |
| --- | --- | --- | --- |
| T1 | Unique key (commodity, market, month) | fact_price | stop |
| T2 | Not null: price, date, commodity, market | stg_wfp | quarantine |
| T3 | Accepted values: `pricetype`, `priceflag`, `currency` | stg_wfp | quarantine |
| T4 | Range: `price_std` > 0 and below a per-commodity ceiling | stg_wfp | quarantine |
| T5 | Relationships: every `fact_price` foreign key exists in its dimension | fact_price | stop |
| T6 | Every basket commodity and market has a mapping row | seeds | warn |
| T7 | Extracted rows ≥ last run's count minus 1 % | manifest | stop |
| T8 | A market exchange rate exists for every month converted | stg_rtp_fx | quarantine |
| T9 | WFP `usdprice` within 10 % of our USD price | stg_wfp | warn |
| T10 | Month-on-month jump above 300 % for one item and market | stg_wfp | warn |
| T11 | Accepted values: `ipc_phase` in 1–5, 3+, all; `ipc_type` in current, first or second projection | stg_ipc | quarantine |
| T12 | Phase fractions 1–5 sum to 1 ± 0.03 | stg_ipc | warn |
| T13 | Population in phase ≤ population analysed, and Phase 3+ = phases 3 + 4 + 5 | stg_ipc | quarantine |
| T14 | Unique key (area, period start, type, phase) | stg_ipc | quarantine |
| T15 | Relationships: every IPC area maps to `dim_geography` | fact_food_insecurity | stop |

**stop** halts the run before loading; **quarantine** moves the row to `quarantine` and continues; **warn** logs and continues. The `quarantine` table holds: source, natural key, raw values (JSON), test id, reason, run id, time. Nothing is deleted silently.

## 7. Warehouse model

`fact_price` is the main star schema. IPC has its own fact, because its grain (an analysis period) cannot be forced into months; both facts share the date and geography dimensions.

| Table | Grain / key | Columns |
| --- | --- | --- |
| **fact_price** | One observed price per commodity, market and month | date_key, commodity_key, geo_key (market), price_lbp_std, price_usd_std, fx_rate_used, price_raw, unit_raw, n_obs, run_id, loaded_at |
| **fact_food_insecurity** | One row per IPC area, period start, type and phase | analysis_key, geo_key (district or national), date_key (period start), ipc_phase, population_in_phase, population_analysed, fraction_in_phase, run_id |
| dim_date | One month (date_key = YYYYMM) | month_start, year, month, quarter, crisis_phase (from `seeds/crisis_events.csv`) |
| dim_commodity | One standard commodity | name_std, category, std_unit, in_basket, wfp_name |
| dim_geography | One market, district or national row | geo_key, level, market_name, district_name, district_pcode, governorate_name, governorate_pcode, lat, lon |
| dim_ipc_analysis | One IPC analysis period | analysis_key, HDX resource id, period start and end, ipc_type |
| ind_year | One year (side table) | year, cpi_inflation_pct, cpi_index_2019, official_fx |
| mart_affordability_vs_ipc | One district per IPC analysis | district, governorate, analysis, basket_index_at_ipc, basket_rise_pct, phase3plus_share, n_basket_items |
| quarantine, run_log | One row per failed row / per run | as in section 6; run_id, start, end, status, rows extracted, loaded, quarantined |

Loading is idempotent: dimensions and `mart_*` are rebuilt with `CREATE OR REPLACE`; facts use `INSERT OR REPLACE` on their primary keys.

## 8. Dashboard and extensions

| Element | Content | Answers |
| --- | --- | --- |
| Filters | Governorate, district, commodity (multi), currency LBP/USD, date range | — |
| Chart 1 | Basket index over time with market exchange-rate and CPI overlays; crisis events marked | Q1, Q2 |
| Chart 2 | % change since 2019 (USD) by governorate or district, ranked | Q3 |
| Chart 3 | Scatter: basket rise vs Phase 3+ share per district and analysis, with a governorate map | Q4 |
| Chart 4 | National Phase 3+ share over the IPC periods (projections dashed) with basket cost | Q5 |
| Health tab | Run log and quarantine counts by reason | Reliability |

Callbacks: the filters update every chart; clicking a governorate on the map or scatter filters charts 1 and 2. The Dash app reads only the DuckDB warehouse.

**Extensions (two required, a third earns the bonus):**

1. **Scheduling:** a GitHub Actions workflow runs the pipeline daily and each run writes a `run_log` row.
2. **Continuous integration:** unit tests and a small end-to-end run on fixture data on every push.
3. **NoSQL (bonus):** the raw HAPI JSON pages stored in MongoDB, with an aggregation pipeline answering "national Phase 3+ share per analysis".

**Optional addition: basket cost in days of minimum wage.** "The basket costs N days of minimum wage" is easier to grasp than an index, and it is how NGOs talk about affordability. Lebanon's minimum wage changes only by decree, so it becomes a small hand-built table, `seeds/minimum_wage.csv` (effective date, monthly wage in LBP, source link for each value), joined to `dim_date` by month. Rule BR9: `basket_days_of_wage = basket_cost_lbp / (minimum_wage_lbp / 26)`, using 26 working days a month, stated in the report. It appears as a third option on chart 1's currency toggle (LBP / USD / days of wage). Add it only if every wage value can be sourced from an official decree or a reliable report of it; otherwise leave it out and mention it under next steps.

## 9. Working together on GitHub

The commit history is graded evidence of who did what, so every commit must come from the person who wrote the code, from their own machine and GitHub account.

**One-time setup:**

1. The repository is `reemmarji-03/lebanon-food-pipeline`; Karim and the instructor are collaborators.
2. Each of us sets our identity once, with an email verified on our GitHub account: `git config --global user.name "Karim Hallal"` and `git config --global user.email "<github email>"`. Commits under any other email do not count as ours on GitHub.
3. A branch rule on `main`: changes arrive only through pull requests, with one approval.
4. In repository settings, allow **merge commits** only. Squash merging would collapse a branch's commits into one and hide who wrote what.

**Loop for every change:**

1. `git switch main` and `git pull` to start from the latest code.
2. `git switch -c <branch>`, using the branch name given in the schedule.
3. Write the code and its test; run `pytest` locally.
4. `git add <the files listed>` and `git commit -m "<the message given>"`. One logical change per commit; never `git add .` blindly.
5. `git push -u origin <branch>`, then open a pull request on GitHub.
6. The other person reviews within 24 hours, leaves at least one real comment or question, and approves; the author merges.
7. At the end of a working session, update `docs/STATUS.md` (done, ready next, handoff notes) in the same pull request and tell the other person it is their turn. AI agents read `AGENTS.md` and `docs/STATUS.md` first.

**Rules:**

- Commit messages follow `type(scope): summary`, with type one of feat, fix, test, docs, chore, ci. Example: `feat(extract): add HAPI extractor with offset pagination`.
- Never commit `.env`, `data/`, `*.duckdb` or `logs/`. A committed key costs 10 points.
- When we work on one laptop together, the commit carries a second line `Co-authored-by: Name <github email>`, so both names appear.
- Each of us commits regularly throughout, so the history shows two people working, not one person at the end.

## 10. Schedule and commits (Nov 19 – Dec 1)

The dates and owners below are a guide, not a contract: whoever is free takes the next task whose dependencies are done (section 12). What must hold is the order of dependencies, the milestones, and that both of us commit regularly. Each row is one commit on its own branch and pull request. Dec 2–7 are a buffer for fixes and rehearsal.

**Phase 1: extraction and profiling (milestone Sun Nov 22: every source lands in `data/raw/` from one command)**

| Date | Who | Branch | What to commit | Commit message |
| --- | --- | --- | --- | --- |
| Thu Nov 19 | Reem | `chore/scaffold` | Folder layout, `README.md` stub, `.gitignore`, `.env.example`, `requirements.txt` | `chore: scaffold repository layout` |
| Thu Nov 19 | Karim | `docs/plan` | `docs/plan.md`, `docs/concepts.md` | `docs: add project plan and concepts guide` |
| Fri Nov 20 | Reem | `feat/extract-common` | `src/extract/common.py` (honest User-Agent, retries with backoff, 429 handling, raw writer, manifest with SHA-256), `tests/test_common.py` | `feat(extract): add HTTP client with retries and raw manifest` |
| Fri Nov 20 | Reem | `feat/extract-wfp` | `src/extract/wfp.py` (HDX `package_show`, download, raw save) | `feat(extract): extract WFP prices via HDX API` |
| Fri Nov 20 | Karim | `docs/profile-wfp` | `docs/profiling/wfp.md` (columns, nulls, units, markets, flags, date range) | `docs(profiling): profile WFP food prices` |
| Fri Nov 20 | Karim | `feat/seeds-commodity` | `seeds/map_commodity.csv`, `seeds/units.csv`, `config/basket.yml` (D2) | `feat(seeds): add commodity map, unit table and basket` |
| Sat Nov 21 | Reem | `feat/extract-worldbank-rtp` | `src/extract/worldbank.py` (`page`/`per_page` loop), `src/extract/rtp_fx.py` | `feat(extract): add World Bank API and RTP exchange-rate extractors` |
| Sat Nov 21 | Reem | `feat/extract-hapi` | `src/extract/hapi_ipc.py` (`limit`/`offset` loop, `app_identifier` from `.env`, one raw file per page) | `feat(extract): add HAPI IPC extractor with offset pagination` |
| Sat Nov 21 | Karim | `docs/profile-ipc-rtp` | `docs/profiling/ipc.md`, `docs/profiling/rtp_worldbank.md` | `docs(profiling): profile IPC, RTP and World Bank data` |
| Sat Nov 21 | Karim | `feat/seeds-geo` | `seeds/map_market.csv`, `seeds/map_ipc_area.csv`, `seeds/crisis_events.csv`, `docs/profiling/coverage.md` (districts with both WFP and IPC per analysis) | `feat(seeds): map markets and IPC areas to district P-codes` |
| Sun Nov 22 | Reem | `feat/pipeline-extract` | `run_pipeline.py` (extract stage, logging to `logs/`), `src/extract/watermark.py` | `feat(pipeline): run all extractors from one command` |
| Sun Nov 22 | Karim | `feat/dash-skeleton` | `dashboard/app.py` with layout, filters and 4 empty charts on fake data | `feat(dashboard): add Dash layout skeleton` |

**Phase 2: transform, test, load (milestone Fri Nov 27: a full run loads the warehouse, and a second run changes nothing)**

| Date | Who | Branch | What to commit | Commit message |
| --- | --- | --- | --- | --- |
| Mon Nov 23 | Reem | `feat/load-schema` | `src/load/schema.sql` (dims, facts, quarantine, run_log with primary keys) | `feat(load): define DuckDB warehouse schema` |
| Mon Nov 23 | Reem | `feat/load-dims` | `src/load/load.py` (seeds and dimensions, `CREATE OR REPLACE`) | `feat(load): load dimensions idempotently` |
| Mon Nov 23 | Karim | `feat/stg-wfp` | `src/transform/stg_wfp.py` (six staging steps), `tests/test_stg_wfp.py` | `feat(transform): add WFP staging model` |
| Mon Nov 23 | Karim | `feat/stg-wb-rtp` | `src/transform/stg_worldbank.py`, `src/transform/stg_rtp_fx.py` | `feat(transform): add World Bank and RTP staging models` |
| Tue Nov 24 | Reem | `feat/load-fact-price` | `fact_price` load with `INSERT OR REPLACE` | `feat(load): load fact_price with upsert on its key` |
| Tue Nov 24 | Karim | `feat/rules-price` | `src/transform/rules.py` BR1–BR4, `tests/test_rules.py` | `feat(transform): add unit, USD, observed and basket rules` |
| Tue Nov 24 | Karim | `feat/stg-ipc` | `src/transform/stg_ipc.py`, BR5–BR8, tests | `feat(transform): add IPC staging and Phase 3+ rules` |
| Wed Nov 25 | Reem | `feat/load-fact-ipc` | `fact_food_insecurity` and `dim_ipc_analysis` loads | `feat(load): load IPC fact and analysis dimension` |
| Wed Nov 25 | Reem | `feat/watermark` | Watermark saved after a successful load, 3-month overlap for WFP and RTP, upsert for IPC (D15) | `feat(extract): save watermark after load with overlap window` |
| Wed Nov 25 | Karim | `feat/quality` | `src/quality/tests.py` (T1–T15 with severity), `src/quality/quarantine.py` | `feat(quality): add data tests with severity and quarantine` |
| Thu Nov 26 | Reem | `feat/pipeline-full` | `run_pipeline.py`: extract → transform → test → load; row accounting; `run_log` row | `feat(pipeline): run full ELT with row accounting and run log` |
| Thu Nov 26 | Karim | `feat/mart` | `src/transform/marts.py` (`mart_affordability_vs_ipc`, row counts before and after each join) | `feat(transform): build affordability vs IPC mart` |
| Fri Nov 27 | Reem | `test/idempotency` | `tests/test_idempotency.py` (run twice, compare row counts and table checksums) | `test: prove a second run changes nothing` |
| Fri Nov 27 | Karim | `feat/dash-charts-1-2` | Charts 1–2 wired to DuckDB, filter callback | `feat(dashboard): wire basket and ranking charts to warehouse` |

**Phase 3: serve, extend, document (milestone Tue Dec 1: feature complete, report and slides done, `v1.0` tagged)**

| Date | Who | Branch | What to commit | Commit message |
| --- | --- | --- | --- | --- |
| Sat Nov 28 | Reem | `ci/daily` | `.github/workflows/daily.yml` (cron, secret for `HAPI_APP_IDENTIFIER`) | `ci: schedule the pipeline daily` |
| Sat Nov 28 | Reem | `feat/nosql` | `src/nosql/mongo_ipc.py` (store raw HAPI pages, aggregation pipeline) | `feat(nosql): store HAPI pages in MongoDB with aggregation` |
| Sat Nov 28 | Karim | `feat/dash-charts-3-4` | Charts 3–4, map, click drill-down callback, health tab | `feat(dashboard): add IPC charts, drill-down and health tab` |
| Sat Nov 28 | Karim | `ci/tests` | `.github/workflows/ci.yml` (pytest and a small end-to-end run on fixtures); unit tests brought to 6+ | `ci: run unit tests and end-to-end check on push` |
| Sun Nov 29 | Reem | `docs/readme-report-a` | Full `README.md` (fresh-clone steps, screenshot), `docs/architecture.png`, report sections 2, 3, 4, 8 | `docs: complete README, architecture and extraction report` |
| Sun Nov 29 | Karim | `docs/report-b` | `docs/schema.png`, report sections 5, 6, 7 with real row counts | `docs: add schema and transform, model, results sections` |
| Mon Nov 30 | Karim | `fix/readme` | Fixes from following the README on a fresh clone (Karim tests Reem's README) | `fix(readme): correct setup steps found on fresh clone` |
| Mon Nov 30 | Reem | `docs/report-final` | Report sections 1, 9, 10 (contributions, AI disclosure); `docs/report.pdf` | `docs: finalise report` |
| Mon Nov 30 | Karim | `docs/slides` | `docs/slides.pdf`, dashboard screenshots | `docs: add presentation slides` |
| Tue Dec 1 | Reem | `main` (after all merges) | Final full run twice, then `git tag v1.0` and `git push origin v1.0` | tag `v1.0` |
| Tue Dec 1 | Both | — | First full rehearsal of the talk with a live run | — |

Optional, only once Phase 2 is done: **Sun Nov 29, Karim**, branch `feat/minimum-wage`: `seeds/minimum_wage.csv` with a source per row, BR9 in `rules.py` with a unit test, and the days-of-wage option on chart 1. Commit message: `feat(transform): add basket cost in days of minimum wage`.

If a fix is needed after Dec 1, commit it on a branch, merge, then move the tag before Dec 8, 9:00 AM: `git tag -f v1.0` and `git push -f origin v1.0`.

## 11. Risks

| Risk | Mitigation |
| --- | --- |
| Few districts have both WFP prices and IPC data for an analysis | Coverage table on Nov 21 decides; fall back to governorate level for Q4 and state the n on the chart |
| HDX file names or URLs change | Find files through the HDX API by dataset id, never by hard-coded URL |
| HAPI rate limits or downtime during the demo | Retries with backoff; the demo runs from a warm `data/raw/` if the network fails, and the incremental run then fetches only what is new |
| Exchange-rate confusion | BR2 fixes the market rate; T8 and T9 catch gaps and disagreements |
| Q4 shows an association, not a cause | Say so on the chart and in the report |
| README fails on a fresh clone (−10) | Fresh-clone test on Nov 30 by the person who did not write the setup |
| A key reaches the repository (−10) | `.env` in `.gitignore` from the first commit; CI and scheduling read secrets from GitHub, never from files |
| Falling behind | Drop in this order: MongoDB bonus, then the Q5 chart; never the tests or the idempotency proof |
| Unequal commit history | Both commit regularly; review each other's pull requests every day |

## 12. Task dependencies

A task can start as soon as everything in its "Needs first" column is merged into `main`. Tasks with nothing to wait for can be picked up by whoever is free.

| Task | Files | Needs first | Unblocks |
| --- | --- | --- | --- |
| HTTP client and raw writer | `src/extract/common.py` | Nothing | All four extractors |
| Warehouse schema | `src/load/schema.sql` | Nothing | Loading |
| Dash skeleton on fake data | `dashboard/app.py` | Nothing | Real charts |
| WFP extractor | `src/extract/wfp.py` | common.py | WFP profiling, WFP staging |
| World Bank extractor | `src/extract/worldbank.py` | common.py | World Bank staging |
| RTP exchange-rate extractor | `src/extract/rtp_fx.py` | common.py | RTP staging |
| HAPI IPC extractor | `src/extract/hapi_ipc.py` | common.py | IPC profiling, IPC staging, MongoDB bonus |
| Profiling notes | `docs/profiling/*.md` | Raw data from the extractors (or the proof script) | Seeds |
| Commodity map, units, basket | `seeds/map_commodity.csv`, `seeds/units.csv`, `config/basket.yml` | WFP profiling | WFP staging, BR1 |
| Market and IPC-area maps, coverage | `seeds/map_market.csv`, `seeds/map_ipc_area.csv`, `docs/profiling/coverage.md` | WFP and IPC profiling | Geography dimension, BR6–BR7 |
| Extract stage in the pipeline | `run_pipeline.py`, `src/extract/watermark.py` | All four extractors | Full pipeline |
| Staging models | `src/transform/stg_*.py` | Each one's extractor and seeds | Rules, data tests, loading |
| Price rules BR1–BR4 | `src/transform/rules.py` | WFP and RTP staging, units | fact_price |
| IPC rules BR5–BR8 | `src/transform/rules.py` | IPC staging, IPC-area map | fact_food_insecurity, mart |
| Data tests and quarantine | `src/quality/tests.py`, `quarantine.py` | Staging models | Full pipeline |
| Load dimensions | `src/load/load.py` | Schema, seeds | Both facts |
| Load fact_price | `src/load/load.py` | Dimensions, BR1–BR4 | Mart, charts 1–2 |
| Load IPC fact | `src/load/load.py` | Dimensions, BR5–BR8 | Mart, chart 4 |
| Watermark after load | `src/extract/watermark.py` | Both fact loads | Incremental runs |
| Mart | `src/transform/marts.py` | Both facts | Chart 3 |
| Full pipeline | `run_pipeline.py` | Tests, loads, mart, watermark | Idempotency test, daily schedule |
| Idempotency test | `tests/test_idempotency.py` | Full pipeline | Milestone 2 |
| Real charts and callbacks | `dashboard/app.py` | Skeleton, the tables each chart reads | Report results, slides |
| CI | `.github/workflows/ci.yml` | Unit tests | — |
| Daily schedule | `.github/workflows/daily.yml` | Full pipeline | — |
| MongoDB bonus | `src/nosql/mongo_ipc.py` | HAPI extractor | — |
| Minimum wage (optional) | `seeds/minimum_wage.csv`, BR9 | BR4 | Chart 1 option |
| README, report, slides | `README.md`, `docs/` | Everything above | `v1.0` tag |
