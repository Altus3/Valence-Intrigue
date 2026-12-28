"""Step 3 of the pipeline: find low bridges and overpasses.

    python -m railxing.structures --nbi raw/nbi.txt --out ../web/public/data

The source is the FHWA's National Bridge Inventory (NBI). For a truck, a
bridge can be too low in two different ways:

* under clearance: the room for traffic passing beneath it.
* over clearance: the room for traffic driving across it, where there is
  something overhead such as a steel truss or a covered bridge's roof.

How the file is organized
-------------------------
One bridge can take up several rows. A row's "record type" says which:

    1           the road carried on the bridge. One per bridge.
    2, or A-Z   a road passing underneath. One row for each.

So read_structures() gathers all the rows of a bridge before judging it.

Clearances are meters in the file and inches everywhere after it is read,
because US drivers and signs use feet and inches.

Writes, under OUT/structures/:

    meta.json           counts and the list of tiles
    index.json          structures under 14 ft 6 in, shown at any zoom
    tiles/LAT_LON.json  every structure we kept, in 1-degree squares
"""

import argparse
import csv
import datetime as dt
import os
import sys
from collections import defaultdict

from . import codes
from .build import write_json, write_tiles
from .columns import Row, resolve
from .config import NBI_COLUMNS
from .geo import TILE_DEG, tile_key, valid_coords

IN_PER_M = 39.3701
UNLIMITED_M = 30           # the file uses 99.99 and similar to mean "no limit"
INDEX_MAX_IN = 14 * 12 + 6

# What the digit in "route prefix" (item 5B) stands for.
ROUTE_PREFIXES = {"1": "I", "2": "US", "3": "SR", "4": "CR", "5": "CITY"}


# ------------------------------------------------------- reading NBI values

def unquote(value):
    """Trim spaces and one pair of surrounding single quotes."""
    v = (value or "").strip()
    if len(v) >= 2 and v[0] == v[-1] == "'":
        v = v[1:-1].strip()
    return v


def clearance_in(value):
    """Convert a clearance to inches. None if unlimited, zero or missing.

    The file has meters, either as "4.11" or as "0411" with the decimal point
    left out.
    """
    v = unquote(value)
    if not v:
        return None
    try:
        meters = float(v) if "." in v else int(v) / 100
    except ValueError:
        return None
    if meters <= 0 or meters >= UNLIMITED_M:
        return None
    return round(meters * IN_PER_M, 1)


def nbi_coord(value, is_lon):
    """Convert an NBI latitude or longitude to decimal degrees.

    The NBI runs degrees, minutes and seconds together. Latitude "37390036"
    is 37 degrees, 39 minutes, 00.36 seconds. Longitude has a third digit for
    degrees and no minus sign, although the US is west (negative). Ordinary
    decimal degrees are accepted too.
    """
    v = unquote(value)
    if not v:
        return None
    if "." in v:
        try:
            degrees = abs(float(v))
        except ValueError:
            return None
        if degrees <= 180:
            return -degrees if is_lon else degrees
        v = v.split(".")[0]  # too big for degrees, so it is the packed form
    if not v.isdigit():
        return None

    degree_digits = 3 if is_lon else 2
    v = v.zfill(degree_digits + 6)  # put back any leading zeros that were lost
    degrees = int(v[:degree_digits])
    minutes = int(v[degree_digits:degree_digits + 2])
    seconds = int(v[degree_digits + 2:]) / 100
    if minutes >= 60 or seconds >= 60:
        return None
    result = degrees + minutes / 60 + seconds / 3600
    return -result if is_lon else result


def route_ref(prefix, number):
    """Make a short road name such as "I 35", or "" if there is no number."""
    number = unquote(number).lstrip("0")
    if not number:
        return ""
    return f"{ROUTE_PREFIXES.get(unquote(prefix), '')} {number}".strip()


# --------------------------------------------------------- reading the file

def open_nbi(path):
    """Open an NBI file. Most quote text with ' but some use the usual "."""
    f = open(path, newline="", encoding="utf-8-sig", errors="replace")
    first_line = f.readline()
    f.seek(0)
    quote = "'" if first_line.lstrip().startswith("'") or ",'" in first_line else '"'
    return f, csv.DictReader(f, quotechar=quote)


