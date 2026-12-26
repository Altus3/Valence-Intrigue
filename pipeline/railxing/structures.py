"""Low vertical clearances at bridges and overpasses, from the FHWA National
Bridge Inventory (NBI).

    python -m railxing.structures --nbi raw/nbi.txt --out ../web/public/data

Every NBI structure is one "route on" record (record type 1) plus one record
per route that passes underneath (type 2, or A-Z). For a truck the relevant
numbers are:

* under clearance: room for traffic passing beneath the structure. Item 54B
  when item 54A is H (highway beneath), and item 10 on the under-records.
* over clearance: room for traffic driving across it, such as through a
  truss or a covered bridge. Item 53 (99.99 = no restriction).

Only structures with some clearance below --max-ft (default 18 ft) are kept:
anything taller is not a hazard even for most permitted oversize loads.

Output under OUT/structures/:
    meta.json            counts, tile list
    index.json           structures under 14 ft 6 in, drawn at all zooms
    tiles/LAT_LON.json   every kept structure, in 1-degree tiles
"""

import argparse
import csv
import datetime as dt
import json
import os
import sys
from collections import defaultdict

from . import codes
from .build import TILE_DEG, tile_key, valid_coords
from .columns import Row, resolve
from .config import NBI_COLUMNS

M_TO_IN = 39.3701
UNLIMITED_M = 30          # 99.99 m and other filler values
INDEX_MAX_IN = 14 * 12 + 6


def unquote(v):
    v = (v or "").strip()
    if len(v) >= 2 and v[0] == v[-1] == "'":
        v = v[1:-1].strip()
    return v


def clearance_in(value):
    """NBI clearance (metres, XX.XX, or 4 digits with implied decimals) to
    inches. None when unlimited, zero or missing."""
    v = unquote(value)
    if not v:
        return None
    try:
        m = float(v) if "." in v else int(v) / 100
    except ValueError:
        return None
    if m <= 0 or m >= UNLIMITED_M:
        return None
    return round(m * M_TO_IN, 1)


def nbi_coord(value, is_lon):
    """Item 16 DDMMSSss / item 17 DDDMMSSss to decimal degrees. Also accepts
    plain decimal degrees."""
    v = unquote(value)
    if not v:
        return None
    if "." in v:
        try:
            d = abs(float(v))
        except ValueError:
            return None
        if d <= 180:
            return -d if is_lon else d
        v = v.split(".")[0]
    if not v.isdigit():
        return None
    v = v.zfill(9 if is_lon else 8)
    deg_len = 3 if is_lon else 2
    deg = int(v[:deg_len])
    mins = int(v[deg_len:deg_len + 2])
    secs = int(v[deg_len + 2:]) / 100
    if mins >= 60 or secs >= 60:
        return None
    d = deg + mins / 60 + secs / 3600
    return -d if is_lon else d


def route_ref(prefix, number):
    """Item 5B/5D to a short reference like 'I 35' or 'US 81'."""
    names = {"1": "I", "2": "US", "3": "SR", "4": "CR", "5": "CITY"}
    p = names.get(unquote(prefix), "")
    n = unquote(number).lstrip("0")
    if not n:
        return ""
    return f"{p} {n}".strip()


def open_nbi(path):
    """NBI delimited files quote text with single quotes; older ones use double."""
    f = open(path, newline="", encoding="utf-8-sig", errors="replace")
    first = f.readline()
    f.seek(0)
    quote = "'" if first.lstrip().startswith("'") or ",'" in first else '"'
    return f, csv.DictReader(f, quotechar=quote)


def read_structures(path, log=print):
    f, reader = open_nbi(path)
    header = [unquote(h) for h in (reader.fieldnames or [])]
    reader.fieldnames = header
    cols = resolve(header, NBI_COLUMNS)
    log("NBI columns", cols)
    for req in ("structure", "latitude", "longitude"):
        if not cols[req]:
            raise SystemExit(f"{path}: no {req} column found; see railxing.build --print-columns")
    by_id = defaultdict(lambda: {"under": [], "over": None, "under_refs": [], "len": None})
    with f:
        for raw in reader:
            r = Row(raw, cols)
            sid = unquote(r["structure"])
            if not sid:
                continue
            key = f"{unquote(r['state'])}-{sid}"
            s = by_id[key]
            s["id"] = key
            if unquote(r["status"]).upper() == "K":
                s["closed"] = True
            rt = unquote(r["record_type"]).upper() or "1"
            lat = nbi_coord(r["latitude"], False)
            lon = nbi_coord(r["longitude"], True)
            if "lat" not in s and lat is not None and lon is not None:
                coords = valid_coords(lat, lon)
                if coords:
                    s["lat"], s["lon"] = coords
            if rt == "1":
                s["carried"] = unquote(r["carried"])
                s["features"] = unquote(r["features"])
                s["location"] = unquote(r["location"])
                s["len"] = codes.parse_float(unquote(r["length_m"]))
                s["over"] = clearance_in(r["over_clearance"])
                if unquote(r["under_ref"]).upper() == "H":
                    u = clearance_in(r["under_clearance"])
                    if u:
                        s["under"].append(u)
                s["rail_under"] = unquote(r["under_ref"]).upper() == "R"
            else:
                u = clearance_in(r["min_clearance"])
                if u:
                    s["under"].append(u)
                ref = route_ref(r["route_prefix"], r["route_number"])
                if ref:
                    s["under_refs"].append(ref)
                s.setdefault("features", unquote(r["features"]))
    return by_id


def compact(s):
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


def build(nbi, out, max_ft=18, log=print):
    max_in = max_ft * 12
    structures = read_structures(nbi, log)
    tiles = defaultdict(list)
    index = []
    kept = 0
    for s in structures.values():
        if s.get("closed") or "lat" not in s:
            continue
        lows = [c for c in (s["under"] + ([s["over"]] if s.get("over") else [])) if c and c < max_in]
        if not lows:
            continue
        rec = compact(s)
        tiles[tile_key(s["lat"], s["lon"])].append(rec)
        if min(lows) <= INDEX_MAX_IN:
            index.append(rec)
        kept += 1
    base = os.path.join(out, "structures")
    os.makedirs(os.path.join(base, "tiles"), exist_ok=True)
    for key, recs in tiles.items():
        with open(os.path.join(base, "tiles", f"{key}.json"), "w") as fh:
            json.dump(recs, fh, separators=(",", ":"))
    with open(os.path.join(base, "index.json"), "w") as fh:
        json.dump(index, fh, separators=(",", ":"))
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
    with open(os.path.join(base, "meta.json"), "w") as fh:
        json.dump(meta, fh, indent=1)
    log(f"{kept} of {len(structures)} structures have a clearance under {max_ft} ft; "
        f"{len(index)} under 14 ft 6 in")
    return meta


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--nbi", required=True, help="NBI delimited file (comma-separated, one file)")
    p.add_argument("--out", default=os.path.join("..", "web", "public", "data"))
    p.add_argument("--max-ft", type=float, default=18)
    a = p.parse_args(argv)
    build(a.nbi, a.out, a.max_ft, lambda *x: print(*x, file=sys.stderr))


if __name__ == "__main__":
    main()
