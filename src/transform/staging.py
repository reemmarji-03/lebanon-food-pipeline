"""Transform: one staging table per source (stg_wfp, stg_worldbank, stg_rtp).

Rename, cast types, standardize values, placeholders -> missing, deduplicate, flag invalid rows.
Units normalized to LBP per kg or litre; USD derived from the exchange rate.
"""
