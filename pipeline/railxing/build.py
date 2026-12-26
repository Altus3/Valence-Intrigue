"""Join the FRA crossing inventory with incident history, score every
crossing, and write the static data files the web app reads.

    python -m railxing.build --inventory raw/inventory.csv \
        --incidents raw/incidents.csv --out ../web/public/data

With --osm raw/osm_geometry.csv (from `python -m railxing.osm`), OpenStreetMap
road geometry adds the tight-turn and stop-after-tracks measurements.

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
from .config import OSM_MATCH_M
from .osm import Index, read_rows
from .scoring import FT_PER_M, IncidentSummary, add_incident, score_crossing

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
    gates = codes.parse_count(r["gates"])
    hardware = gates + codes.parse_count(r["mast_lights"]) + codes.parse_count(r["cantilevers"]) + \
        codes.parse_count(r["cantilevers_off_lane"])
    if active is None and hardware:
        active = True
    # Main plus other tracks: the clear storage and track clearance distances
    # in the web app depend on how wide the whole crossing is.
    main = codes.parse_int(r["tracks"])
    other = codes.parse_int(r["other_tracks"])
    tracks = None if main is None and other is None else (main or 0) + (other or 0)
    # Form 71 IV.6: intersecting roadway within 500 ft, approximate distance.
    near = codes.parse_bool(r["intersection_near"])
    fra_ix_ft = codes.positive_float(r["intersection_distance"]) if near is not False else None
    if fra_ix_ft is not None and fra_ix_ft > 500:
        fra_ix_ft = None
    return {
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
        "gates": gates,
        "fra_ix_ft": fra_ix_ft,
        "nearby_signal": codes.parse_bool(r["intersection_signals"]) is True
        or codes.parse_bool(r["traffic_signals_control"]) is True,
        "preempted": codes.is_interconnected_for_signals(r["interconnection"], r["preemption"]),
        "pre_signals": codes.parse_bool(r["pre_signals"]) is True,
        "fra_storage_ft": codes.positive_float(r["storage_distance"]),
        # Filled in from OpenStreetMap by add_osm() when --osm is given.
        "osm_ix_m": None,
        "osm_turn_deg": None,
        "osm_storage_m": None,
        "osm_stop_kind": "",
    }


def add_osm(attrs, cid, index, radius_m):
    """Copy OSM geometry for the matching crossing into attrs. True if matched."""
    m = index.match(cid, attrs["lat"], attrs["lon"], radius_m)
    if not m:
        return False
    attrs["osm_ix_m"] = m["ix_m"]
    attrs["osm_turn_deg"] = m["angle"]
    attrs["osm_storage_m"] = m["storage_m"]
    attrs["osm_stop_kind"] = m["stop_kind"]
    return True


def compact(cid, r, attrs, result, inc):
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
    if result["turn"]:
        rec["tu"] = result["turn"]
    if result["storage"]:
        rec["sg"] = result["storage"]
    ix = [d for d in (attrs["fra_ix_ft"],
                      None if attrs["osm_ix_m"] is None else attrs["osm_ix_m"] * FT_PER_M)
          if d is not None]
    if ix:
        rec["ix"] = round(min(ix))           # nearest intersection, ft
    if attrs["osm_turn_deg"] is not None:
        rec["ia"] = round(attrs["osm_turn_deg"])  # sharpest turn there, degrees
    storage = [d for d in (attrs["fra_storage_ft"],
                           None if attrs["osm_storage_m"] is None else attrs["osm_storage_m"] * FT_PER_M)
               if d is not None]
    if storage:
        rec["sd"] = round(min(storage))      # clear storage past the tracks, ft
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


def build(inventory, incidents, out, current_year=None, log=print, osm=None):
    current_year = current_year or dt.date.today().year
    osm_index = None
    if osm:
        osm_rows = read_rows(osm)
        osm_index = Index(osm_rows)
        log(f"{len(osm_rows)} OSM crossings with road geometry from {osm}")
    summaries, incident_rows, incident_cols = read_incidents(incidents, current_year, log)
    log(f"{incident_rows} incidents at {len(summaries)} crossings")

    f, reader = open_csv(inventory)
    cols = resolve(reader.fieldnames or [], INVENTORY_COLUMNS)
    log("inventory columns", cols)
    for required in ("crossing_id", "latitude", "longitude"):
        if not cols[required]:
            raise SystemExit(f"{inventory}: no {required} column found; see --print-columns")
    missing = [k for k in ("hump", "low_clearance_sign", "position") if not cols[k]]
    if missing:
        log(f"WARNING: inventory has no column for {missing}; clearance scoring will be weaker")
    missing = [k for k in ("intersection_distance", "intersection_signals", "storage_distance") if not cols[k]]
    if missing:
        log(f"WARNING: inventory has no column for {missing}; tight-turn and stop-after-tracks "
            "alerts will rely on OpenStreetMap only" + ("" if osm else " (and --osm was not given)"))

    tiles = defaultdict(list)
    hazards = []
    levels = Counter()
    skipped = Counter()
    seen = set()
    matched_incidents = 0
    alerts = Counter()
    osm_matched = 0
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
            if osm_index and add_osm(attrs, cid, osm_index, OSM_MATCH_M):
                osm_matched += 1
            result = score_crossing(attrs, inc)
            for name in ("turn", "storage"):
                if result[name] >= 25:
                    alerts[name] += 1
            rec = compact(cid, r, attrs, result, inc)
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
            "osm": os.path.basename(osm) if osm else None,
        },
        "sample": "SYNTHETIC" in os.path.basename(inventory).upper(),
        "tile_deg": TILE_DEG,
        "tiles": sorted(tiles),
        "crossings": len(seen),
        "levels": dict(levels),
        "incidents": incident_rows,
        "incidents_matched": matched_incidents,
        "osm_matched": osm_matched,
        # crossings whose tight-turn / stop-after-tracks score is medium or worse
        "alerts": {"turn": alerts["turn"], "storage": alerts["storage"]},
        "skipped": dict(skipped),
        "columns": {"inventory": cols, "incidents": incident_cols},
    }
    with open(os.path.join(out, "meta.json"), "w") as fh:
        json.dump(meta, fh, indent=1)
    log(
        f"{len(seen)} crossings in {len(tiles)} tiles; levels {dict(levels)}; "
        f"{matched_incidents}/{incident_rows} incidents matched to an open crossing; "
        f"{alerts['turn']} tight-turn and {alerts['storage']} stop-after-tracks alerts"
        + (f"; {osm_matched} crossings matched to OSM geometry" if osm else "")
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
    p.add_argument("--osm", help="Road geometry CSV from `python -m railxing.osm analyze` (optional)")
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

    build(a.inventory, a.incidents, a.out, a.year, log, osm=a.osm)


if __name__ == "__main__":
    main()
