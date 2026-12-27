"""Finds the columns we need in a CSV file, whatever they happen to be called.

The same government field can be headed "CrossingID", "Crossing ID" or
"CROSSING_ID" depending on how the file was exported. The rest of the
pipeline shouldn't care, so it uses our own *logical* names ("crossing_id")
and this module translates:

    cols = resolve(reader.fieldnames, INVENTORY_COLUMNS)  # once per file
    row = Row(raw_row, cols)                              # once per line
    row["crossing_id"]

The logical names and their possible spellings are listed in config.py.
"""

import csv
import re
import sys

# Python refuses CSV cells over 128 KB by default, and one oversized comment
# would stop the whole build. Raise the limit for every file we read.
csv.field_size_limit(min(sys.maxsize, 2**31 - 1))


def normalize(name):
    """Reduce a header to lowercase letters and digits: "Crossing ID" -> "crossingid"."""
    return re.sub(r"[^a-z0-9]", "", (name or "").lower())


def resolve(header, mapping):
    """Match a file's header against our lists of candidate names.

    Returns {logical_name: header_in_this_file}, with None for a field the
    file doesn't have. Candidates are tried in order, so put the most
    trustworthy spelling first in config.py.
    """
    actual_by_normalized = {}
    for name in header:
        # setdefault keeps the first of two headers that normalize the same.
        actual_by_normalized.setdefault(normalize(name), name)

    resolved = {}
    for logical, candidates in mapping.items():
        matches = (actual_by_normalized.get(normalize(c)) for c in candidates)
        resolved[logical] = next((m for m in matches if m is not None), None)
    return resolved


class Row:
    """One CSV row, read by logical name.

    A missing column and an empty cell both read as "". Callers therefore
    never need to check whether a column exists before using it.
    """

    # The inventory has hundreds of thousands of rows and each gets a Row.
    # __slots__ keeps them small by not giving every object its own dict.
    __slots__ = ("_row", "_cols")

    def __init__(self, row, cols):
        self._row = row
        self._cols = cols

    def __getitem__(self, logical):
        header = self._cols.get(logical)
        if header is None:
            return ""
        return self._row.get(header) or ""
