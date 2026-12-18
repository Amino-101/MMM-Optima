"""How a source column name is addressed.

This lives in the models layer, not with the CSV parser, because three layers
need the identical rule and they cannot all import each other: the parser keys
its rows by it, the schema inspector reports it, and `ColumnMapping` validates
against it. A schema importing a service to get at it would invert the
layering — and three private copies would drift, which they already had.
"""

from __future__ import annotations


def normalize_header(name: str) -> str:
    """Turn header text into the key a mapping addresses the column by.

    Lowercased with outer whitespace stripped. Inner spaces survive, so
    ``Media Spend (USD)`` is addressed as ``media spend (usd)`` — callers show
    the user the original text and send this.
    """
    return (name or "").strip().lower()
