"""Build every staging table, in dependency order (stg_wfp needs stg_rtp_fx for BR2).

    stg_rtp_fx     one market LBP/USD rate per month
    stg_worldbank  one row per year: CPI inflation, CPI index (2019 = 100), official rate
    stg_wfp        one row per raw WFP price row, standardised, with BR1-BR3 and exclude_reason
    stg_ipc        one row per IPC area, analysis and phase, mapped to geo_key

Staging tables live in the warehouse file next to the star schema and are rebuilt every run.

Run:  python -m src.transform.staging     builds the staging tables in data/warehouse.duckdb
"""

from __future__ import annotations

import logging

import yaml

from src.load import load
from src.transform import raw, stg_ipc, stg_rtp_fx, stg_wfp, stg_worldbank

log = logging.getLogger(__name__)


def overlap_months(source: str, config_path=None) -> int:
    config = yaml.safe_load((config_path or load.BASKET_CONFIG).read_text(encoding="utf-8"))
    return int(config.get("overlap_months", {}).get(source, 0))


def build_all(con, watermarks: dict | None = None, manifest=None, root=None, seeds_dir=None) -> dict[str, int]:
    """Build the four staging tables. `watermarks` ({source: 'YYYY-MM...'}) limits WFP to the
    months from its watermark minus the overlap; omit it (or pass {}) to stage everything.
    Returns {table: rows}.
    """
    watermarks = watermarks or {}
    since = raw.months_from(watermarks.get("wfp"), overlap_months("wfp"))
    counts = {
        stg_rtp_fx.TABLE: stg_rtp_fx.build(con, manifest, root),
        stg_worldbank.TABLE: stg_worldbank.build(con, manifest, root),
        stg_wfp.TABLE: stg_wfp.build(con, manifest, root, seeds_dir, since),
        stg_ipc.TABLE: stg_ipc.build(con, manifest, root, seeds_dir),
    }
    return counts


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    con = load.connect()
    for table, n in build_all(con).items():
        print(f"  {table:<16} {n:>8} rows")
    con.close()


if __name__ == "__main__":
    main()
