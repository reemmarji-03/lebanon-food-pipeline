"""Placeholder so pytest runs; real unit tests (>= 6) come with each module."""
import importlib


def test_modules_import():
    for mod in ("src.config", "src.extract.wfp", "src.extract.worldbank", "src.extract.rtp"):
        importlib.import_module(mod)
