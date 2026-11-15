"""Data tests run on every pipeline run, each with a severity (stop, quarantine, warn).

Planned (>= 8): unique keys, not-null, accepted values, value ranges,
relationships (fact -> dimensions), row counts.
Failing rows go to a quarantine table with the reason.
"""
