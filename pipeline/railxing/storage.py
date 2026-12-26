"""Clear storage distance (CSD) and queue clearance time at a crossing.

Definitions (MUTCD Part 8; TTI report 1439-9):

* Clear storage distance: from 6 ft past the rail nearest the intersection
  to the intersection's stop line. If it is shorter than the vehicle, a
  truck stopped at the intersection hangs back over the tracks.
* Minimum track clearance distance (MTCD): from 12 ft before the near
  track's centerline (or the stop line) to 6 ft past the far rail.
* Queue clearance time: time for a vehicle stopped just inside the MTCD to
  start moving and clear the tracks.

The FRA inventory gives the distance to the nearest intersecting roadway,
measured from the crossing (its centre, in practice), not from the far rail
to a stop line. So the CSD here is an estimate:

    CSD ~= distance - (half the track spread + 6 ft) - stop line setback

The same formulas are mirrored in web/src/storage.js, which re-runs them with
the driver's own vehicle length. Keep the two in step (tests cover both).
"""

import math

DEFAULT_VEHICLE_FT = 75        # tractor + 53 ft trailer (AASHTO WB-67 is 73.5 ft)
TRACK_SPACING_FT = 15          # centre to centre, typical main line spacing
GAUGE_FT = 4.71                # standard gauge, rail to rail
STOP_SETBACK_FT = 20           # intersection centre / edge of crossroad to stop line
MARGIN_FT = 25                 # within this much over the vehicle length: "tight"
TRUCK_ACCEL_FTPS2 = 1.6        # loaded tractor-trailer starting from a stop
START_UP_S = 4                 # perception and start-up after traffic ahead moves
MIN_WARNING_S = 20             # MUTCD minimum warning time for active devices

LEVEL_POINTS = {"high": 60, "medium": 35, "low": 10, "none": 0}
_DOWNGRADE = {"high": "medium", "medium": "low", "low": "low", "none": "none"}


def track_spread_ft(tracks):
    """Near rail to far rail across all tracks."""
    n = max(1, tracks or 1)
    return (n - 1) * TRACK_SPACING_FT + GAUGE_FT


def far_side_offset_ft(tracks):
    """Crossing centre to 6 ft past the far rail."""
    return track_spread_ft(tracks) / 2 + 6


def mtcd_ft(tracks):
    """12 ft before the near track centreline to 6 ft past the far rail."""
    n = max(1, tracks or 1)
    return 12 + (n - 1) * TRACK_SPACING_FT + GAUGE_FT / 2 + 6


def csd_from_distance(distance_ft, tracks):
    return distance_ft - far_side_offset_ft(tracks) - STOP_SETBACK_FT


def queue_clearance_s(vehicle_ft, tracks):
    """Seconds for a stopped rig just inside the MTCD to clear the tracks."""
    d = vehicle_ft + mtcd_ft(tracks)
    return START_UP_S + math.sqrt(2 * d / TRUCK_ACCEL_FTPS2)


def level_for_csd(csd_ft, vehicle_ft):
    if csd_ft < vehicle_ft:
        return "high"
    if csd_ft < vehicle_ft + MARGIN_FT:
        return "medium"
    return "none"


def assess(attrs, vehicle_ft=DEFAULT_VEHICLE_FT):
    """Storage assessment from inventory attributes (direction unknown).

    attrs keys: tracks, near_ft (distance to intersecting roadway),
    near_band (min_ft, max_ft) when only a range is recorded, near (bool),
    storage_ft (pre-signal storage distance), interconnected, preempted.

    Returns {level, csd_ft, reasons}.
    """
    tracks = attrs.get("tracks")
    reasons = []
    csd = None
    level = "none"

    if attrs.get("storage_ft"):
        csd = attrs["storage_ft"]
        level = level_for_csd(csd, vehicle_ft)
        if level != "none":
            reasons.append(f"Pre-signal storage distance {csd:.0f} ft, less room than a {vehicle_ft:.0f} ft rig needs"
                           if level == "high" else
                           f"Pre-signal storage distance {csd:.0f} ft, tight for a {vehicle_ft:.0f} ft rig")
    elif attrs.get("near_ft") is not None:
        d = attrs["near_ft"]
        csd = csd_from_distance(d, tracks)
        level = level_for_csd(csd, vehicle_ft)
        if level != "none":
            reasons.append(
                f"Intersecting road {d:.0f} ft from the crossing: about {max(0, csd):.0f} ft of "
                f"clear storage for a {vehicle_ft:.0f} ft rig"
            )
    elif attrs.get("near_band"):
        lo, hi = attrs["near_band"]
        csd_hi = csd_from_distance(hi, tracks)
        csd_lo = csd_from_distance(lo, tracks)
        if csd_hi < vehicle_ft:
            level = "high"
        elif csd_lo < vehicle_ft + MARGIN_FT:
            level = "medium"
        if level != "none":
            csd = max(0, csd_lo)
            reasons.append(f"Intersecting road {lo:.0f}-{hi:.0f} ft from the crossing: storage may be "
                           f"shorter than a {vehicle_ft:.0f} ft rig")
    elif attrs.get("near"):
        level = "low"
        reasons.append("Intersecting road within 500 ft of the crossing (distance not recorded)")

    if level in ("high", "medium") and attrs.get("interconnected") and attrs.get("preempted"):
        level = _DOWNGRADE[level]
        reasons.append("Nearby traffic signal is interconnected and preempted for trains")

    return {"level": level, "csd_ft": csd, "reasons": reasons}
