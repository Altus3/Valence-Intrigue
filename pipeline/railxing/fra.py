"""Reads the two FRA files: the crossing inventory and the collision reports.

This is the boundary between messy government data and the rest of the
pipeline. Everything after this module works with clean Python values and
never looks at a raw CSV cell to make a decision.

Both files identify a crossing by its USDOT number (such as "123456A"), and
that shared id is how build.py joins collisions to crossings.
"""

import csv
import re
from collections import defaultdict

from . import codes
from .columns import Row, resolve
from .config import INCIDENT_COLUMNS, INVENTORY_COLUMNS
from .geo import valid_coords
from .scoring import IncidentSummary, add_incident

# Form 71 only asks about intersections within this distance, so a larger
# number must be a data entry mistake.
MAX_INTERSECTION_FT = 500


def open_csv(path):
    """Open a CSV and return (file, reader). The caller closes the file.

    "utf-8-sig" drops the invisible marker Excel puts at the start of a file,
    and errors="replace" means one bad character can't stop the whole build.
    """
    f = open(path, newline="", encoding="utf-8-sig", errors="replace")
    return f, csv.DictReader(f)


def norm_id(value):
    """Tidy a crossing number so "123-456a" and "123456A" are the same crossing."""
    return re.sub(r"[\s-]", "", (value or "").upper())


# ------------------------------------------------------- collision reports

def read_incidents(path, current_year, log):
    """Add up the collision history of every crossing.

    Returns (summaries, rows, columns), where summaries maps a crossing id to
    its IncidentSummary. We keep only running totals, not the reports, which
    is all that scoring needs.
    """
    f, reader = open_csv(path)
    with f:
        cols = resolve(reader.fieldnames or [], INCIDENT_COLUMNS)
        log("incident columns", cols)
        if not cols["crossing_id"]:
            raise SystemExit(f"{path}: no crossing id column found; see --print-columns")

        # defaultdict creates an empty summary the first time an id is seen.
        summaries = defaultdict(IncidentSummary)
        rows = 0
        for raw in reader:
            row = Row(raw, cols)
            crossing_id = norm_id(row["crossing_id"])
            if not crossing_id:
                continue
            rows += 1
            add_incident(
                summaries[crossing_id],
                year=codes.parse_year(row["year"], row["date"]),
                user=codes.highway_user(row["highway_user"]),
                position=codes.user_position(row["user_position"]),
                killed=codes.parse_int(row["killed"]) or 0,
                injured=codes.parse_int(row["injured"]) or 0,
                current_year=current_year,
            )
    return summaries, rows, cols


# ------------------------------------------------------ crossing inventory

def resolve_inventory_columns(path, reader, log):
    """Find the inventory's columns, stopping or warning if any are missing.

    Without an id or a location there is nothing to map, so those stop the
    build. The others only make the scores less informed, so they warn.
    """
    cols = resolve(reader.fieldnames or [], INVENTORY_COLUMNS)
    log("inventory columns", cols)
    for required in ("crossing_id", "latitude", "longitude"):
        if not cols[required]:
            raise SystemExit(f"{path}: no {required} column found; see --print-columns")

    missing = [k for k in ("hump", "low_clearance_sign", "position") if not cols[k]]
    if missing:
        log(f"WARNING: inventory has no column for {missing}; clearance scoring will be weaker")
    return cols


def inventory_record(row):
    """Turn one inventory row into a dict of facts, or None to skip it.

    We skip crossings that are closed, that aren't at grade (a bridge or
    underpass keeps road and rail apart), or that have no usable location.

    The returned dict is called `attrs` wherever it is used later. It holds
    only facts. Deciding how dangerous they are is scoring.py's job.
    """
    if not codes.is_at_grade(row["position"]):
        return None
    if codes.is_closed(row["closed"], row["reason"]):
        return None
    coords = valid_coords(codes.parse_float(row["latitude"]), codes.parse_float(row["longitude"]))
    if not coords:
        return None

    gates = codes.parse_count(row["gates"])
    _, warning_label, active = codes.warning_device(row["warning_device"], row["gates"])
    if active is None and _count_signal_hardware(row, gates):
        active = True

    return {
        # Where it is
        "lat": coords[0],
        "lon": coords[1],
        "public": codes.is_public(row["crossing_type"]),
        # Clues that a low trailer could hang up. parse_bool can say "unknown",
        # so "is True" makes sure only a definite yes counts as a hump.
        "hump": codes.parse_bool(row["hump"]) is True,
        "low_clearance_signs": codes.parse_count(row["low_clearance_sign_count"])
        or codes.parse_count(row["low_clearance_sign"]),
        "paved": codes.parse_bool(row["paved"]),
        "unconsolidated": codes.is_unconsolidated_surface(row["surface"]),
        # Shown to the driver, but not scored
        "warning": warning_label,
        "trains": _trains_per_day(row),
        "speed": codes.parse_int(row["max_speed"]),
        "tracks": _track_count(row),
        "aadt": codes.parse_int(row["aadt"]),
        "pct_trucks": codes.parse_int(row["pct_trucks"]),
        "angle": row["angle"].strip(),
        # Turning and stopping nearby
        "active": active,
        "gates": gates,
        "fra_ix_ft": _intersection_distance_ft(row),
        "nearby_signal": codes.parse_bool(row["intersection_signals"]) is True
        or codes.parse_bool(row["traffic_signals_control"]) is True,
        "preempted": codes.is_interconnected_for_signals(row["interconnection"], row["preemption"]),
        "pre_signals": codes.parse_bool(row["pre_signals"]) is True,
        "fra_storage_ft": codes.positive_float(row["storage_distance"]),
        # Filled in from OpenStreetMap by build.add_osm(), if we have it
        "osm_ix_m": None,
        "osm_turn_deg": None,
        "osm_storage_m": None,
        "osm_stop_kind": "",
    }


def _count_signal_hardware(row, gates):
    """How many gates, masts and overhead light structures stand at the crossing."""
    return (
        gates
        + codes.parse_count(row["mast_lights"])
        + codes.parse_count(row["cantilevers"])
        + codes.parse_count(row["cantilevers_off_lane"])
    )


def _trains_per_day(row):
    """Total daily trains, or day plus night trains if there is no total."""
    total = codes.parse_float(row["daily_trains"])
    if total is not None:
        return total
    return _sum_known(codes.parse_float(row["day_thru"]), codes.parse_float(row["night_thru"]))


def _track_count(row):
    """Main plus other tracks.

    The web app needs the full count because more tracks make a wider
    crossing, which takes a truck longer to clear.
    """
    return _sum_known(codes.parse_int(row["tracks"]), codes.parse_int(row["other_tracks"]))


def _sum_known(a, b):
    """Add two values that may be unknown. None only if both are."""
    if a is None and b is None:
        return None
    return (a or 0) + (b or 0)


def _intersection_distance_ft(row):
    """Feet to the nearest intersecting road, or None if none is recorded nearby.

    The form asks "is there one within 500 ft?" and then "how far?". We use
    the distance unless the first answer is no. A blank answer counts as no,
    so this also returns None when the file has no such column.
    """
    if codes.parse_bool(row["intersection_near"]) is False:
        return None
    feet = codes.positive_float(row["intersection_distance"])
    if feet is None or feet > MAX_INTERSECTION_FT:
        return None
    return feet
