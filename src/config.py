"""Shared settings: paths, User-Agent, timeouts."""
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data"
RAW = DATA / "raw"
MANIFEST = RAW / "manifest.csv"
WAREHOUSE = DATA / "warehouse.duckdb"
LOGS = ROOT / "logs"

CONTACT = os.getenv("CONTACT_EMAIL", "")
USER_AGENT = f"DSC620-LAU-student-project (course project; contact: {CONTACT})"
TIMEOUT = 60
HDX_API = "https://data.humdata.org/api/3/action"
