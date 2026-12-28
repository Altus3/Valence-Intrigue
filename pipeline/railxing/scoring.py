"""Turns the facts about a crossing into a risk score from 0 to 100.

A semi can get into trouble at a crossing in four ways, and each gets its own
score:

* clearance: a low trailer (lowboy, car hauler, drop deck, moving van) gets
  stuck on the hump of the tracks, or "hangs up".
* strike: vehicles have been hit by trains here before.
* turn: there is an intersection right beside the tracks. A trailer cuts the
  corner behind its tractor ("off-tracking"), so it can swing into the gates
  and signal masts.
* storage: there is a signal or stop sign just past the tracks, too close for
  a whole semi to fit. It has to stop with its trailer still on the rails.
  "Storage" is the traffic engineer's word for the space vehicles wait in.

The overall score is the highest of the four, plus a small bonus when two or
more are serious (see combine). We take the highest rather than an average
because one severe hazard isn't made safer by the absence of the others.

Every score comes with plain-language reasons, which the app shows to the
driver. If you add evidence that changes a score, add a reason too.

Train count, train speed and warning devices are deliberately not scored.
They say how bad a hang-up would be, not how likely it is.

To adjust the scoring, change WEIGHTS and the distances below it. These are
judgment calls, not measured probabilities. web/src/scoring.js and
web/src/storage.js repeat some of these numbers so the app can re-score for a
particular truck. Change them together.
"""

from dataclasses import dataclass
from typing import NamedTuple, Optional

from .codes import LONG_WHEELBASE, STALLED_OR_STUCK
from .geo import FT_PER_M

WEIGHTS = {
    # Clearance
    "hump": 50,
    "low_clearance_sign": 40,
    "truck_trailer_stuck": 30,      # per incident, a semi stalled/stuck on the crossing
    "truck_trailer_stuck_cap": 60,
    "long_vehicle_stuck": 12,       # per incident, another truck or a bus stalled/stuck
    "long_vehicle_stuck_cap": 24,
    "unpaved": 10,
    "unconsolidated_surface": 5,
    # Strike
    "strike_incident": 15,          # per incident, before recency weighting
    "strike_truck_bonus": 5,        # extra per incident involving a truck or bus
    "strike_fatal": 10,             # extra per incident where someone died
    "strike_injury": 4,             # extra per incident with injuries but no deaths
    # Storage: the clear distance from the far rail to where the truck must stop
    "storage_fouls": 70,            # shorter than a semi plus the track envelope
    "storage_queue": 40,            # a semi fits only with nothing stopped ahead of it
    "storage_tight": 15,            # a semi fits behind one car, but not two
    "storage_side_unknown": 0.6,    # multiplier: the signal may be before the tracks instead
    "storage_preempt_credit": 15,   # subtracted: signal is tied to the crossing, or has pre-signals
    # Turn
    "turn_very_close": 50,          # intersection within TURN_VERY_CLOSE_FT
    "turn_close": 35,               # within TURN_CLOSE_FT
    "turn_near": 15,                # within TURN_NEAR_FT (measured on OSM)
    "turn_sharp": 20,               # extra when the turn is SHARP_TURN_DEG or tighter
    "turn_gates": 10,               # extra for gate arms (the most often struck)
    "turn_passive": 0.5,            # multiplier: no lights or gates, only signs to strike
    # Overall
    "multi_bonus": 10,              # two or more scores at least medium
}

# A typical tractor with a 53 ft trailer. The engineers' standard version, the
# "WB-67 design vehicle", is about 74 ft.
SEMI_LENGTH_FT = 74
# A train is wider than its rails, so this much past the far rail must be clear.
DYNAMIC_ENVELOPE_FT = 6
# Room a semi needs past the far rail to be completely off the crossing. With
# less than this it "fouls" the tracks.
FOUL_FT = SEMI_LENGTH_FT + DYNAMIC_ENVELOPE_FT
QUEUED_CAR_FT = 25                  # one waiting car plus the gap behind it

