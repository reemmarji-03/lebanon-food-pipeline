"""Dash application; reads only the DuckDB warehouse.

Filters: governorate, district, commodity (multi), currency LBP/USD, date range.
Chart 1  basket index with market FX and CPI overlays, crisis events marked   Q1, Q2
Chart 2  % change since 2019 (USD) by governorate or district, ranked         Q3
Chart 3  basket rise vs Phase 3+ share per district and analysis + map        Q4
Chart 4  national Phase 3+ share over IPC periods (projections dashed)        Q5
Health tab: run log and quarantine counts by reason.
Callbacks: filters update every chart; clicking a governorate filters charts 1 and 2.
"""
