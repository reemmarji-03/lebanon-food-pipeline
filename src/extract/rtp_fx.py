"""Extract World Bank Real Time Prices, Lebanon: exchange-rate file only.

File (CSV) located through the HDX CKAN API. Market LBP/USD rate used for all USD
conversion (BR2). Incremental: watermark on month + overlap, updated every 14 days.
"""

def extract(full: bool = False) -> int:
    """TODO."""
    raise NotImplementedError