TURN_VERY_CLOSE_FT = 50
TURN_CLOSE_FT = 100
TURN_NEAR_FT = 150
SHARP_TURN_DEG = 70                 # angle between the roads; 90 is a square corner

MEDIUM_SCORE = 25
LEVELS = [(50, "high"), (MEDIUM_SCORE, "medium"), (1, "low")]


def level_for(score):
    """Name for a score: high, medium, low or none."""
    for threshold, name in LEVELS:
        if score >= threshold:
            return name
    return "none"


# ------------------------------------------------------- collision history

@dataclass
class IncidentSummary:
    """Running totals of the collisions at one crossing."""

    total: int = 0
    recent: int = 0                  # in the last 10 years
    killed: int = 0
    injured: int = 0
    truck_trailer: int = 0           # involving a truck-trailer
    truck_trailer_stuck: int = 0     # truck-trailer stalled or stuck on the crossing
    long_vehicle_stuck: int = 0      # other truck, or a bus, stalled or stuck
    last_year: Optional[int] = None
    weighted: float = 0.0            # strike points, with older incidents counting less


def recency_weight(years_ago):
    """How much an incident counts, given its age.

    A crossing may have been rebuilt since an old collision, so evidence fades
    with time. An unknown date is treated like a middle-aged one.
    """
    if years_ago is None:
        return 0.5
    if years_ago < 10:
        return 1.0
    if years_ago < 20:
        return 0.5
    return 0.25


def add_incident(summary, *, year, user, position, killed, injured, current_year):
    """Add one collision report to a crossing's running totals.

    user and position are the values from codes.highway_user() and
    codes.user_position().
    """
    years_ago = None if year is None else max(0, current_year - year)

    summary.total += 1
    summary.killed += killed or 0
    summary.injured += injured or 0
    if years_ago is not None and years_ago < 10:
        summary.recent += 1
    if year is not None:
        summary.last_year = year if summary.last_year is None else max(summary.last_year, year)

    points = WEIGHTS["strike_incident"]
    if user in LONG_WHEELBASE:
        points += WEIGHTS["strike_truck_bonus"]
    if killed:
        points += WEIGHTS["strike_fatal"]
    elif injured:
        points += WEIGHTS["strike_injury"]
    summary.weighted += points * recency_weight(years_ago)

    # A stuck truck counts twice on purpose: above as a strike, and here as
    # evidence that long vehicles hang up at this crossing.
    is_truck_trailer = user == "C"
    if is_truck_trailer:
        summary.truck_trailer += 1
    if position == STALLED_OR_STUCK:
        if is_truck_trailer:
            summary.truck_trailer_stuck += 1
        elif user in LONG_WHEELBASE:
            summary.long_vehicle_stuck += 1


# ----------------------------------------------------------- overall score

def score_crossing(attrs, incidents):
    """Score one crossing.

    attrs is the dict made by fra.inventory_record(). incidents is the
    crossing's IncidentSummary, or None if it has no collision history.

    Returns the four scores, the overall score and level, and the reasons.
    """
    clearance, clearance_reasons = clearance_score(attrs, incidents)
    turn, turn_reasons = turn_score(attrs)
    storage, storage_reasons = storage_score(attrs)
    strike, strike_reasons = strike_score(incidents)
    score = combine(clearance, strike, turn, storage)
    return {
        "clearance": clearance,
        "strike": strike,
        "turn": turn,
        "storage": storage,
        "score": score,
        "level": level_for(score),
        "reasons": clearance_reasons + turn_reasons + storage_reasons + strike_reasons,
    }


def combine(*scores):
    """Overall score: the highest, plus a bonus if two or more are at least medium.

    web/src/scoring.js effectiveScore() does the same. Keep them in step.
    """
    score = max(scores)
    if sum(1 for s in scores if s >= MEDIUM_SCORE) >= 2:
        score = min(100, score + WEIGHTS["multi_bonus"])
    return score


# --------------------------------------------------------- the four scores
#
# Each returns (score, reasons). Fields are read with attrs.get() so that a
# missing fact simply adds nothing.

