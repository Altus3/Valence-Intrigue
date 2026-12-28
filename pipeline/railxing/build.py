"""Step 2 of the pipeline: build the crossing data that the web app reads.

    python -m railxing.build --inventory raw/inventory.csv \
        --incidents raw/incidents.csv --out ../web/public/data

Add --osm raw/osm_geometry.csv (made by `python -m railxing.osm`) to include
road measurements from OpenStreetMap.

For each crossing in the inventory we:

    1. read its facts                          fra.inventory_record
    2. look up its collision history           fra.read_incidents
    3. add OpenStreetMap measurements, if any  add_osm
    4. score it                                scoring.score_crossing
    5. shrink it to a small record             compact

and then write:

    meta.json           counts, build date, and which columns were used
    hazards.json        every high and medium crossing in the country
    tiles/LAT_LON.json  every open crossing, split into 1-degree squares

The web app loads hazards.json once so the serious crossings show at any zoom,
and loads tiles only for the area being viewed or driven through.
"""

import argparse
import datetime as dt
import json
import os
import sys
from collections import Counter, defaultdict

from .columns import Row, resolve
from .config import INCIDENT_COLUMNS, INVENTORY_COLUMNS, OSM_MATCH_M
from .fra import inventory_record, norm_id, open_csv, read_incidents, resolve_inventory_columns
from .geo import FT_PER_M, TILE_DEG, tile_key
from .osm import Index, read_rows
from .scoring import MEDIUM_SCORE, score_crossing


# ---------------------------------------------------- one crossing's record

def add_osm(attrs, crossing_id, index, radius_m):
    """Copy the matching OSM measurements into attrs. True if there was a match."""
    match = index.match(crossing_id, attrs["lat"], attrs["lon"], radius_m)
    if not match:
        return False
    attrs["osm_ix_m"] = match["ix_m"]
    attrs["osm_turn_deg"] = match["angle"]
    attrs["osm_storage_m"] = match["storage_m"]
    attrs["osm_stop_kind"] = match["stop_kind"]
    return True


def compact(crossing_id, row, attrs, result, incidents):
    """Make the small record that is sent to the browser.

    There are a great many of these and drivers may be on a phone connection,
    so keys are one or two letters, and anything empty, zero or unknown is
    left out. The web app treats a missing key as "none" or "unknown".

    If you add or change a key, update the table in docs/DEVELOPER_GUIDE.md
    and wherever web/src/ reads it.
    """
    rec = {
        "id": crossing_id,
        "la": round(attrs["lat"], 6),  # 6 decimals is about 10 cm
        "lo": round(attrs["lon"], 6),
        "lv": result["level"],
        "sc": result["score"],
        "cl": result["clearance"],
        "sk": result["strike"],
    }
    if result["turn"]:
        rec["tu"] = result["turn"]
    if result["storage"]:
        rec["sg"] = result["storage"]

    # Distances in feet, taking the shorter one when both sources have it.
    intersection = _shortest_ft(attrs["fra_ix_ft"], attrs["osm_ix_m"])
    if intersection is not None:
        rec["ix"] = intersection                  # to the nearest intersection
    if attrs["osm_turn_deg"] is not None:
        rec["ia"] = round(attrs["osm_turn_deg"])  # sharpest turn there, degrees
    storage = _shortest_ft(attrs["fra_storage_ft"], attrs["osm_storage_m"])
    if storage is not None:
        rec["sd"] = storage                       # room past the tracks

    descriptive = {
        "st": row["street"].strip(),
        "hw": row["highway"].strip(),
        "ci": row["city"].strip(),
        "co": row["county"].strip(),
        "s": row["state"].strip(),
        "rr": row["railroad"].strip(),
        "wd": attrs["warning"] if attrs["warning"] != "Unknown" else "",
        "tr": attrs["trains"],
        "sp": attrs["speed"],
        "tk": attrs["tracks"],
        "pt": attrs["pct_trucks"],
    }
    rec.update({k: v for k, v in descriptive.items() if v not in (None, "")})

    if attrs["active"] is not None:
        rec["ac"] = 1 if attrs["active"] else 0
    if not attrs["public"]:
        rec["pv"] = 1
    if attrs["hump"]:
        rec["hu"] = 1
    if attrs["low_clearance_signs"]:
        rec["lg"] = attrs["low_clearance_signs"]
    if result["reasons"]:
        rec["r"] = result["reasons"]
    if incidents and incidents.total:
        rec["in"] = {
            "n": incidents.total,
            "r": incidents.recent,
            "k": incidents.killed,
            "i": incidents.injured,
            "tt": incidents.truck_trailer,
            "ts": incidents.truck_trailer_stuck,
            "y": incidents.last_year,
        }
    return rec


def _shortest_ft(feet, meters):
    """The shorter of two optional distances, in whole feet. None if neither is known."""
    known = []
    if feet is not None:
        known.append(feet)
    if meters is not None:
        known.append(meters * FT_PER_M)
    return round(min(known)) if known else None


# --------------------------------------------------------- the whole build

