"""Structural check so pytest and CI have something to run; real unit tests come with each module."""
import importlib

MODULES = [
    "src.extract.common", "src.extract.wfp", "src.extract.worldbank", "src.extract.rtp_fx",
    "src.extract.hapi_ipc", "src.extract.watermark",
    "src.transform.stg_wfp", "src.transform.stg_worldbank", "src.transform.stg_rtp_fx",
    "src.transform.stg_ipc", "src.transform.rules", "src.transform.marts",
    "src.quality.tests", "src.quality.quarantine", "src.load.load",
]


def test_modules_import():
    for mod in MODULES:
        importlib.import_module(mod)