def clearance_score(attrs, incidents):
    """Hang-up risk: could a low trailer get stuck on the tracks?"""
    score = 0
    reasons = []

    if attrs.get("hump"):
        score += WEIGHTS["hump"]
        reasons.append("Inventory lists this as a humped crossing")
    signs = attrs.get("low_clearance_signs")
    if signs:
        score += WEIGHTS["low_clearance_sign"]
        reasons.append(f"Posted Low Ground Clearance sign (W10-5){'' if signs == 1 else f', {signs} signs'}")
    # "is False", not "not", so that None (an answer we couldn't read) isn't
    # taken as unpaved. A blank does arrive as False: see codes.parse_bool().
    if attrs.get("paved") is False:
        score += WEIGHTS["unpaved"]
        reasons.append("Roadway at crossing is unpaved")
    if attrs.get("unconsolidated"):
        score += WEIGHTS["unconsolidated_surface"]
        reasons.append("Unconsolidated crossing surface")

    # Caps stop a long history from drowning out everything else.
    if incidents and incidents.truck_trailer_stuck:
        n = incidents.truck_trailer_stuck
        score += min(WEIGHTS["truck_trailer_stuck"] * n, WEIGHTS["truck_trailer_stuck_cap"])
        reasons.append(f"{_incidents(n)} with a truck-trailer stalled or stuck on the tracks")
    if incidents and incidents.long_vehicle_stuck:
        n = incidents.long_vehicle_stuck
        score += min(WEIGHTS["long_vehicle_stuck"] * n, WEIGHTS["long_vehicle_stuck_cap"])
        reasons.append(f"{_incidents(n)} with a truck or bus stalled or stuck")

    return min(100, score), reasons


def _incidents(n):
    return f"{n} incident{'s' if n > 1 else ''}"


def strike_score(incidents):
    """Strike history: how often have trains hit vehicles here?

    The points were added up report by report in add_incident().
    """
    if not incidents or not incidents.total:
        return 0, []

    parts = [f"{incidents.total} reported vehicle strike{'s' if incidents.total > 1 else ''}"]
    if incidents.recent:
        parts.append(f"{incidents.recent} in the last 10 years")
    if incidents.last_year:
        parts.append(f"most recent {incidents.last_year}")
    reasons = [", ".join(parts)]
    if incidents.killed or incidents.injured:
        reasons.append(f"{incidents.killed} killed, {incidents.injured} injured")
    return min(100, round(incidents.weighted)), reasons


def turn_score(attrs):
    """Turn at crossing: could a turning trailer swing into the signals?

    Both the FRA inventory and OpenStreetMap can tell us how far away the
    nearest intersection is. We believe whichever says it is closer.
    """
    distances = []
    if attrs.get("osm_ix_m") is not None:
        distances.append((attrs["osm_ix_m"] * FT_PER_M, "OpenStreetMap"))
    if attrs.get("fra_ix_ft") is not None:
        distances.append((attrs["fra_ix_ft"], "FRA inventory"))
    if not distances:
        return 0, []
    dist, source = min(distances)

    if dist <= TURN_VERY_CLOSE_FT:
        score = WEIGHTS["turn_very_close"]
    elif dist <= TURN_CLOSE_FT:
        score = WEIGHTS["turn_close"]
    elif dist <= TURN_NEAR_FT and source == "OpenStreetMap":
        # The FRA distance is only approximate, so it isn't trusted this far out.
        score = WEIGHTS["turn_near"]
    else:
        return 0, []

    where = "at the crossing" if dist < 1 else f"{round(dist)} ft from the crossing ({source})"
    verb = "may" if score < WEIGHTS["turn_close"] else "can"
    reasons = [f"Intersection {where}: a turning trailer {verb} swing into the crossing's gates and signals"]

    angle = attrs.get("osm_turn_deg")
    if angle is not None and angle <= SHARP_TURN_DEG:
        score += WEIGHTS["turn_sharp"]
        reasons.append(f"Sharp turn there ({round(angle)} degrees between roads)")
    if attrs.get("gates"):
        score += WEIGHTS["turn_gates"]
    if attrs.get("active") is False:  # None means unknown, which we don't discount
        score = round(score * WEIGHTS["turn_passive"])
        reasons.append("No lights or gates at the crossing, only signs to strike")
    return min(100, score), reasons


