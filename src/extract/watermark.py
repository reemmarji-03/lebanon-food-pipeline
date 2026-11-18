"""Incremental-extraction watermarks.

One watermark per source in data/state/watermarks.json. Saved only after the load
succeeds; WFP and RTP re-read a 3-month overlap window (config/basket.yml).
"""

def read(source: str):
    """TODO."""
    raise NotImplementedError

def save(source: str, value: str) -> None:
    """TODO."""
    raise NotImplementedError
