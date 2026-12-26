"""Risk scoring for semi trucks at highway-rail grade crossings.

Two scores, each 0..100, each with the plain-language reasons behind it:

* clearance: how likely a low-ground-clearance trailer (lowboy, car hauler,
  drop deck, moving van) is to hang up on the crossing. Built from the
  inventory's hump and W10-5 "Low Ground Clearance" sign fields, and from
  incident history where a truck or bus was stalled or stuck on the tracks.
* strike: how often vehicles have been hit at the crossing, weighted toward
  recent years and toward incidents that killed or injured people.

* turn: how likely a trailer is to strike the crossing's gates, lights or
  signal masts while the truck turns at an intersection right next to the
  tracks (trailer off-tracking). Built from the FRA "intersecting roadway
  within 500 feet" distance and OpenStreetMap turn geometry.
* storage: how likely a semi that has just crossed is made to stop with its
  trailer still on the tracks, because a traffic signal or stop sign sits
  closer to the far rail than a semi is long. Built from the FRA pre-signal
  storage distance, the FRA nearby-signal distance, and OpenStreetMap signal
  and stop sign positions.

The risk level is driven by the highest score. Train volume, train speed
and the type of warning device do not change the score: they are reported
alongside it as "consequence" context, because they say how bad a hang-up
would be, not how likely.

Weights are deliberately simple and listed in WEIGHTS so they can be tuned.
"""

from dataclasses import dataclass, field

WEIGHTS = {
    "hump": 50,
    "low_clearance_sign": 40,
    "truck_trailer_stuck": 30,      # per incident, a semi stalled/stuck on the crossing
    "truck_trailer_stuck_cap": 60,
    "long_vehicle_stuck": 12,       # per incident, truck or bus stalled/stuck
    "long_vehicle_stuck_cap": 24,
    "unpaved": 10,
    "unconsolidated_surface": 5,
    "strike_incident": 15,          # per incident, before recency weighting
    "strike_truck_bonus": 5,        # extra per incident involving a truck or bus
    "strike_fatal": 10,             # per fatal incident
    "strike_injury": 4,             # per injury incident
    # Stop after the tracks. Storage is the clear distance from the far rail
    # to where the truck must stop.
    "storage_fouls": 70,            # shorter than a semi plus the track envelope
    "storage_queue": 40,            # a semi fits only with nothing stopped ahead of it
    "storage_tight": 15,            # a semi fits behind about two cars
    "storage_side_unknown": 0.6,    # FRA signal distance: not known to be past the tracks
    "storage_preempt_credit": 15,   # signal interconnected/preempted, or pre-signals
    # Tight turn next to the crossing.
    "turn_very_close": 50,          # intersection within TURN_VERY_CLOSE_FT
    "turn_close": 35,               # within TURN_CLOSE_FT
    "turn_near": 15,                # within TURN_NEAR_FT (measured on OSM)
    "turn_sharp": 20,               # turn sharper than SHARP_TURN_DEG
    "turn_gates": 10,               # gate arms present (the most often struck)
    "turn_passive": 0.5,            # no lights or gates: only signs to strike
    "multi_bonus": 10,              # two or more scores of 25+
}

# Typical tractor with 53 ft trailer (WB-67 design vehicle is about 74 ft),
# plus the 6 ft dynamic envelope past the far rail that must stay clear.
SEMI_LENGTH_FT = 74
DYNAMIC_ENVELOPE_FT = 6
QUEUED_CAR_FT = 25                  # one car plus the gap behind it
TURN_VERY_CLOSE_FT = 50
TURN_CLOSE_FT = 100
TURN_NEAR_FT = 150
SHARP_TURN_DEG = 70                 # interior angle; 90 is a square corner
FT_PER_M = 3.28084

LEVELS = [(50, "high"), (25, "medium"), (1, "low")]


def recency_weight(years_ago):
    """Full weight for the last 10 years, half for 10-20, a quarter beyond."""
    if years_ago is None:
        return 0.5
    if years_ago < 10:
        return 1.0
    if years_ago < 20:
        return 0.5
    return 0.25


def level_for(score):
    for threshold, name in LEVELS:
        if score >= threshold:
            return name
    return "none"