def read_structures(path, log=print):
    """Read the file and gather each bridge's rows into one dict.

    Returns {id: structure}. Structure numbers are unique only within a
    state, so the id is "state-number".
    """
    f, reader = open_nbi(path)
    with f:
        header = [unquote(h) for h in (reader.fieldnames or [])]
        reader.fieldnames = header
        cols = resolve(header, NBI_COLUMNS)
        log("NBI columns", cols)
        for required in ("structure", "latitude", "longitude"):
            if not cols[required]:
                raise SystemExit(f"{path}: no {required} column found; see railxing.build --print-columns")

        structures = defaultdict(lambda: {"under": [], "over": None, "under_refs": [], "len": None})
        for raw in reader:
            row = Row(raw, cols)
            number = unquote(row["structure"])
            if not number:
                continue
            key = f"{unquote(row['state'])}-{number}"
            s = structures[key]
            s["id"] = key
            _add_common_fields(s, row)
            if (unquote(row["record_type"]).upper() or "1") == "1":
                _add_road_on_bridge(s, row)
            else:
                _add_road_underneath(s, row)
    return structures


def _add_common_fields(s, row):
    """Status and location, which any of the bridge's rows may supply."""
    if unquote(row["status"]).upper() == "K":  # K = closed to all traffic
        s["closed"] = True
    if "lat" not in s:
        coords = valid_coords(nbi_coord(row["latitude"], False), nbi_coord(row["longitude"], True))
        if coords:
            s["lat"], s["lon"] = coords


def _add_road_on_bridge(s, row):
    """Record type 1: describes the bridge itself."""
    s["carried"] = unquote(row["carried"])
    s["features"] = unquote(row["features"])
    s["location"] = unquote(row["location"])
    s["len"] = codes.parse_float(unquote(row["length_m"]))
    s["over"] = clearance_in(row["over_clearance"])
    # The under clearance could be measured above a road or a railroad. It
    # matters to trucks only if it is a road (H, for highway).
    if unquote(row["under_ref"]).upper() == "H":
        _add_under_clearance(s, row["under_clearance"])


def _add_road_underneath(s, row):
    """Record type 2 or A-Z: describes one road passing below."""
    _add_under_clearance(s, row["min_clearance"])
    ref = route_ref(row["route_prefix"], row["route_number"])
    if ref:
        s["under_refs"].append(ref)
    s.setdefault("features", unquote(row["features"]))


def _add_under_clearance(s, value):
    inches = clearance_in(value)
    if inches:
        s["under"].append(inches)


# ------------------------------------------------------------------ output

def compact(s):
    """Make the small record sent to the browser.

    As in build.compact, keys are short and empty values are left out. The
    keys are listed in docs/DEVELOPER_GUIDE.md.
    """
    rec = {"id": s["id"], "la": round(s["lat"], 6), "lo": round(s["lon"], 6)}
    if s["under"]:
        rec["u"] = min(s["under"])
    if s.get("over"):
        rec["o"] = s["over"]
    for key, field in (("c", "carried"), ("x", "features"), ("l", "location")):
        if s.get(field):
            rec[key] = s[field]
    if s["under_refs"]:
        rec["ur"] = sorted(set(s["under_refs"]))
    if s.get("len"):
        rec["m"] = round(s["len"], 1)
    return rec


def lowest_clearance(s):
    """The bridge's smallest clearance, over or under, in inches. None if unknown."""
    known = s["under"] + ([s["over"]] if s.get("over") else [])
    return min(known, default=None)


def build(nbi, out, max_ft=18, log=print):
    """Write every open structure lower than max_ft, and return meta.json's contents.

    The 18 ft default is taller than even most oversize loads that travel
    under a permit, so anything above it is no hazard.
    """
    structures = read_structures(nbi, log)
    tiles = defaultdict(list)
    index = []
    kept = 0
    for s in structures.values():
        if s.get("closed") or "lat" not in s:
            continue
        lowest = lowest_clearance(s)
        if lowest is None or lowest >= max_ft * 12:
            continue
        kept += 1
        rec = compact(s)
        tiles[tile_key(s["lat"], s["lon"])].append(rec)
        if lowest <= INDEX_MAX_IN:
            index.append(rec)

    meta = {
        "generated": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
        "source": os.path.basename(nbi),
        "sample": "SYNTHETIC" in os.path.basename(nbi).upper(),
        "tile_deg": TILE_DEG,
        "tiles": sorted(tiles),
        "structures_read": len(structures),
        "structures": kept,
        "indexed": len(index),
        "max_ft": max_ft,
    }

    folder = os.path.join(out, "structures")
    write_tiles(folder, tiles)
    write_json(os.path.join(folder, "index.json"), index)
    write_json(os.path.join(folder, "meta.json"), meta, readable=True)
    log(f"{kept} of {len(structures)} structures have a clearance under {max_ft} ft; "
        f"{len(index)} under 14 ft 6 in")
    return meta


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--nbi", required=True, help="NBI delimited file (comma-separated, one file)")
    p.add_argument("--out", default=os.path.join("..", "web", "public", "data"))
    p.add_argument("--max-ft", type=float, default=18)
    a = p.parse_args(argv)
    build(a.nbi, a.out, a.max_ft, lambda *parts: print(*parts, file=sys.stderr))


if __name__ == "__main__":
    main()
