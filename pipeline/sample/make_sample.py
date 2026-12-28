"""Make small, invented data files so you can run everything offline.

    python sample/make_sample.py

It writes files in the same layouts as the real downloads: crossings,
collisions, bridges and OpenStreetMap roads. None of it is real. Every id
starts with "SYN", and "SYNTHETIC" in the file names makes the app show a
warning banner. For real data, use `python -m railxing.fetch`.

There are two parts:

* a few crossings placed by hand, each showing one kind of hazard. The tests
  check these by id, so take care when changing them.
* a couple of hundred ordinary crossings as background.

The random numbers start from a fixed seed, so every run gives exactly the
same files.
"""

import csv
import json
import math
import os
import random

HERE = os.path.dirname(os.path.abspath(__file__))

# ------------------------------------------------------ invented crossings

# Column names a real file might use (see INVENTORY_COLUMNS in config.py)
INV_HEADER = [
    "CrossingID", "Latitude", "Longitude", "StateName", "CountyName", "CityName",
    "Street", "HighwayName", "RailroadName", "CrossingPosition", "CrossingType",
    "CrossingClosed", "HumpCrossing", "LowGroundClearanceSigns", "RoadwayPaved",
    "CrossingSurface", "WarningDevice", "TotalDailyTrains", "MaxTimetableSpeed",
    "MainTracks", "AADT", "PercentTrucks",
    # Turning and stopping near the crossing (GCIS field names)
    "HwyNear", "HwynDist", "HwynrSig", "HwyTrafSignl", "Intrprmp", "PrempType",
    "HwtrfPsig", "HwtrfPsigsdis", "Gates",
]
TURN_STOP_COLS = INV_HEADER[-9:]
INC_HEADER = [
    "GradeCrossingID", "Date", "Year4", "HighwayUser", "HighwayUserPosition",
    "TotalKilled", "TotalInjured",
]

# Crossings placed by hand:
#   (id, lat, lon, street, hump, number of W10-5 signs, paved, incidents)
# where each incident is (year, vehicle, what it was doing, killed, injured).
HAZARDS = [
    ("SYN0001A", 37.6872, -97.3301, "Synthetic Hump Rd", "Y", "2", "Y",
     [(2019, "Truck-trailer", "Stalled or stuck on crossing", 0, 0),
      (2022, "Truck-trailer", "Stalled or stuck on crossing", 0, 1)]),
    ("SYN0002B", 37.7210, -97.2905, "Synthetic Sign Ave", "N", "1", "Y", []),
    ("SYN0003C", 37.6501, -97.4012, "Synthetic Strike St", "N", "0", "Y",
     [(2017, "Automobile", "Moving over crossing", 1, 0),
      (2020, "Pick-up truck", "Moving over crossing", 0, 2),
      (2023, "Automobile", "Stopped on crossing", 0, 0)]),
    ("SYN0004D", 37.7404, -97.3710, "Synthetic Gravel Ln", "N", "0", "N",
     [(2008, "Truck", "Stalled or stuck on crossing", 0, 0)]),
    ("SYN0005E", 37.6950, -97.2400, "Synthetic Old Hit Rd", "N", "0", "Y",
     [(1996, "Automobile", "Moving over crossing", 0, 1)]),
    # Tight turn and stop-after-tracks hazards (fields in TURN_STOP below).
    ("SYN0008H", 37.6400, -97.3600, "Synthetic Corner St", "N", "0", "Y", []),
    ("SYN0009J", 37.6450, -97.3200, "Synthetic Signal Ave", "N", "0", "Y", []),
    ("SYN0010K", 37.7300, -97.4200, "Synthetic Near Signal Rd", "N", "0", "Y", []),
    ("SYN0011L", 37.6600, -97.4500, "Synthetic Stop Rd", "N", "0", "Y", []),
    ("SYN0012M", 37.6700, -97.2600, "Synthetic Double Track Rd", "N", "0", "Y", []),
    # On the web app's demo trip (web/test/fixtures.js): short storage for the
    # route-level clear storage check.
    ("SYN0013N", 37.6501, -97.4700, "Synthetic Short Rd", "N", "0", "Y", []),
    ("SYN0014P", 37.6872, -97.3000, "Synthetic Presignal Rd", "N", "0", "Y", []),
    ("SYN0015Q", 37.6872, -97.2700, "Synthetic Preempt Rd", "N", "0", "Y", []),
    # Closed and grade-separated crossings: must be dropped by the pipeline.
    ("SYN0006F", 37.7000, -97.3000, "Synthetic Closed Rd", "Y", "1", "Y", []),
    ("SYN0007G", 37.7100, -97.3100, "Synthetic Overpass", "Y", "1", "Y", []),
]


