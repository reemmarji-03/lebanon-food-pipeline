# Instructions for AI coding agents

This repository is a DSC 620 (Data Engineering, LAU) pair project by Reem Marji and Karim Hallal:
an ELT pipeline from four public sources to a DuckDB warehouse and a Dash dashboard.
The commit history is graded as evidence of who did what, so follow these rules exactly.

## Before doing anything

1. Read `docs/STATUS.md`: what is done, what is next, and notes from the last session.
2. Read the relevant parts of `docs/plan.md`: decisions D1–D16 (section 4), business rules BR1–BR8
   (section 5), data tests T1–T15 (section 6), warehouse model (section 7) and task dependencies (section 12).
3. Only start a task whose "Needs first" tasks (plan, section 12) are already merged into `main`.
4. `docs/concepts.md` explains the techniques the course expects (pagination, watermarks, idempotent loading...).

## How to work

- Never commit to `main`. Start from an up-to-date `main` and create one branch per task, named as in
  the plan (`feat/...`, `fix/...`, `test/...`, `docs/...`, `ci/...`).
- Do not commit or push yourself unless the person asks: they commit their own work so it counts as theirs.
  Propose the files to stage and the commit message instead.
- Commit messages: `type(scope): summary`, type in feat, fix, test, docs, chore, ci.
- One logical change per commit; stage files by name, never `git add .`.
- Every new function gets a pytest unit test in `tests/`; `pytest` must pass before committing.
- Never commit `.env`, `data/`, `*.duckdb`, `logs/` or any key. Secrets are read from `.env` via `os.environ`.

## Rules the code must respect

- Raw responses are saved exactly as received under `data/raw/` with a manifest line (source, URL, time,
  record count, SHA-256) before any parsing. Raw files are never edited.
- HTTP: honest User-Agent with `CONTACT_EMAIL`; retry with exponential backoff on 429 and 5xx;
  fail immediately with the server's message on other 4xx.
- Locate HDX files through the HDX CKAN API by dataset id, never by hard-coded download URL.
- Staging follows the six steps in order (rename, cast, standardise, placeholders to NULL, keep latest,
  flag invalid rows) and never joins or aggregates.
- Rows are never silently dropped: failing rows go to `quarantine` with a test id and reason.
- Loading is idempotent (`CREATE OR REPLACE` for dimensions and marts, `INSERT OR REPLACE` on primary keys
  for facts). A second run must change nothing.
- The incremental watermark is saved only after a successful load.
- USD prices use the RTP market exchange rate, never the official rate.
- Do not change a decision (D1–D16) or rule (BR1–BR8) silently: say so and record it in `docs/STATUS.md`.

## At the end of every session

Update `docs/STATUS.md` in the same pull request: move the task to "Done", refresh "Ready next" from the
plan's dependency table, and write the handoff notes for whoever continues.
