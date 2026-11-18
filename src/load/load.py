"""Load the DuckDB warehouse idempotently.

Dimensions and mart_* tables: CREATE OR REPLACE.
fact_price, fact_food_insecurity: INSERT OR REPLACE on their primary keys.
A second run must produce identical tables (tests/test_idempotency.py).
"""

def load_dimensions(con) -> None:
    """TODO."""
    raise NotImplementedError

def load_facts(con) -> None:
    """TODO."""
    raise NotImplementedError
