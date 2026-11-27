"""Business rules, one function each, each with at least one unit test (tests/test_rules.py).

BR1 unit normalisation   price_std = price / quantity_in_std_unit (seeds/units.csv)
BR2 USD conversion       price_usd_std = price_lbp_std / market_rate(month) from RTP
BR3 observed price       pricetype == Retail and priceflag == actual
BR4 basket index         chain-linked (config/basket.yml): district-month equal-weight mean of item
                         relatives, only when >= 70 % of the basket's items are present
BR5 Phase 3+ share       (pop_phase3 + pop_phase4 + pop_phase5) / pop_analysed
BR6 governorate roll-up  sum(phase3plus_pop) / sum(pop_analysed) over its districts
BR7 basket at analysis   mean BR4 index (USD) over the analysis's current period
BR8 basket rise          BR7 / 100 - 1

BR1-BR3 are applied in staging (src/transform/stg_wfp.py), because data tests T4 and T9 check
their results on stg_wfp. BR4-BR8 are applied by src/transform/marts.py to the fact tables.
All functions here are pure pandas: no database, so the unit tests feed them small frames.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import pandas as pd

OBSERVED_PRICETYPE = "Retail"
OBSERVED_PRICEFLAG = "actual"
PHASE3PLUS = ("3", "4", "5")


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


# --------------------------------------------------------------------------------------- BR4

@dataclass(frozen=True)
class Basket:
    """config/basket.yml as numbers: months as YYYYMM integers (date_key)."""
    base: int
    link: int
    old: tuple[str, ...]
    new: tuple[str, ...]
    min_share: float

    @classmethod
    def from_config(cls, config: dict) -> "Basket":
        key = lambda m: int(str(m).replace("-", "")[:6])
        return cls(key(config["base_month"]), key(config["link_month"]), tuple(config["baskets"]["old"]),
                   tuple(config["baskets"]["new"]), float(config["min_item_share"]))

    def min_items(self, basket: tuple[str, ...]) -> int:
        """Smallest item count that reaches min_share (0.7 of 5 -> 4, 0.7 of 8 -> 6)."""
        return math.ceil(self.min_share * len(basket) - 1e-9)


def _relatives(prices: pd.DataFrame, items: tuple[str, ...], ref_month: int, months: pd.Series,
               value: str, min_items: int) -> pd.DataFrame:
    """Per (geo_key, date_key): mean of price / price at ref_month over the items present, and the count.

    An item counts in a month only if it has a price that month AND at ref_month in the same district.
    Rows below min_items get index NaN (BR4's 70 % rule).
    """
    p = prices[prices["commodity_key"].isin(items) & months & prices[value].gt(0)]
    ref = p.loc[p["date_key"] == ref_month, ["geo_key", "commodity_key", value]].rename(columns={value: "ref"})
    p = p.merge(ref, on=["geo_key", "commodity_key"], how="inner")
    p = p.assign(rel=p[value] / p["ref"])
    out = p.groupby(["geo_key", "date_key"]).agg(mean_rel=("rel", "mean"), n_items=("rel", "size")).reset_index()
    out.loc[out["n_items"] < min_items, "mean_rel"] = math.nan
    return out


def br4_basket_index(prices: pd.DataFrame, basket: Basket, value: str = "price_usd_std") -> pd.DataFrame:
    """BR4, chain-linked basket index per district and month (base month = 100).

    `prices`: one row per (geo_key, commodity_key, date_key) with a price column `value`
    (district prices: the median of the district's markets, built by marts.py).

    - base month .. link month: old basket, item price / its base-month price, x 100.
    - after the link month: index(link) x mean(item price / its link-month price) over the new basket.
    - a district-month counts only if >= min_share of that basket's items have both prices; otherwise
      no row. A district without an old-basket index at the link month has no index after it either
      (nothing to chain on).
    Returns geo_key, date_key, basket ('old' | 'new'), index, n_items.
    """
    cols = ["geo_key", "date_key", "basket", "index", "n_items"]
    d = prices["date_key"]
    old = _relatives(prices, basket.old, basket.base, d.between(basket.base, basket.link), value,
                     basket.min_items(basket.old))
    old = old.assign(basket="old", index=100 * old["mean_rel"]).dropna(subset=["index"])

    new = _relatives(prices, basket.new, basket.link, d >= basket.link, value, basket.min_items(basket.new))
    new = new[new["date_key"] > basket.link]
    level = old.loc[old["date_key"] == basket.link, ["geo_key", "index"]].rename(columns={"index": "level_at_link"})
    new = new.merge(level, on="geo_key", how="inner")
    new = new.assign(basket="new", index=new["level_at_link"] * new["mean_rel"]).dropna(subset=["index"])

    out = pd.concat([old[cols], new[cols]], ignore_index=True)
    return out.sort_values(["geo_key", "date_key"]).reset_index(drop=True)


def br4_rollup(district_index: pd.DataFrame, geo: pd.DataFrame) -> pd.DataFrame:
    """BR4 above district level: governorate and national index = mean of the districts that have one
    that month (equal weight). `geo` maps district_pcode -> governorate_pcode.

    The set of districts changes over time (from Jun 2023 WFP prices food in only 8 markets), so n_districts
    is returned with every row and should be shown with the series.
    """
    d = district_index.merge(geo[["district_pcode", "governorate_pcode"]],
                             left_on="geo_key", right_on="district_pcode", how="inner")
    value_cols = [c for c in d.columns if c.startswith("index")]
    agg = {c: (c, "mean") for c in value_cols} | {"n_items": ("n_items", "min"), "n_districts": ("geo_key", "nunique")}
    gov = d.groupby(["governorate_pcode", "date_key", "basket"]).agg(**agg).reset_index() \
        .rename(columns={"governorate_pcode": "geo_key"}).assign(level="governorate")
    nat = d.groupby(["date_key", "basket"]).agg(**agg).reset_index().assign(geo_key="LBN", level="national")
    return pd.concat([gov, nat], ignore_index=True)


# --------------------------------------------------------------------------------------- BR5, BR6

def br5_phase3plus(ipc: pd.DataFrame) -> pd.DataFrame:
    """BR5 per (analysis_key, geo_key): phase3plus_pop = population in phases 3 + 4 + 5 (from counts, not
    by adding rounded fractions), pop_analysed, phase3plus_share. Falls back to HAPI's '3+' row only
    when phases 3-5 are all missing for that area.
    """
    key = ["analysis_key", "geo_key"]
    by_phase = ipc[ipc["ipc_phase"].isin(PHASE3PLUS)].groupby(key)["population_in_phase"].sum(min_count=1)
    reported = ipc[ipc["ipc_phase"] == "3+"].groupby(key)["population_in_phase"].max()
    analysed = ipc.groupby(key)["population_analysed"].max()
    out = pd.DataFrame({"pop_analysed": analysed})
    out["phase3plus_pop"] = by_phase.reindex(out.index).fillna(reported.reindex(out.index))
    out["phase3plus_share"] = out["phase3plus_pop"] / out["pop_analysed"].where(out["pop_analysed"] > 0)
    return out.reset_index()


def br6_governorate_rollup(shares: pd.DataFrame, geo: pd.DataFrame) -> pd.DataFrame:
    """BR6: governorate share = sum(phase3plus_pop) / sum(pop_analysed) over the governorate's areas:
    its districts plus any merged area already mapped to the governorate itself (D12).

    `shares` = br5 output; `geo` = dim_geography (geo_key, level, governorate_pcode).
    n_areas = how many areas were summed: a governorate whose districts were partly reported
    covers only those areas.
    """
    g = geo.set_index("geo_key")[["level", "governorate_pcode"]]
    s = shares.join(g, on="geo_key")
    s = s[s["level"].isin(["district", "governorate"]) & s["governorate_pcode"].notna()]
    out = s.groupby(["analysis_key", "governorate_pcode"]).agg(
        phase3plus_pop=("phase3plus_pop", "sum"), pop_analysed=("pop_analysed", "sum"),
        n_areas=("geo_key", "nunique")).reset_index().rename(columns={"governorate_pcode": "geo_key"})
    out["phase3plus_share"] = out["phase3plus_pop"] / out["pop_analysed"].where(out["pop_analysed"] > 0)
    return out


# --------------------------------------------------------------------------------------- BR7, BR8

def br7_basket_at_analysis(index: pd.DataFrame, analyses: pd.DataFrame, value: str = "index_usd") -> pd.DataFrame:
    """BR7 per (geo_key, analysis_key): mean of the monthly index over the analysis period (D13),
    from the month of period_start to the month of period_end, inclusive.

    `analyses`: analysis_key, start_key, end_key (YYYYMM). Returns basket_index_at_ipc, n_months,
    n_basket_items (the fewest items behind any month used). Areas with no index in the period: no row.
    """
    m = index.merge(analyses, how="cross")
    m = m[m["date_key"].between(m["start_key"], m["end_key"]) & m[value].notna()]
    return m.groupby(["geo_key", "analysis_key"]).agg(
        basket_index_at_ipc=(value, "mean"), n_months=(value, "size"),
        n_basket_items=("n_items", "min")).reset_index()


def br8_basket_rise(basket_index_at_ipc: pd.Series) -> pd.Series:
    """BR8: rise since the base month as a fraction (index 160 -> 0.60, i.e. +60 %)."""
    return basket_index_at_ipc / 100 - 1
