# Project status and handoff

We work one at a time. Whoever finishes a session updates this file in the same pull request,
then tells the other person it is their turn.

**Last updated:** Nov 21, 2026 by Karim · **Target:** feature complete Dec 1, submission Dec 8, 9:00 AM

## Milestones

| Milestone | Target | State |
| --- | --- | --- |
| 1. Every source lands in `data/raw/` from one command | Sun Nov 22 | In progress (WFP, World Bank and RTP extractors done; HAPI left) |
| 2. Full run loads the warehouse; a second run changes nothing | Fri Nov 27 | Not started |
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
| Shared HDX download (`common.extract_hdx_files`), World Bank extractor (`page`/`per_page`), RTP exchange-rate extractor, 5 unit tests | Karim | `feat/extract-worldbank-rtp` |

## Ready next (dependencies already met)

Pick from the top. Full dependency table: `docs/plan.md`, section 12.

1. `src/extract/hapi_ipc.py`: HAPI IPC extractor with `limit`/`offset` pagination (last extractor for milestone 1).
2. `docs/profiling/wfp.md` and `docs/profiling/rtp_worldbank.md`: profile the raw files (now available locally).
3. `run_pipeline.py` extract stage: call the four extractors in order with logging (needs HAPI first).
4. `src/load/schema.sql`: dimensions, both facts, `quarantine`, `run_log`, with primary keys (plan, section 7).
5. `dashboard/app.py`: Dash layout skeleton with filters and four empty charts on fake data.

## Running what exists

- `python -m src.extract.wfp` downloads the WFP prices and markets CSVs to `data/raw/wfp/<date>/` and
  adds two manifest lines. A second run skips both files unless HDX reports a new `last_modified`
  (kept in `data/state/hdx_last_modified.json`); `--full` forces a download.
- `python -m src.extract.rtp_fx` downloads the RTP "Real Time Currency Prices for Lebanon" CSV to
  `data/raw/rtp/<date>/` (same skip-if-unchanged rule). Only the currency file of the three RTP files is used.
- `python -m src.extract.worldbank` fetches `FP.CPI.TOTL.ZG` and `PA.NUS.FCRF` page by page
  (`per_page=50`, so about 2 pages each) and saves each page as its own raw JSON. Always a full reload.
- The month watermark and 3-month overlap are applied when staging loads the file, not at download.
- Shared HDX logic lives in `common.extract_hdx_files(source, dataset_id, files, required=..., full=...)`:
  select CSVs by name keyword, skip unchanged files, save raw. Reuse it for any other HDX file.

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
- `.env` needs `CONTACT_EMAIL` and `HAPI_APP_IDENTIFIER`. The identifier is generated once from an app name
  and email through HAPI's `encode_app_identifier` endpoint; every HAPI request is refused without it.
- HAPI IPC for Lebanon (checked Nov 18): 1,721 rows in two pages of 1,000; district P-codes for the Sep 2022,
  May 2023, Oct 2023 and Oct 2024 analyses; merged areas with code `LBN-XXX-XXX`; 28 duplicate keys;
  no population-group field. Details in `docs/plan.md`, section 2.
- Git identity: commits count only if the commit email is verified on the author's GitHub account.
  Reem's commits so far use two emails (`reem@stretchai.com`, `reem.marji2112@gmail.com`); both should be on her account.
- Merge pull requests with **merge commits**, not squash, so each commit keeps its author.
