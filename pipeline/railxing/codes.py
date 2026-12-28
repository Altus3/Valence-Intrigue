"""Turns raw FRA cell values into ordinary Python values.

The FRA (Federal Railroad Administration) has changed its forms over the
years, so one fact can be written several ways. "This crossing is at grade"
may appear as "1", "At Grade" or "AT GRADE". Every function here accepts all
the spellings we know of and gives back one consistent answer.

Two habits to keep when adding a decoder:

* Say "unknown" (None, "" or 0) rather than guessing. "Not recorded" and
  "recorded as no" are different facts. parse_bool doesn't live up to this
  for blank cells: see the note there.
* When a crossing might be dropped because a value is missing, keep it.
  Showing a harmless crossing is better than hiding a dangerous one.

"Form 71" is the crossing inventory form and "Form 57" the collision report.
"""

import re

# ------------------------------------------------------------ basic values

# "2" means No because the FRA's yes/no boxes are numbered 1 = Yes, 2 = No.
_TRUE = {"Y", "YES", "TRUE", "T", "1", "X"}
_FALSE = {"N", "NO", "FALSE", "F", "0", "2", ""}


def clean(value):
    """Trim whitespace, treating None as empty text."""
    return (value or "").strip()


def parse_bool(value):
    """Read a yes/no field as True, False, or None if we don't recognize it.

    Known weakness: a blank cell gives False, not None, and so does a column
    the file doesn't have. That is harmless for most fields, but not for
    these two in fra.inventory_record():

    * "paved": a blank is scored as an unpaved road (+10).
    * "intersection_near": a blank means the distance to the intersection is
      ignored, even if the row has one.
    """
    v = clean(value).upper()
    if v in _TRUE:
        return True
    if v in _FALSE:
        return False
    if v.startswith("YES") or v.startswith("Y "):
        return True
    if v.startswith("NO"):
        return False
    return None


def parse_float(value):
    """Read a number, allowing thousands separators. None if there isn't one."""
    v = clean(value).replace(",", "")
    if not v:
        return None
    try:
        return float(v)
    except ValueError:
        return None


def parse_int(value):
    """Like parse_float, but drops any decimal part."""
    f = parse_float(value)
    return None if f is None else int(f)


def positive_float(value):
    """Read a distance in feet. Blank, zero and negative all mean unknown (None)."""
    f = parse_float(value)
    return f if f is not None and f > 0 else None


def parse_count(value):
    """Read "how many are there?", which some files answer with only yes or no.

    "3" -> 3, "Yes" -> 1, "" -> 0.

    Watch out: a number is always taken as a count, so "2" means two. If a
    file turns out to use the FRA's 1 = Yes / 2 = No coding for one of these
    columns, "2" would be misread. Check with --print-columns (see build.py).
    """
    v = clean(value)
    if not v:
        return 0
    try:
        return max(0, int(float(v)))
    except ValueError:
        return 1 if parse_bool(v) else 0


def parse_year(year_value, date_value):
    """Get a four-digit year from a year column, or failing that from a date.

    Two-digit years are split at 50: "98" is 1998 and "05" is 2005.
    """
    year = parse_int(year_value)
    if year is not None:
        if year < 100:
            year += 1900 if year > 50 else 2000
        return year
    m = re.search(r"(19|20)\d\d", date_value or "")
    return int(m.group(0)) if m else None


# -------------------------------------------- crossing inventory (Form 71)

def is_at_grade(value):
    """True if road and rail meet at the same level, so vehicles cross the tracks.

    The other codes mean the railroad passes under or over the road, where a
    truck can neither hang up nor be hit by a train.
    """
    v = clean(value).upper()
    if not v:
        return True  # unknown: keep it rather than hide a possible hazard
    return v == "1" or v == "ATGRADE" or v.startswith("AT GRADE")


def is_public(value):
    """True for a public crossing, and also when the type isn't recorded."""
    v = clean(value).upper()
    if not v:
        return True
    return v in {"3", "PUBLIC", "PUB"} or v.startswith("PUBLIC")


def is_closed(closed_value, reason_value=""):
    """True if the crossing no longer exists.

    Some files have a "closed" column. Others only mention it in the reason
    the record was last updated, such as "Closed Crossing".
    """
    if parse_bool(closed_value):
        return True
    return "CLOSED" in clean(reason_value).upper()


def is_unconsolidated_surface(value):
    """True if the crossing surface is loose material such as gravel or dirt.

    The field can list several numbered surface types; 8 is "unconsolidated".
    We compare whole numbers so that "18" isn't mistaken for an 8.
    """
    v = clean(value).upper()
    if not v:
        return False
    if "8" in re.findall(r"\d+", v):
        return True
    return any(word in v for word in ("UNCONSOLIDATED", "GRAVEL", "DIRT"))


