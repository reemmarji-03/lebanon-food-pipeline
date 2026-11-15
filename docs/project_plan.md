# Project plan

Final submission: **Mon Dec 8, 2026, 9:00 AM** (repo tagged `v1.0`, report PDF, slides PDF).
Presentations Dec 8–11. Internal target: everything done **Sun Dec 6**.

Owners: **R** = Reem, **K** = Karim, **R+K** = both.

## Week 1 — Nov 15–21: setup and extraction
- [ ] Repo, layout, README, requirements, `.env.example`, `.gitignore` (R)
- [ ] Add Karim as collaborator, add instructor (R)
- [ ] `src/extract/wfp.py`: full load, raw + manifest (R)
- [ ] `src/extract/worldbank.py`: pagination, errors, retries (R)
- [ ] `src/extract/rtp.py`: 3 CSVs, raw + manifest (R)
- [ ] Profile each source (columns, nulls, units, market/commodity names) (K)
- [ ] Draft commodity/market mapping WFP ↔ RTP (K)

## Week 2 — Nov 22–28: incremental, staging, tests
- [ ] Incremental extraction with saved watermark + overlap window (WFP, RTP) (R)
- [ ] Staging tables `stg_wfp`, `stg_worldbank`, `stg_rtp` (K)
- [ ] Unit normalization (LBP per kg/litre), USD via exchange rate — business rules (K)
- [ ] ≥ 2 joins with row-count checks (K)
- [ ] ≥ 8 data tests with severity + quarantine table (K)
- [ ] Start Dash tutorial, dashboard skeleton (R+K)

## Week 3 — Nov 29–Dec 5: warehouse, dashboard, extensions
- [ ] Star schema in DuckDB: `fact_price` + 4 dims, idempotent load (R)
- [ ] `run_pipeline.py` end to end, logging, run-log table (R)
- [ ] Dash: 3 charts, ≥ 2 callbacks, analysis + pipeline-health tabs (K)
- [ ] Extension 1: scheduled runs (GitHub Actions cron) + run log (R)
- [ ] Extension 2: CI — pytest + small end-to-end run on every push (K)
- [ ] ≥ 6 pytest unit tests (R+K, each for own modules)

## Dec 5–7: report, slides, release
- [ ] Fresh-clone test of README (R+K)
- [ ] Report 8–12 pages, 10 sections incl. contributions + AI disclosure (R+K)
- [ ] Architecture + star schema diagrams (R+K)
- [ ] Slides, 15 min, both present; rehearse live demo (R+K)
- [ ] Tag `v1.0` (R)
