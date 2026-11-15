"""Extract: WFP food prices for Lebanon (CSV on HDX). Monthly; incremental with a saved watermark and an overlap window (recent months get revised).

Raw responses are saved untouched in data/raw/wfp/ and logged in the manifest.
"""


def extract(full: bool = False) -> int:
    """Pull the source and return the number of records saved.

    TODO: implement (see scripts/proof_of_sources.py for the working proof of access).
    """
    raise NotImplementedError