# What is near some of those crossings, in the order of TURN_STOP_COLS:
# HwyNear, HwynDist, HwynrSig, HwyTrafSignl, Intrprmp, PrempType, HwtrfPsig,
# HwtrfPsigsdis, Gates. For the yes/no fields, "1" is yes and "2" is no.
TURN_STOP = {
    # Intersection 40 ft from a gated crossing: tight turn.
    "SYN0008H": ["1", "40", "2", "2", "1", "", "2", "", "2"],
    # Pre-signal storage of 60 ft past the tracks, signal not interconnected.
    "SYN0009J": ["1", "120", "1", "1", "1", "", "2", "60", "2"],
    # Signalized intersection 90 ft away, side of the tracks unknown.
    "SYN0010K": ["1", "90", "1", "2", "1", "", "2", "", "2"],
    # Signalized intersection 60 ft away.
    "SYN0013N": ["1", "60", "1", "2", "1", "", "2", "", "2"],
    # Pre-signal storage of 70 ft: too short for a semi, enough for a 40 ft truck.
    "SYN0014P": ["1", "110", "1", "1", "1", "", "1", "70", "2"],
    # Signalized intersection 90 ft away, interconnected and preempted.
    "SYN0015Q": ["1", "90", "1", "2", "2", "1", "2", "", "2"],
}

# -------------------------------------------------------- invented bridges

# Structures on the demo trip. Clearances and lengths are meters:
# (number, lat, lon, carried, crosses, under_m, over_m, length_m)
STRUCTURES = [
    ("SYNB0001", 37.6501, -97.4400, "SYNTHETIC RR", "SYNTHETIC RD", "3.86", "99.99", "12"),
    ("SYNB0002", 37.6872, -97.2500, "I 135", "SYNTHETIC HUMP RD", "4.17", "99.99", "40"),
    ("SYNB0003", 37.6872, -97.2300, "SYNTHETIC TALL BR", "SYNTHETIC HUMP RD", "5.50", "99.99", "30"),
    ("SYNB0004", 37.6501, -97.4200, "SYNTHETIC RD", "SYNTHETIC CREEK", "0", "4.00", "35"),
]
NBI_HEADER = [
    "STATE_CODE_001", "STRUCTURE_NUMBER_008", "RECORD_TYPE_005A", "ROUTE_PREFIX_005B",
    "ROUTE_NUMBER_005D", "FEATURES_DESC_006A", "FACILITY_CARRIED_007", "LOCATION_009",
    "MIN_VERT_CLR_010", "LAT_016", "LONG_017", "OPEN_CLOSED_POSTED_041", "STRUCTURE_LEN_MT_049",
    "VERT_CLR_OVER_MT_053", "VERT_CLR_UND_REF_054A", "VERT_CLR_UND_054B",
]


def dms(value, digits):
    """Write decimal degrees the NBI's way, as DDMMSSss or DDDMMSSss.

    This is the reverse of structures.nbi_coord(). digits is 8 for latitude
    and 9 for longitude.
    """
    v = abs(value)
    d = int(v)
    m = int((v - d) * 60)
    s = round(((v - d) * 60 - m) * 60 * 100)
    return f"{d:0{digits - 6}d}{m:02d}{s:04d}"


def write_nbi():
    """NBI-style delimited file: single-quoted text, as FHWA publishes it."""
    rows = []
    for num, lat, lon, carried, crosses, under, over, length in STRUCTURES:
        rows.append(["20", num, "1", "", "", crosses, carried, "SYNTHETIC LOCATION", over,
                     dms(lat, 8), dms(lon, 9), "A", length, over,
                     "H" if under != "0" else "N", under])
    with open(os.path.join(HERE, "nbi_SYNTHETIC.txt"), "w", newline="") as f:
        w = csv.writer(f, quotechar="'", quoting=csv.QUOTE_ALL)
        w.writerow(NBI_HEADER)
        w.writerows(rows)
    return len(rows)


# ---------------------------------------------------- invented OpenStreetMap

def offset(lat, lon, north_m, east_m):
    """The point so many meters north and east of another."""
    return (lat + north_m / 111320.0,
            lon + east_m / (111320.0 * math.cos(math.radians(lat))))


