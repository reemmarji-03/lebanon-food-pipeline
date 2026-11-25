"""Unit tests for the business rules in src/transform/rules.py."""
import math

import pandas as pd

from src.transform import rules


def test_br1_divides_by_quantity_and_nulls_unknown_units():
    out = rules.br1_price_per_std_unit(pd.Series([900.0, 50000.0, 100.0, 100.0]),
                                       pd.Series([0.9, 5, None, 0]))
    assert out[0] == 1000.0 and out[1] == 10000.0
    assert math.isnan(out[2]) and math.isnan(out[3])


def test_br2_uses_market_rate_and_nulls_missing_rate():
    out = rules.br2_usd(pd.Series([89500.0, 1000.0]), pd.Series([89500.0, None]))
    assert out[0] == 1.0
    assert math.isnan(out[1])


def test_br3_only_retail_actual_is_observed():
    out = rules.br3_is_observed(pd.Series(["Retail", "Retail", "Wholesale"]),
                                pd.Series(["actual", "aggregate", "actual"]))
    assert out.tolist() == [True, False, False]
