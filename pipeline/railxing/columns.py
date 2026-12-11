"""Matching logical field names to whatever headers a CSV export uses."""

import re


def normalize(name):
    return re.sub(r"[^a-z0-9]", "", (name or "").lower())


def resolve(header, mapping):
    """Returns {logical_name: actual_header or None}."""
    by_norm = {}
    for h in header:
        by_norm.setdefault(normalize(h), h)
    out = {}
    for logical, candidates in mapping.items():
        out[logical] = None
        for c in candidates:
            hit = by_norm.get(normalize(c))
            if hit is not None:
                out[logical] = hit
                break
    return out


class Row:
    """Read a CSV row by logical name."""

    __slots__ = ("_row", "_cols")

    def __init__(self, row, cols):
        self._row = row
        self._cols = cols

    def __getitem__(self, logical):
        h = self._cols.get(logical)
        if h is None:
            return ""
        return self._row.get(h) or ""
