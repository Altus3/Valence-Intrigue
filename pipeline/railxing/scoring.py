"""Risk scoring for semi trucks at highway-rail grade crossings.

Two scores, each 0..100, each with the plain-language reasons behind it:

* clearance: how likely a low-ground-clearance trailer (lowboy, car hauler,
  drop deck, moving van) is to hang up on the crossing. Built from the
  inventory's hump and W10-5 "Low Ground Clearance" sign fields, and from
  incident history where a truck or bus was stalled or stuck on the tracks.
* strike: how often vehicles have been hit at the crossing, weighted toward
  recent years and toward incidents that killed or injured people.

The risk level is driven by the higher of the two. Train volume, train speed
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
}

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

    score = max(clearance, strike)
    # Both kinds of evidence together are worse than either alone.
    if clearance >= 25 and strike >= 25:
        score = min(100, score + 10)

    return {
        "clearance": clearance,
        "strike": strike,
        "score": score,
        "level": level_for(score),
        "reasons": reasons,
    }
