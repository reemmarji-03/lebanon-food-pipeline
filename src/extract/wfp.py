"""Extract WFP food prices for Lebanon.

File (CSV) located through the HDX CKAN API (package_show, dataset id
wfp-food-prices-for-lebanon), never a hard-coded URL.
Incremental: watermark on month + 3-month overlap (recent months get revised).
"""

def extract(full: bool = False) -> int:
    """TODO"""
    raise NotImplementedError
