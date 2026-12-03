"""CI end-to-end check of the dashboard: both pages and every callback, on the warehouse a pipeline run just built.

Runs after `python run_pipeline.py` in the CI end-to-end job. It calls the same functions the browser triggers
(no browser needed) and fails if any of them raises or returns an empty page. Not a visual check: the figures
are covered by tests/test_dashboard.py, this proves the app works on a warehouse the pipeline really produced.

Run:  python scripts/ci_dashboard_check.py
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from dashboard import app as A  # noqa: E402
from dashboard import data  # noqa: E402


def main() -> int:
    if not data.available():
        print("no warehouse: run the pipeline first")
        return 1
    checks = {
        "results page": lambda: A.page_for("/"),
        "engineering page": lambda: A.page_for("/engineering"),
        "chart 1 (LBP, Lebanon)": lambda: A.update_trend(None, None, "LBP", [2019, 2026], []),
        "chart 1 (USD, a district, an item)": lambda: A.update_trend(None, "LB11", "USD", [2019, 2026], ["bread_pita"]),
        "chart 2": lambda: A.update_ranked(None, "USD", [2019, 2026]),
        "treemap": lambda: A.update_treemap("USD", [2019, 2026]),
        "scatter, map, phase bars": lambda: A.update_scatter("2023-10-01|current", None),
    }
    failed = 0
    for name, call in checks.items():
        try:
            out = call()
            ok = out is not None and len(str(out)) > 100
            print(f"  {'ok  ' if ok else 'EMPTY'} {name}")
            failed += not ok
        except Exception as exc:                       # report every check, not just the first failure
            print(f"  FAIL {name}: {type(exc).__name__}: {exc}")
            failed += 1
    print(f"dashboard: {len(checks) - failed} of {len(checks)} checks passed")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
