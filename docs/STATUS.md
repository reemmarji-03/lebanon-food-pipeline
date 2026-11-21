# Project status and handoff

We work one at a time. Whoever finishes a session updates this file in the same pull request,
then tells the other person it is their turn.

**Last updated:** Nov 21, 2026 by Karim · **Target:** feature complete Dec 1, submission Dec 8, 9:00 AM

## Milestones

| Milestone | Target | State |
| --- | --- | --- |
| 1. Every source lands in `data/raw/` from one command | Sun Nov 22 | In progress (HTTP client and WFP extractor done) |
| 2. Full run loads the warehouse; a second run changes nothing | Fri Nov 27 | Not started |
| 3. Feature complete, report and slides done, `v1.0` tagged | Tue Dec 1 | Not started |

## Done

| Task | Who | Branch / PR |
| --- | --- | --- |
| Repository scaffold (layout, stubs, README, `.gitignore`, `.env.example`, requirements) | Reem | `main`, 623292b |
| Proposal proof of access (`scripts/proof_of_sources.py`) | Reem | `main` |
| Plan, concepts guide, agent instructions, this status file | Karim | `docs/plan`, PR #1 |
| Missing `src/quality/tests.py` stub so the smoke test passes | Karim | `fix/smoke-test`, PR #2 |
| HTTP client and raw writer (`src/extract/common.py`) with 8 unit tests | Karim | `feat/extract-common` |
| WFP extractor (`src/extract/wfp.py`): prices and markets CSVs, skip if unchanged on HDX, 6 unit tests | Karim | `feat/extract-wfp` |

## Ready next (dependencies already met)

Pick from the top. Full dependency table: `docs/plan.md`, section 12.

1. `src/extract/worldbank.py`: World Bank API extractor with `page`/`per_page` pagination.
2. `src/extract/rtp_fx.py`: RTP exchange-rate file extractor (same pattern as `wfp.py`).
3. `src/extract/hapi_ipc.py`: HAPI IPC extractor with `limit`/`offset` pagination.
4. `docs/profiling/wfp.md`: profile the raw WFP prices and markets files (now available locally).
5. `src/load/schema.sql`: dimensions, both facts, `quarantine`, `run_log`, with primary keys (plan, section 7).
6. `dashboard/app.py`: Dash layout skeleton with filters and four empty charts on fake data.

## Running what exists

- `python -m src.extract.wfp` downloads the WFP prices and markets CSVs to `data/raw/wfp/<date>/` and
  adds two manifest lines. A second run skips both files unless HDX reports a new `last_modified`
  (kept in `data/state/hdx_last_modified.json`); `--full` forces a download.
- The month watermark and 3-month overlap are applied when staging loads the file, not at download.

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
- `.env` needs `CONTACT_EMAIL` and `HAPI_APP_IDENTIFIER`. The identifier is generated once from an app name
  and email through HAPI's `encode_app_identifier` endpoint; every HAPI request is refused without it.
- HAPI IPC for Lebanon (checked Nov 18): 1,721 rows in two pages of 1,000; district P-codes for the Sep 2022,
  May 2023, Oct 2023 and Oct 2024 analyses; merged areas with code `LBN-XXX-XXX`; 28 duplicate keys;
  no population-group field. Details in `docs/plan.md`, section 2.
- Git identity: commits count only if the commit email is verified on the author's GitHub account.
  Reem's commits so far use two emails (`reem@stretchai.com`, `reem.marji2112@gmail.com`); both should be on her account.
- Merge pull requests with **merge commits**, not squash, so each commit keeps its author.
