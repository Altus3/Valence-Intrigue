"""Join the FRA crossing inventory with incident history, score every
crossing, and write the static data files the web app reads.

    python -m railxing.build --inventory raw/inventory.csv \
        --incidents raw/incidents.csv --out ../web/public/data

Output:
    meta.json        counts, source files, tile list, column mapping used
    hazards.json     every crossing rated medium or high (shown at all zooms)
    tiles/LAT_LON.json  every open at-grade crossing, in 1-degree tiles
"""

import argparse
import csv
import datetime as dt
import json
import math
import os
import re
import sys
from collections import Counter, defaultdict

from . import codes
from .columns import Row, resolve
from .config import INCIDENT_COLUMNS, INVENTORY_COLUMNS
from . import storage
from .scoring import IncidentSummary, add_incident, score_crossing

csv.field_size_limit(min(sys.maxsize, 2**31 - 1))

TILE_DEG = 1


def norm_id(value):
    return re.sub(r"[\s-]", "", (value or "").upper())


def tile_key(lat, lon):
    return f"{math.floor(lat / TILE_DEG) * TILE_DEG}_{math.floor(lon / TILE_DEG) * TILE_DEG}"


def parse_year(year_value, date_value):
    y = codes.parse_int(year_value)
    if y is not None:
        if y < 100:
            y += 1900 if y > 50 else 2000
        return y
    m = re.search(r"(19|20)\d\d", date_value or "")
    return int(m.group(0)) if m else None


def valid_coords(lat, lon):
    if lat is None or lon is None:
        return None
    if lon > 0 and 60 <= lon <= 180:
        lon = -lon  # sign dropped in some records
    if not (13 <= lat <= 72 and -180 <= lon <= -60):
        return None
    return lat, lon


def open_csv(path):
    f = open(path, newline="", encoding="utf-8-sig", errors="replace")
    return f, csv.DictReader(f)


def read_incidents(path, current_year, log):
    f, reader = open_csv(path)
    cols = resolve(reader.fieldnames or [], INCIDENT_COLUMNS)
    log("incident columns", cols)
    if not cols["crossing_id"]:
        raise SystemExit(f"{path}: no crossing id column found; see --print-columns")
    summaries = defaultdict(IncidentSummary)
    rows = 0
    with f:
        for raw in reader:
            r = Row(raw, cols)
            cid = norm_id(r["crossing_id"])
            if not cid:
                continue
            rows += 1
            add_incident(
                summaries[cid],
                year=parse_year(r["year"], r["date"]),
                user=codes.highway_user(r["highway_user"]),
                position=codes.user_position(r["user_position"]),
                killed=codes.parse_int(r["killed"]) or 0,
                injured=codes.parse_int(r["injured"]) or 0,
                current_year=current_year,
            )
    return summaries, rows, cols