@dataclass
class IncidentSummary:
    total: int = 0
    recent: int = 0                  # last 10 years
    killed: int = 0
    injured: int = 0
    truck_trailer: int = 0           # incidents involving a truck-trailer
    truck_trailer_stuck: int = 0     # truck-trailer stalled or stuck on crossing
    long_vehicle_stuck: int = 0      # other trucks/buses stalled or stuck
    last_year: int = None
    weighted: float = 0.0            # recency-weighted strike points
    years: list = field(default_factory=list)


def add_incident(summary, *, year, user, position, killed, injured, current_year):
    from .codes import LONG_WHEELBASE

    summary.total += 1
    years_ago = None if year is None else max(0, current_year - year)
    w = recency_weight(years_ago)
    if years_ago is not None and years_ago < 10:
        summary.recent += 1
    if year is not None:
        summary.years.append(year)
        summary.last_year = year if summary.last_year is None else max(summary.last_year, year)
    summary.killed += killed or 0
    summary.injured += injured or 0

    points = WEIGHTS["strike_incident"]
    if user in LONG_WHEELBASE:
        points += WEIGHTS["strike_truck_bonus"]
    if killed:
        points += WEIGHTS["strike_fatal"]
    elif injured:
        points += WEIGHTS["strike_injury"]
    summary.weighted += points * w

    if user == "C":
        summary.truck_trailer += 1
    if position == 1:
        if user == "C":
            summary.truck_trailer_stuck += 1
        elif user in LONG_WHEELBASE:
            summary.long_vehicle_stuck += 1


def score_crossing(attrs, incidents):
    """attrs: dict from build.inventory_record; incidents: IncidentSummary or None.

    Returns dict with clearance, strike, score, level and reasons.
    """
    reasons = []
    clearance = 0

    if attrs.get("hump"):
        clearance += WEIGHTS["hump"]
        reasons.append("Inventory lists this as a humped crossing")
    if attrs.get("low_clearance_signs"):
        clearance += WEIGHTS["low_clearance_sign"]
        n = attrs["low_clearance_signs"]
        reasons.append(f"Posted Low Ground Clearance sign (W10-5){'' if n == 1 else f', {n} signs'}")
    if attrs.get("paved") is False:
        clearance += WEIGHTS["unpaved"]
        reasons.append("Roadway at crossing is unpaved")
    if attrs.get("unconsolidated"):
        clearance += WEIGHTS["unconsolidated_surface"]
        reasons.append("Unconsolidated crossing surface")

    if incidents:
        if incidents.truck_trailer_stuck:
            clearance += min(
                WEIGHTS["truck_trailer_stuck"] * incidents.truck_trailer_stuck,
                WEIGHTS["truck_trailer_stuck_cap"],
            )
            n = incidents.truck_trailer_stuck
            reasons.append(
                f"{n} incident{'s' if n > 1 else ''} with a truck-trailer stalled or stuck on the tracks"
            )
        if incidents.long_vehicle_stuck:
            clearance += min(
                WEIGHTS["long_vehicle_stuck"] * incidents.long_vehicle_stuck,
                WEIGHTS["long_vehicle_stuck_cap"],
            )
            n = incidents.long_vehicle_stuck
            reasons.append(f"{n} incident{'s' if n > 1 else ''} with a truck or bus stalled or stuck")

    clearance = min(100, clearance)

    turn, turn_reasons = turn_score(attrs)
    storage, storage_reasons = storage_score(attrs)
    reasons += turn_reasons + storage_reasons

    strike = 0
    if incidents and incidents.total:
        strike = min(100, round(incidents.weighted))
        parts = [f"{incidents.total} reported vehicle strike{'s' if incidents.total > 1 else ''}"]
        if incidents.recent:
            parts.append(f"{incidents.recent} in the last 10 years")
        if incidents.last_year:
            parts.append(f"most recent {incidents.last_year}")
        reasons.append(", ".join(parts))
        if incidents.killed or incidents.injured:
            reasons.append(f"{incidents.killed} killed, {incidents.injured} injured")

    score = combine(clearance, strike, turn, storage)

    return {
        "clearance": clearance,
        "strike": strike,
        "turn": turn,
        "storage": storage,
        "score": score,
        "level": level_for(score),
        "reasons": reasons,
    }


def combine(*scores):
    """Overall score: the highest, plus a bonus when two or more kinds of
    hazard are at least medium (kept in step with web/src/geo.js)."""
    score = max(scores)
    if sum(1 for x in scores if x >= 25) >= 2:
        score = min(100, score + WEIGHTS["multi_bonus"])
    return score


def _ft(meters):
    return None if meters is None else meters * FT_PER_M