def build(inventory, incidents, out, current_year=None, log=print, osm=None):
    """Run the whole build and return the contents of meta.json.

    inventory, incidents and osm are file paths, and out is a folder. Setting
    current_year makes the result repeatable, which the tests rely on: how
    old a collision is affects the score.
    """
    current_year = current_year or dt.date.today().year

    osm_index = None
    if osm:
        osm_rows = read_rows(osm)
        osm_index = Index(osm_rows)
        log(f"{len(osm_rows)} OSM crossings with road geometry from {osm}")

    # The collision history is loaded first, so that the much larger inventory
    # can then be read one row at a time.
    history, incident_rows, incident_cols = read_incidents(incidents, current_year, log)
    log(f"{incident_rows} incidents at {len(history)} crossings")

    tiles = defaultdict(list)   # tile key -> records
    hazards = []                # high and medium records
    levels = Counter()          # how many crossings are at each level
    alerts = Counter()          # how many have a serious turn or storage score
    skipped = Counter()         # how many rows we left out, and why
    seen = set()
    incidents_matched = 0
    osm_matched = 0

    f, reader = open_csv(inventory)
    with f:
        cols = resolve_inventory_columns(inventory, reader, log)
        _warn_if_turns_need_osm(cols, osm, log)

        for raw in reader:
            row = Row(raw, cols)
            crossing_id = norm_id(row["crossing_id"])
            if not crossing_id or crossing_id in seen:
                skipped["duplicate or missing id"] += 1
                continue
            attrs = inventory_record(row)
            if attrs is None:
                skipped["closed, grade-separated or no location"] += 1
                continue
            seen.add(crossing_id)

            # .get(), because history[...] would create an empty entry.
            past = history.get(crossing_id)
            if past:
                incidents_matched += past.total
            if osm_index and add_osm(attrs, crossing_id, osm_index, OSM_MATCH_M):
                osm_matched += 1

            result = score_crossing(attrs, past)
            rec = compact(crossing_id, row, attrs, result, past)

            tiles[tile_key(attrs["lat"], attrs["lon"])].append(rec)
            levels[result["level"]] += 1
            if result["level"] in ("high", "medium"):
                hazards.append(rec)
            for name in ("turn", "storage"):
                if result[name] >= MEDIUM_SCORE:
                    alerts[name] += 1

    hazards.sort(key=lambda rec: -rec["sc"])  # worst first
    meta = {
        "generated": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
        "current_year": current_year,
        "sources": {
            "inventory": os.path.basename(inventory),
            "incidents": os.path.basename(incidents),
            "osm": os.path.basename(osm) if osm else None,
        },
        # Makes the app show a banner, so invented data can't pass for real.
        "sample": "SYNTHETIC" in os.path.basename(inventory).upper(),
        "tile_deg": TILE_DEG,
        "tiles": sorted(tiles),
        "crossings": len(seen),
        "levels": dict(levels),
        "incidents": incident_rows,
        "incidents_matched": incidents_matched,
        "osm_matched": osm_matched,
        "alerts": {"turn": alerts["turn"], "storage": alerts["storage"]},
        "skipped": dict(skipped),
        "columns": {"inventory": cols, "incidents": incident_cols},
    }

    write_tiles(out, tiles)
    write_json(os.path.join(out, "hazards.json"), hazards)
    write_json(os.path.join(out, "meta.json"), meta, readable=True)

    log(
        f"{len(seen)} crossings in {len(tiles)} tiles; levels {dict(levels)}; "
        f"{incidents_matched}/{incident_rows} incidents matched to an open crossing; "
        f"{alerts['turn']} tight-turn and {alerts['storage']} stop-after-tracks alerts"
        + (f"; {osm_matched} crossings matched to OSM geometry" if osm else "")
    )
    return meta


def _warn_if_turns_need_osm(cols, osm, log):
    """Warn when the inventory can't support the turn and storage scores itself."""
    missing = [
        k for k in ("intersection_distance", "intersection_signals", "storage_distance") if not cols[k]
    ]
    if missing:
        log(f"WARNING: inventory has no column for {missing}; tight-turn and stop-after-tracks "
            "alerts will rely on OpenStreetMap only" + ("" if osm else " (and --osm was not given)"))


# ---------------------------------------- output (also used by structures.py)

def write_json(path, data, readable=False):
    """Save JSON, without any spaces unless a person is meant to read it."""
    with open(path, "w") as f:
        if readable:
            json.dump(data, f, indent=1)
        else:
            json.dump(data, f, separators=(",", ":"))


def write_tiles(out, tiles):
    """Write each tile's records to out/tiles/LAT_LON.json."""
    folder = os.path.join(out, "tiles")
    os.makedirs(folder, exist_ok=True)
    for key, records in tiles.items():
        write_json(os.path.join(folder, f"{key}.json"), records)


# ------------------------------------------------------------ command line

def print_columns(path):
    """Show a file's columns and which of our fields each one matched.

    Run this on every new download. It is how you find out that a government
    file has renamed something (see config.py).
    """
    f, reader = open_csv(path)
    with f:
        header = reader.fieldnames or []
        first = next(reader, {})
    for name in header:
        print(f"{name!r:45} e.g. {first.get(name, '')!r}")
    for kind, mapping in (("inventory", INVENTORY_COLUMNS), ("incidents", INCIDENT_COLUMNS)):
        cols = resolve(header, mapping)
        missing = [k for k, v in cols.items() if not v]
        print(f"\nAs {kind} file: matched {len(cols) - len(missing)}/{len(cols)} fields")
        print("  missing:", ", ".join(missing) or "none")


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--inventory", help="Crossing inventory CSV")
    p.add_argument("--incidents", help="Form 57 incident CSV")
    p.add_argument("--out", default=os.path.join("..", "web", "public", "data"))
    p.add_argument("--osm", help="Road geometry CSV from `python -m railxing.osm analyze` (optional)")
    p.add_argument("--year", type=int, help="Treat this as the current year (for recency)")
    p.add_argument("--print-columns", metavar="CSV", help="Show a file's columns and how they map")
    a = p.parse_args(argv)

    if a.print_columns:
        print_columns(a.print_columns)
        return
    if not a.inventory or not a.incidents:
        p.error("--inventory and --incidents are required")

    # Progress goes to stderr, leaving stdout free for piping.
    def log(*parts):
        print(*parts, file=sys.stderr)

    build(a.inventory, a.incidents, a.out, a.year, log, osm=a.osm)


if __name__ == "__main__":
    main()