def inventory_record(r):
    """Attributes from one inventory row, or None if it should be skipped."""
    if not codes.is_at_grade(r["position"]):
        return None
    if codes.is_closed(r["closed"], r["reason"]):
        return None
    coords = valid_coords(codes.parse_float(r["latitude"]), codes.parse_float(r["longitude"]))
    if not coords:
        return None
    wd_code, wd_label, active = codes.warning_device(r["warning_device"], r["gates"])
    trains = codes.parse_float(r["daily_trains"])
    if trains is None:
        day, night = codes.parse_float(r["day_thru"]), codes.parse_float(r["night_thru"])
        if day is not None or night is not None:
            trains = (day or 0) + (night or 0)
    sign_count = codes.parse_count(r["low_clearance_sign_count"]) or codes.parse_count(
        r["low_clearance_sign"]
    )
    main = codes.parse_int(r["tracks"])
    other = codes.parse_int(r["other_tracks"])
    tracks = None if main is None and other is None else (main or 0) + (other or 0)
    near_text = r["near_intersection"]
    near_band = codes.parse_distance_band(near_text) or codes.parse_distance_band(r["near_intersection_ft"])
    near_ft = codes.parse_float(r["near_intersection_ft"])
    if near_ft is not None and near_ft <= 0:
        near_ft = None
    if near_ft is not None and near_band:
        near_band = None  # the field held a range, not a measured distance
    storage_ft = codes.parse_float(r["pre_signal_storage_ft"])
    return {
        "near": codes.parse_bool(near_text) is True or bool(near_band) or near_ft is not None,
        "near_ft": near_ft if near_ft is not None and near_ft <= 500 else None,
        "near_band": near_band,
        "storage_ft": storage_ft if storage_ft and storage_ft > 0 else None,
        "pre_signal": codes.parse_bool(r["pre_signal"]) is True,
        "interconnected": codes.is_affirmative_device(r["signal_interconnect"]),
        "preempted": codes.is_affirmative_device(r["signal_preemption"]),
        "lat": coords[0],
        "lon": coords[1],
        "public": codes.is_public(r["crossing_type"]),
        "hump": codes.parse_bool(r["hump"]) is True,
        "low_clearance_signs": sign_count,
        "paved": codes.parse_bool(r["paved"]),
        "unconsolidated": codes.is_unconsolidated_surface(r["surface"]),
        "warning": wd_label,
        "active": active,
        "trains": trains,
        "speed": codes.parse_int(r["max_speed"]),
        "tracks": tracks,
        "aadt": codes.parse_int(r["aadt"]),
        "pct_trucks": codes.parse_int(r["pct_trucks"]),
        "angle": r["angle"].strip(),
    }


def compact(cid, r, attrs, result, inc, store):
    """The record shipped to the browser. Short keys keep tiles small."""
    rec = {
        "id": cid,
        "la": round(attrs["lat"], 6),
        "lo": round(attrs["lon"], 6),
        "lv": result["level"],
        "sc": result["score"],
        "cl": result["clearance"],
        "sk": result["strike"],
    }
    optional = {
        "st": r["street"].strip(),
        "hw": r["highway"].strip(),
        "ci": r["city"].strip(),
        "co": r["county"].strip(),
        "s": r["state"].strip(),
        "rr": r["railroad"].strip(),
        "wd": attrs["warning"] if attrs["warning"] != "Unknown" else "",
        "tr": attrs["trains"],
        "sp": attrs["speed"],
        "tk": attrs["tracks"],
        "pt": attrs["pct_trucks"],
    }
    for k, v in optional.items():
        if v not in (None, ""):
            rec[k] = v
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
    # Raw storage inputs: the browser re-assesses them with the driver's rig length.
    if attrs["near"]:
        rec["nr"] = 1
    if attrs["near_ft"] is not None:
        rec["nd"] = round(attrs["near_ft"])
    if attrs["near_band"]:
        rec["nb"] = [round(x) for x in attrs["near_band"]]
    if attrs["storage_ft"]:
        rec["ps"] = round(attrs["storage_ft"])
    if attrs["interconnected"]:
        rec["ic"] = 1
    if attrs["preempted"]:
        rec["pe"] = 1
    if store["level"] != "none":
        rec["sg"] = storage.LEVEL_POINTS[store["level"]]
    if inc and inc.total:
        rec["in"] = {
            "n": inc.total,
            "r": inc.recent,
            "k": inc.killed,
            "i": inc.injured,
            "tt": inc.truck_trailer,
            "ts": inc.truck_trailer_stuck,
            "y": inc.last_year,
        }
    return rec


