"""Load: star schema in DuckDB, idempotent (a re-run gives identical tables).

fact_price  grain = one price per commodity, market, month and source (WFP observed, RTP modeled)
dim_date, dim_commodity, dim_market, dim_source
Yearly inflation and exchange-rate indicators are joined by year.
"""
