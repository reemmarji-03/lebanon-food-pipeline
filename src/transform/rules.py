"""Business rules, one function each, each with at least one unit test (tests/test_rules.py).

BR1 unit normalisation   price_std = price / quantity_in_std_unit (seeds/units.csv)
BR2 USD conversion       price_usd_std = price_lbp_std / market_rate(month) from RTP
BR3 observed price       pricetype == Retail and priceflag == actual
BR4 basket index         chain-linked (config/basket.yml): district-month equal-weight mean of item
                         relatives, only when >= 70 % of the basket's items are present     (TODO)
BR5 Phase 3+ share       (pop_phase3 + pop_phase4 + pop_phase5) / pop_analysed             (TODO)
BR6 governorate roll-up  sum(phase3plus_pop) / sum(pop_analysed) over its districts        (TODO)
BR7 basket at analysis   mean BR4 index (USD) over the analysis's current period           (TODO)
BR8 basket rise          BR7 / 100 - 1                                                     (TODO)

BR1-BR3 are applied in staging (src/transform/stg_wfp.py), because data tests T4 and T9 check
their results on stg_wfp.
"""

from __future__ import annotations

import pandas as pd

OBSERVED_PRICETYPE = "Retail"
OBSERVED_PRICEFLAG = "actual"


def br1_price_per_std_unit(price: pd.Series, quantity: pd.Series) -> pd.Series:
    """BR1: LBP per kg, litre or item. NULL when the unit has no quantity (unknown unit, D4)."""
    q = pd.to_numeric(quantity, errors="coerce")
    return pd.to_numeric(price, errors="coerce") / q.where(q > 0)


def br2_usd(price_lbp_std: pd.Series, market_rate: pd.Series) -> pd.Series:
    """BR2: USD per standard unit at the RTP market rate of the month (D5).

    NULL when the month has no market rate; T8 quarantines those rows. Never the official rate.
    """
    rate = pd.to_numeric(market_rate, errors="coerce")
    return pd.to_numeric(price_lbp_std, errors="coerce") / rate.where(rate > 0)


def br3_is_observed(pricetype: pd.Series, priceflag: pd.Series) -> pd.Series:
    """BR3: a WFP row is an observed price only if it is Retail and actual (D6)."""
    return (pricetype == OBSERVED_PRICETYPE) & (priceflag == OBSERVED_PRICEFLAG)