def build(inventory, incidents, out, current_year=None, log=print):
    current_year = current_year or dt.date.today().year
    summaries, incident_rows, incident_cols = read_incidents(incidents, current_year, log)
    log(f"{incident_rows} incidents at {len(summaries)} crossings")

    f, reader = open_csv(inventory)
    cols = resolve(reader.fieldnames or [], INVENTORY_COLUMNS)
    log("inventory columns", cols)
    for required in ("crossing_id", "latitude", "longitude"):
        if not cols[required]:
            raise SystemExit(f"{inventory}: no {required} column found; see --print-columns")
    missing = [k for k in ("hump", "low_clearance_sign", "position", "near_intersection") if not cols[k]]
    if missing:
        log(f"WARNING: inventory has no column for {missing}; scoring will be weaker")

    tiles = defaultdict(list)
    hazards = []
    levels = Counter()
    storage_levels = Counter()
    skipped = Counter()
    seen = set()
    matched_incidents = 0
    with f:
        for raw in reader:
            r = Row(raw, cols)
            cid = norm_id(r["crossing_id"])
            if not cid or cid in seen:
                skipped["duplicate or missing id"] += 1
                continue
            attrs = inventory_record(r)
            if attrs is None:
                skipped["closed, grade-separated or no location"] += 1
                continue
            seen.add(cid)
            inc = summaries.get(cid)
            if inc:
                matched_incidents += inc.total
            result = score_crossing(attrs, inc)
            store = storage.assess(attrs)
            if store["level"] != "none":
                storage_levels[store["level"]] += 1
                points = storage.LEVEL_POINTS[store["level"]]
                if points > result["score"]:
                    result["score"] = points
                    result["level"] = store["level"]
            rec = compact(cid, r, attrs, result, inc, store)
            levels[result["level"]] += 1
            tiles[tile_key(attrs["lat"], attrs["lon"])].append(rec)
            if result["level"] in ("high", "medium"):
                hazards.append(rec)

    os.makedirs(os.path.join(out, "tiles"), exist_ok=True)
    for key, recs in tiles.items():
        with open(os.path.join(out, "tiles", f"{key}.json"), "w") as fh:
            json.dump(recs, fh, separators=(",", ":"))
    hazards.sort(key=lambda x: -x["sc"])
    with open(os.path.join(out, "hazards.json"), "w") as fh:
        json.dump(hazards, fh, separators=(",", ":"))

    meta = {
        "generated": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
        "current_year": current_year,
        "sources": {
            "inventory": os.path.basename(inventory),
            "incidents": os.path.basename(incidents),
        },
        "sample": "SYNTHETIC" in os.path.basename(inventory).upper(),
        "tile_deg": TILE_DEG,
        "tiles": sorted(tiles),
        "crossings": len(seen),
        "levels": dict(levels),
        "storage_levels": dict(storage_levels),
        "storage_vehicle_ft": storage.DEFAULT_VEHICLE_FT,
        "incidents": incident_rows,
        "incidents_matched": matched_incidents,
        "skipped": dict(skipped),
        "columns": {"inventory": cols, "incidents": incident_cols},
    }
    with open(os.path.join(out, "meta.json"), "w") as fh:
        json.dump(meta, fh, indent=1)
    log(
        f"{len(seen)} crossings in {len(tiles)} tiles; levels {dict(levels)}; "
        f"{matched_incidents}/{incident_rows} incidents matched to an open crossing"
    )
    return meta


def print_columns(path):
    f, reader = open_csv(path)
    with f:
        header = reader.fieldnames or []
        first = next(reader, {})
    for h in header:
        print(f"{h!r:45} e.g. {first.get(h, '')!r}")
    for name, mapping in (("inventory", INVENTORY_COLUMNS), ("incidents", INCIDENT_COLUMNS)):
        cols = resolve(header, mapping)
        found = {k: v for k, v in cols.items() if v}
        print(f"\nAs {name} file: matched {len(found)}/{len(cols)} fields")
        print("  missing:", ", ".join(k for k, v in cols.items() if not v) or "none")


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--inventory", help="Crossing inventory CSV")
    p.add_argument("--incidents", help="Form 57 incident CSV")
    p.add_argument("--out", default=os.path.join("..", "web", "public", "data"))
    p.add_argument("--year", type=int, help="Treat this as the current year (for recency)")
    p.add_argument("--print-columns", metavar="CSV", help="Show a file's columns and how they map")
    a = p.parse_args(argv)
    if a.print_columns:
        print_columns(a.print_columns)
        return
    if not a.inventory or not a.incidents:
        p.error("--inventory and --incidents are required")

    def log(*parts):
        print(*parts, file=sys.stderr)

    build(a.inventory, a.incidents, a.out, a.year, log)


if __name__ == "__main__":
    main()
