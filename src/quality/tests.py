"""Data tests T1-T15, run on every pipeline run (see docs/plan.md, section 6).

Each test has a severity:
- stop        halt the run before loading
- quarantine  move failing rows to the quarantine table with a reason, continue
- warn        log and continue

Every run must satisfy: rows in = rows loaded + rows quarantined.
"""


def run_all(con, run_id: str) -> dict:
    """Run every data test against the staging and warehouse tables. TODO."""
    raise NotImplementedError
