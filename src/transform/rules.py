"""Business rules, one function each, each with at least one unit test.

BR1 unit normalisation   price_std = price / quantity_in_std_unit (seeds/units.csv)
BR2 USD conversion       price_usd_std = price_lbp_std / market_rate(month) from RTP
BR3 observed price       pricetype == Retail and priceflag == actual
BR4 basket index         district-month equal-weight mean of item indices (Jan 2019 = 100),
                         only when >= 70 % of basket items are present
BR5 Phase 3+ share       (pop_phase3 + pop_phase4 + pop_phase5) / pop_analysed
BR6 governorate roll-up  sum(phase3plus_pop) / sum(pop_analysed) over its districts
BR7 basket at analysis   mean BR4 index (USD) over the analysis's current period
BR8 basket rise          BR7 / 100 - 1
"""
