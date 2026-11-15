# Lebanese Food Price Pipeline: WFP vs. World Bank Real Time Prices

DSC 620 – Data Engineering course project (pair): **Reem Marji** and **Karim Hallal**.

## Question

How have basic-food prices across Lebanese markets moved since 2019 relative to inflation and
the exchange rate, and how closely do WFP's observed prices match the World Bank's modeled
estimates?

## Sources

| Source | Type | Access | Update | Terms |
|---|---|---|---|---|
| [WFP Food Prices for Lebanon](https://data.humdata.org/dataset/wfp-food-prices-for-lebanon) | File (CSV) | HDX API finds the current file, code downloads it | Monthly | Open licence on HDX (CC BY-IGO, to confirm) |
| [World Bank Indicators API](https://api.worldbank.org/v2) – `FP.CPI.TOTL.ZG`, `PA.NUS.FCRF` | API (JSON) | REST, paginated | Yearly | CC BY 4.0 |
| [World Bank Real Time Prices, Lebanon](https://data.humdata.org/dataset/lebanon-real-time-prices) | File (3 CSVs) | HDX API finds the current files | Every 14 days | CC BY |

## Pipeline

```
sources ──► data/raw/ (untouched + manifest) ──► staging (one table per source)
        ──► data tests + quarantine ──► DuckDB star schema ──► Dash app
```

- **Warehouse:** `fact_price` (grain: one price per commodity, market, month and source) with
  `dim_date`, `dim_commodity`, `dim_market`, `dim_source`; yearly indicators joined by year.
- **Extensions:** scheduled runs with a run-log table, and CI (GitHub Actions).

## How to run

> Work in progress — the full pipeline is not implemented yet.

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env            # set CONTACT_EMAIL (used in the User-Agent)
python scripts/proof_of_sources.py   # proposal proof: pulls >= 50 records per source
python run_pipeline.py               # extract → transform → test → load (in progress)
python dashboard/app.py              # Dash app (in progress)
pytest
```

## Repository layout

```
run_pipeline.py        one command: extract, transform, test, load
src/extract/           one module per source (wfp, worldbank, rtp)
src/transform/         staging tables, mapping table, joins
src/quality/           data tests and quarantine
src/load/              star schema and idempotent loading
dashboard/app.py       Dash application
tests/                 unit tests (pytest)
scripts/               one-off scripts (proposal proof of access)
docs/                  proposal, project plan, diagrams, report, slides
```