def synthetic_osm():
    """Roads around two of the crossings, in the layout Overpass replies with.

    Ids are negative, so they can't be real OSM ids.
    """
    els = []
    ids = iter(range(-1, -1000, -1))

    def node(lat, lon, **tags):
        n = {"type": "node", "id": next(ids), "lat": round(lat, 7), "lon": round(lon, 7)}
        if tags:
            n["tags"] = tags
        els.append(n)
        return n["id"]

    def way(nodes, **tags):
        els.append({"type": "way", "id": next(ids), "nodes": nodes, "tags": tags})

    # SYN0011L: north-south road; a stop sign at an intersection 18 m north of
    # the tracks, where the side road leaves at a sharp 50 degree angle.
    lat, lon = 37.6600, -97.4500
    s = node(*offset(lat, lon, -100, 0))
    x = node(lat, lon, railway="level_crossing")
    ix = node(*offset(lat, lon, 18, 0), highway="stop")
    n = node(*offset(lat, lon, 120, 0))
    way([s, x, ix, n], highway="tertiary", name="Synthetic Stop Rd")
    a = math.radians(50)  # side road heads back south-east at 50 degrees
    side = node(*offset(lat, lon, 18 - 80 * math.cos(a), 80 * math.sin(a)))
    way([ix, side], highway="residential")

    # SYN0012M: two tracks 5 m apart; a signalized square intersection 35 m
    # past the far track.
    lat, lon = 37.6700, -97.2600
    s = node(*offset(lat, lon, 0, -100))
    x1 = node(lat, lon, railway="level_crossing")
    x2 = node(*offset(lat, lon, 0, 5), railway="level_crossing")
    ix = node(*offset(lat, lon, 0, 40), highway="traffic_signals")
    e = node(*offset(lat, lon, 0, 140))
    way([s, x1, x2, ix, e], highway="secondary", name="Synthetic Double Track Rd")
    nn = node(*offset(lat, lon, 80, 40))
    sn = node(*offset(lat, lon, -80, 40))
    way([nn, ix, sn], highway="secondary")
    return {"version": 0.6, "generator": "railxing SYNTHETIC sample", "elements": els}


# --------------------------------------------------------- write the files

def main():
    rng = random.Random(57)  # the fixed seed
    inv_rows, inc_rows = [], []
    for cid, lat, lon, street, hump, w105, paved, incs in HAZARDS:
        closed = "Y" if cid == "SYN0006F" else "N"
        position = "3" if cid == "SYN0007G" else "1"
        inv_rows.append([cid, lat, lon, "KS", "SEDGWICK", "WICHITA", street, "", "SYNTHETIC RR",
                         position, "3", closed, hump, w105, paved, "8" if paved == "N" else "4",
                         "7", "12", "40", "1", "2400", "15"] + TURN_STOP.get(cid, [""] * len(TURN_STOP_COLS)))
        for year, user, pos, k, i in incs:
            inc_rows.append([cid, f"{year}-06-15", year, user, pos, k, i])

    # Ordinary crossings along six east-west rail lines. The order of the rng
    # calls matters: moving one changes every number drawn after it.
    n = 8
    for line in range(6):
        lat0 = 37.55 + line * 0.05
        for j in range(40):
            lat = lat0 + rng.uniform(-0.01, 0.01)
            lon = -97.55 + j * 0.0125
            cid = f"SYN{100 + line * 40 + j:04d}{chr(65 + j % 26)}"
            wd = rng.choice(["3", "3", "4", "7", "8", "8"])
            inv_rows.append([cid, round(lat, 6), round(lon, 6), "KS", "SEDGWICK", "WICHITA",
                             f"Synthetic Rd {n}", "", "SYNTHETIC RR", "1", rng.choice(["3", "3", "4"]),
                             "N", "N", "0", "Y", "4", wd, rng.randint(1, 30), rng.choice([25, 40, 60]),
                             1, rng.randint(100, 9000), rng.randint(2, 25), "2"] + [""] * (len(TURN_STOP_COLS) - 1))
            n += 1
            if rng.random() < 0.04:
                inc_rows.append([cid, "2015-03-02", 2015, "Automobile", "Moving over crossing", 0, 0])

    with open(os.path.join(HERE, "inventory_SYNTHETIC.csv"), "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(INV_HEADER)
        w.writerows(inv_rows)
    with open(os.path.join(HERE, "incidents_SYNTHETIC.csv"), "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(INC_HEADER)
        w.writerows(inc_rows)
    osm_dir = os.path.join(HERE, "osm_SYNTHETIC")
    os.makedirs(osm_dir, exist_ok=True)
    with open(os.path.join(osm_dir, "37.50_-97.50.json"), "w") as f:
        json.dump(synthetic_osm(), f, indent=1)
    n_structures = write_nbi()
    print(f"{len(inv_rows)} synthetic crossings, {len(inc_rows)} synthetic incidents, "
          f"OSM geometry for 2 crossings, {n_structures} synthetic structures")


if __name__ == "__main__":
    main()
