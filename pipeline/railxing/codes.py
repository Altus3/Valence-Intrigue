"""Decoding of FRA code values.

FRA files mix numeric codes, letter codes and plain text across years and
export formats, so every decoder here accepts all three.
"""

import re

_TRUE = {"Y", "YES", "TRUE", "T", "1", "X"}
_FALSE = {"N", "NO", "FALSE", "F", "0", "2", ""}


def clean(value):
    return (value or "").strip()


def parse_bool(value):
    """Yes/no flag. Returns True, False, or None when unknown."""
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


def parse_count(value):
    """A sign count or yes/no field. Returns an int (0 when absent)."""
    v = clean(value)
    if not v:
        return 0
    try:
        return max(0, int(float(v)))
    except ValueError:
        b = parse_bool(v)
        return 1 if b else 0


def parse_float(value):
    v = clean(value).replace(",", "")
    if not v:
        return None
    try:
        return float(v)
    except ValueError:
        return None


def parse_int(value):
    f = parse_float(value)
    return None if f is None else int(f)


def is_at_grade(value):
    """Crossing position: 1 / 'At Grade' means road and rail meet."""
    v = clean(value).upper()
    if not v:
        return True  # unknown: keep it rather than hide a possible hazard
    if v in {"1", "AT GRADE", "ATGRADE"} or v.startswith("AT GRADE"):
        return True
    return False


def is_public(value):
    v = clean(value).upper()
    if not v:
        return True
    return v in {"3", "PUBLIC", "PUB"} or v.startswith("PUBLIC")


def is_closed(closed_value, reason_value=""):
    if parse_bool(closed_value):
        return True
    r = clean(reason_value).upper()
    return "CLOSED" in r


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


def highway_user(value):
    """Returns a letter code (A..M) or '' when unknown."""
    v = clean(value).upper()
    if not v:
        return ""
    if len(v) == 1 and v in HIGHWAY_USERS:
        return v
    if "TRAILER" in v or "SEMI" in v or "TRACTOR" in v:
        return "C"
    if "SCHOOL" in v:
        return "G"
    if "PICK" in v:
        return "D"
    if "BUS" in v:
        return "F"
    if "TRUCK" in v:
        return "B"
    if "VAN" in v:
        return "E"
    if "AUTO" in v or v == "CAR":
        return "A"
    if "MOTORCYCLE" in v:
        return "H"
    if "PEDESTRIAN" in v:
        return "K"
    return "M"


# Vehicles long or low enough to hang up on a humped crossing.
LONG_WHEELBASE = {"B", "C", "F", "G"}


def user_position(value):
    """Returns 1..5 per Form 57 (1 = stalled or stuck on crossing), or 0."""
    v = clean(value).upper()
    if not v:
        return 0
    m = re.match(r"^(\d)", v)
    if m:
        return int(m.group(1))
    if "STALL" in v or "STUCK" in v:
        return 1
    if "TRAPPED" in v:
        return 4
    if "BLOCKED" in v:
        return 5
    if "STOPPED" in v:
        return 2
    if "MOVING" in v:
        return 3
    return 0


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


def warning_device(code_value, gates_value=""):
    """Returns (code, label, active). Active means lights or gates."""
    code = parse_int(code_value)
    if code in WARNING_DEVICES:
        return code, WARNING_DEVICES[code], code >= 5
    if parse_count(gates_value) > 0:
        return 8, WARNING_DEVICES[8], True
    v = clean(code_value)
    if v:
        up = v.upper()
        active = "GATE" in up or "FLASH" in up or "SIGNAL" in up
        return None, v, active
    return None, "Unknown", None


def is_unconsolidated_surface(value):
    """Surface code 8 (unconsolidated, per Form 71 Part IV) or gravel/dirt text."""
    v = clean(value).upper()
    if not v:
        return False
    codes = set(re.findall(r"\d+", v))
    if "8" in codes:
        return True
    return any(w in v for w in ("UNCONSOLIDATED", "GRAVEL", "DIRT"))


def parse_distance_band(value):
    """'Less than 75 feet' -> (0, 75); '75 to 200 ft' -> (75, 200). Else None."""
    v = clean(value).upper()
    nums = [float(n) for n in re.findall(r"\d+(?:\.\d+)?", v)]
    if not nums:
        return None
    if ("LESS" in v or "<" in v or "UNDER" in v) and len(nums) == 1:
        return (0.0, nums[0])
    if len(nums) >= 2 and ("TO" in v or "-" in v):
        return (nums[0], nums[1])
    return None


def is_affirmative_device(value):
    """Interconnection/preemption fields: a 'not interconnected' or 'none'
    answer is False; any named type (simultaneous, advance, for traffic
    signals) or a yes is True."""
    v = clean(value).upper()
    if not v:
        return False
    if v.startswith("NOT") or v in {"NONE", "N", "NO", "0"}:
        return False
    b = parse_bool(v)
    if b is not None:
        return b
    return True