def is_interconnected_for_signals(interconnection_value, preemption_value):
    """True if the nearby traffic signal knows when a train is coming.

    Such a signal is "interconnected" with the crossing and can turn green to
    let waiting vehicles off the tracks, which is called "preemption". It
    makes a short stopping space past the tracks somewhat less dangerous.
    """
    interconnection = clean(interconnection_value).upper()
    if interconnection == "2" or "TRAFFIC SIGNAL" in interconnection:
        return True
    preemption = clean(preemption_value).upper()
    if preemption in {"1", "2"} or "SIMULTANEOUS" in preemption or "ADVANCE" in preemption:
        return True
    return preemption in {"Y", "YES"}


# Ordered from least to most protection. "Passive" devices (1-4) are only
# signs. "Active" ones (5 and up) react to an approaching train.
WARNING_DEVICES = {
    1: "No signs or signals",
    2: "Other signs only",
    3: "Crossbucks",
    4: "Stop signs",
    5: "Special active warning",
    6: "Highway traffic signals, wigwags, bells",
    7: "Flashing lights",
    8: "Gates",
    9: "Four-quadrant gates",
}
_FIRST_ACTIVE_DEVICE = 5


def warning_device(code_value, gates_value=""):
    """Describe a crossing's warning equipment as (code, label, active).

    active is True for lights or gates, False for signs only, and None when
    nothing is recorded.
    """
    code = parse_int(code_value)
    if code in WARNING_DEVICES:
        return code, WARNING_DEVICES[code], code >= _FIRST_ACTIVE_DEVICE
    if parse_count(gates_value) > 0:
        return 8, WARNING_DEVICES[8], True
    text = clean(code_value)
    if text:
        upper = text.upper()
        active = "GATE" in upper or "FLASH" in upper or "SIGNAL" in upper
        return None, text, active
    return None, "Unknown", None


# ---------------------------------------------- collision reports (Form 57)

HIGHWAY_USERS = {
    "A": "Automobile",
    "B": "Truck",
    "C": "Truck-trailer",
    "D": "Pick-up truck",
    "E": "Van",
    "F": "Bus",
    "G": "School bus",
    "H": "Motorcycle",
    "J": "Other motor vehicle",
    "K": "Pedestrian",
    "M": "Other",
}

# Vehicles long or low enough to hang up on a humped crossing.
LONG_WHEELBASE = {"B", "C", "F", "G"}

# Used when a file spells the vehicle out. The first match wins, so order
# matters: "TRUCK-TRAILER" and "PICK-UP TRUCK" both contain "TRUCK", and
# "SCHOOL BUS" contains "BUS". Specific phrases must come before general ones.
_HIGHWAY_USER_KEYWORDS = [
    (("TRAILER", "SEMI", "TRACTOR"), "C"),
    (("SCHOOL",), "G"),
    (("PICK",), "D"),
    (("BUS",), "F"),
    (("TRUCK",), "B"),
    (("VAN",), "E"),
    (("AUTO",), "A"),
    (("MOTORCYCLE",), "H"),
    (("PEDESTRIAN",), "K"),
]


def highway_user(value):
    """Which kind of vehicle was hit, as a HIGHWAY_USERS letter. "" if blank."""
    v = clean(value).upper()
    if not v:
        return ""
    if v in HIGHWAY_USERS:
        return v
    if v == "CAR":
        return "A"
    for keywords, letter in _HIGHWAY_USER_KEYWORDS:
        if any(k in v for k in keywords):
            return letter
    return "M"


STALLED_OR_STUCK = 1

# As above, the first match wins.
_USER_POSITION_KEYWORDS = [
    (("STALL", "STUCK"), STALLED_OR_STUCK),
    (("TRAPPED",), 4),
    (("BLOCKED",), 5),
    (("STOPPED",), 2),
    (("MOVING",), 3),
]


def user_position(value):
    """What the vehicle was doing when it was hit. 0 if unknown.

    1 stalled or stuck, 2 stopped, 3 moving over, 4 trapped by traffic,
    5 blocked by gates.

    Only 1 affects the score. The FRA has no "trailer hung up" code, so a
    truck reported as stalled or stuck is the closest evidence we have.
    """
    v = clean(value).upper()
    if not v:
        return 0
    if re.match(r"\d", v):
        return int(v[0])
    for keywords, position in _USER_POSITION_KEYWORDS:
        if any(k in v for k in keywords):
            return position
    return 0
