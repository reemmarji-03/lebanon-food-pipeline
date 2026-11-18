"""Extract IPC acute food insecurity from HDX HAPI.

API (JSON): /api/v2/food-security-nutrition-poverty/food-security, limit / offset
pagination, app_identifier from .env (HAPI_APP_IDENTIFIER). One raw file per page.
Incremental: watermark on analysis start + upsert on (area, period start, type, phase) (D15).
"""

def extract(full: bool = False) -> int:
    """TODO"""
    raise NotImplementedError
