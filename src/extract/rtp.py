"""Extract: World Bank Real Time Prices for Lebanon (3 CSVs on HDX: food, energy, unofficial exchange rate). Every 14 days; incremental with watermark + overlap.

Raw responses are saved untouched in data/raw/rtp/ and logged in the manifest.
"""


def extract(full: bool = False) -> int:
    """Pull the source and return the number of records saved.

    TODO: implement (see scripts/proof_of_sources.py for the working proof of access).
    """
    raise NotImplementedError