def turn_score(attrs):
    """Tight turn next to the crossing. Returns (score, reasons)."""
    candidates = []
    if attrs.get("osm_ix_m") is not None:
        candidates.append((_ft(attrs["osm_ix_m"]), "OpenStreetMap"))
    if attrs.get("fra_ix_ft") is not None:
        candidates.append((attrs["fra_ix_ft"], "FRA inventory"))
    if not candidates:
        return 0, []
    dist, source = min(candidates)
    angle = attrs.get("osm_turn_deg")

    if dist <= TURN_VERY_CLOSE_FT:
        score = WEIGHTS["turn_very_close"]
    elif dist <= TURN_CLOSE_FT:
        score = WEIGHTS["turn_close"]
    elif dist <= TURN_NEAR_FT and source == "OpenStreetMap":
        score = WEIGHTS["turn_near"]
    else:
        return 0, []

    where = "at the crossing" if dist < 1 else f"{round(dist)} ft from the crossing ({source})"
    verb = "may" if score < WEIGHTS["turn_close"] else "can"
    reasons = [f"Intersection {where}: a turning trailer {verb} swing into the crossing's gates and signals"]
    if angle is not None and angle <= SHARP_TURN_DEG:
        score += WEIGHTS["turn_sharp"]
        reasons.append(f"Sharp turn there ({round(angle)} degrees between roads)")
    if attrs.get("gates"):
        score += WEIGHTS["turn_gates"]
    if attrs.get("active") is False:
        score = round(score * WEIGHTS["turn_passive"])
        reasons.append("No lights or gates at the crossing, only signs to strike")
    return min(100, score), reasons


def _storage_points(ft):
    foul = SEMI_LENGTH_FT + DYNAMIC_ENVELOPE_FT
    if ft < foul:
        return WEIGHTS["storage_fouls"]
    if ft < foul + QUEUED_CAR_FT:
        return WEIGHTS["storage_queue"]
    if ft < foul + 2 * QUEUED_CAR_FT:
        return WEIGHTS["storage_tight"]
    return 0


def storage_score(attrs):
    """Traffic signal or stop sign just past the tracks. Returns (score, reasons)."""
    foul = SEMI_LENGTH_FT + DYNAMIC_ENVELOPE_FT
    best = (0, None)
    # FRA pre-signal storage distance: measured from the crossing to the
    # downstream intersection's stop line.
    if attrs.get("fra_storage_ft"):
        ft = attrs["fra_storage_ft"]
        pts = _storage_points(ft)
        best = max(best, (pts, ("signal", ft, "FRA inventory storage distance", True)), key=lambda x: x[0])
    # OSM: signal or stop sign found walking along the road past the rails.
    if attrs.get("osm_storage_m") is not None:
        ft = _ft(attrs["osm_storage_m"])
        kind = attrs.get("osm_stop_kind") or "signal"
        pts = _storage_points(ft)
        best = max(best, (pts, (kind, ft, "OpenStreetMap", True)), key=lambda x: x[0])
    # FRA nearby signalized intersection: distance known, side of the tracks not.
    if attrs.get("fra_ix_ft") is not None and attrs.get("nearby_signal"):
        ft = attrs["fra_ix_ft"]
        pts = round(_storage_points(ft) * WEIGHTS["storage_side_unknown"])
        best = max(best, (pts, ("signal", ft, "FRA inventory", False)), key=lambda x: x[0])

    score, info = best
    if not score:
        return 0, []
    kind, ft, source, side_known = info
    what = "Traffic signal" if kind == "signal" else "Stop sign"
    if side_known:
        room = f"{round(ft)} ft past the tracks ({source})"
    else:
        room = f"{round(ft)} ft from the crossing ({source}; may be on either side)"
    if ft < foul:
        tail = f"a semi stopped there leaves its trailer on the tracks (needs about {foul} ft)"
    elif ft < foul + QUEUED_CAR_FT:
        tail = "a semi stopped behind even one car leaves its trailer on the tracks"
    else:
        tail = "a semi stopped behind a short queue leaves its trailer on the tracks"
    reasons = [f"{what} {room}: {tail}"]
    if kind == "signal" and (attrs.get("preempted") or attrs.get("pre_signals")):
        score = max(0, score - WEIGHTS["storage_preempt_credit"])
        reasons.append(
            "Signal is tied to the crossing (preemption or pre-signals), which helps clear the tracks"
        )
    return score, reasons
