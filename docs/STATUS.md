# Project status and handoff

We work one at a time. Whoever finishes a session updates this file in the same pull request,
then tells the other person it is their turn.

**Last updated:** Nov 20, 2026 by Karim · **Target:** feature complete Dec 1, submission Dec 8, 9:00 AM

## Milestones

| Milestone | Target | State |
| --- | --- | --- |
| 1. Every source lands in `data/raw/` from one command | Sun Nov 22 | Not started |
| 2. Full run loads the warehouse; a second run changes nothing | Fri Nov 27 | Not started |
| 3. Feature complete, report and slides done, `v1.0` tagged | Tue Dec 1 | Not started |

## Done

| Task | Who | Branch / commit |
| --- | --- | --- |
| Repository scaffold (layout, stubs, README, `.gitignore`, `.env.example`, requirements) | Reem | `main`, 623292b |
| Proposal proof of access (`scripts/proof_of_sources.py`) | Reem | `main` |
| Plan, concepts guide, agent instructions, this status file | Karim | `docs/plan` (PR) |
| Missing `src/quality/tests.py` stub so the smoke test passes | Karim | `fix/smoke-test` (PR) |

## Ready next (dependencies already met)

Pick from the top. Full dependency table: `docs/plan.md`, section 12.

1. `src/extract/common.py`: HTTP client (User-Agent, retries, backoff, 429) and raw writer with manifest and SHA-256, plus `tests/test_common.py`. Unblocks all four extractors.
2. `src/load/schema.sql`: dimensions, both facts, `quarantine`, `run_log`, with primary keys (plan, section 7).
3. `dashboard/app.py`: Dash layout skeleton with filters and four empty charts on fake data.

After `common.py` is merged: the four extractors (`wfp.py`, `worldbank.py`, `rtp_fx.py`, `hapi_ipc.py`), in any order.

## Handoff notes

- `scripts/proof_of_sources.py` already pulls WFP, World Bank and RTP; reuse its logic in the extractors
  (it handles the HDX package lookup and the HXL tag row).
- `.env` needs `CONTACT_EMAIL` and `HAPI_APP_IDENTIFIER`. The identifier is generated once from an app name
  and email through HAPI's `encode_app_identifier` endpoint; every HAPI request is refused without it.
- HAPI IPC for Lebanon (checked Nov 18): 1,721 rows in two pages of 1,000; district P-codes for the Sep 2022,
  May 2023, Oct 2023 and Oct 2024 analyses; merged areas with code `LBN-XXX-XXX`; 28 duplicate keys;
  no population-group field. Details in `docs/plan.md`, section 2.
- Git identity: commits count only if the commit email is verified on the author's GitHub account.
  Reem's commits so far use two emails (`reem@stretchai.com`, `reem.marji2112@gmail.com`); both should be on her account.
- Merge pull requests with **merge commits**, not squash, so each commit keeps its author.