class StopEvidence(NamedTuple):
    """One source's claim that a truck must stop soon after the tracks."""

    points: int
    kind: str           # "signal" or "stop"
    feet: float         # room between the tracks and the stop
    source: str
    side_known: bool    # False if the signal might be before the tracks instead


def storage_score(attrs):
    """Stop past tracks: must a semi stop with its trailer still on the rails?

    Up to three sources can say so, and the worst one wins.
    """
    evidence = _stop_evidence(attrs)
    if not evidence:
        return 0, []
    worst = max(evidence, key=lambda e: e.points)
    if not worst.points:
        return 0, []

    score = worst.points
    reasons = [_describe_stop(worst)]
    # Only a signal can be tied to the crossing. A stop sign can't let anyone go.
    if worst.kind == "signal" and (attrs.get("preempted") or attrs.get("pre_signals")):
        score = max(0, score - WEIGHTS["storage_preempt_credit"])
        reasons.append(
            "Signal is tied to the crossing (preemption or pre-signals), which helps clear the tracks"
        )
    return score, reasons


def _stop_evidence(attrs):
    """Collect what each source says. On a tie the first one listed is used."""
    evidence = []

    # 1. FRA: a "pre-signal" is a signal placed before the tracks to keep them
    # clear. Its storage distance runs from the crossing to the next stop line.
    if attrs.get("fra_storage_ft"):
        feet = attrs["fra_storage_ft"]
        evidence.append(StopEvidence(
            _storage_points(feet), "signal", feet, "FRA inventory storage distance", True))

    # 2. OpenStreetMap: a signal or stop sign found by following the road.
    if attrs.get("osm_storage_m") is not None:
        feet = attrs["osm_storage_m"] * FT_PER_M
        kind = attrs.get("osm_stop_kind") or "signal"
        evidence.append(StopEvidence(_storage_points(feet), kind, feet, "OpenStreetMap", True))

    # 3. FRA: an intersection with signals nearby. We know how far, but not on
    # which side of the tracks, so it counts for less.
    if attrs.get("fra_ix_ft") is not None and attrs.get("nearby_signal"):
        feet = attrs["fra_ix_ft"]
        points = round(_storage_points(feet) * WEIGHTS["storage_side_unknown"])
        evidence.append(StopEvidence(points, "signal", feet, "FRA inventory", False))

    return evidence


def _storage_points(feet):
    """Points for having this much room past the tracks, for a 74 ft semi.

    web/src/storage.js storagePoints() repeats this for any truck length.
    """
    if feet < FOUL_FT:
        return WEIGHTS["storage_fouls"]
    if feet < FOUL_FT + QUEUED_CAR_FT:
        return WEIGHTS["storage_queue"]
    if feet < FOUL_FT + 2 * QUEUED_CAR_FT:
        return WEIGHTS["storage_tight"]
    return 0


def _describe_stop(stop):
    """The sentence shown to the driver for a StopEvidence."""
    what = "Traffic signal" if stop.kind == "signal" else "Stop sign"
    if stop.side_known:
        where = f"{round(stop.feet)} ft past the tracks ({stop.source})"
    else:
        where = f"{round(stop.feet)} ft from the crossing ({stop.source}; may be on either side)"

    if stop.feet < FOUL_FT:
        effect = f"a semi stopped there leaves its trailer on the tracks (needs about {FOUL_FT} ft)"
    elif stop.feet < FOUL_FT + QUEUED_CAR_FT:
        effect = "a semi stopped behind even one car leaves its trailer on the tracks"
    else:
        effect = "a semi stopped behind a short queue leaves its trailer on the tracks"
    return f"{what} {where}: {effect}"
