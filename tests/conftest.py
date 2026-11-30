"""Shared pytest setup."""
import pytest

from src.extract import common


@pytest.fixture(autouse=True)
def _logs_in_tmp(tmp_path, monkeypatch):
    """No test writes to the real logs/ folder (log files, logs/run_status.json)."""
    monkeypatch.setattr(common, "LOGS", tmp_path / "logs")
