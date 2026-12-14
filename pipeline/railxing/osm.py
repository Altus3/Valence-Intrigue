"""Road geometry around each crossing, from OpenStreetMap.

The FRA inventory says whether a crossing has an intersecting road within
500 feet and, at signalized intersections, roughly how far away it is. It does
not record the angle of the turn, or stop signs past the tracks. OSM does:

* the road through each `railway=level_crossing` node, so we can walk along
  it to the first intersection and measure the turn a truck makes there;
* `highway=traffic_signals` and `highway=stop` nodes, so we can measure how
  much room a truck has between the far rail and the place it must stop.

Two steps, both standard library only:

    python -m railxing.osm fetch --inventory raw/inventory.csv --dest raw/osm
    python -m railxing.osm analyze --src raw/osm --out raw/osm_geometry.csv

`fetch` downloads Overpass JSON in tiles that contain open crossings and
skips tiles it already has, so it can be stopped and resumed. `analyze`
writes one row per crossing (multi-track crossings mapped as several OSM
nodes are merged), which `railxing.build --osm` joins to the FRA records.

All distances here are meters.
"""

import argparse
import csv
import json
import math
import os
import sys
import time
import urllib.parse
import urllib.request

from .config import (
    OSM_REF_TAGS, OSM_SEARCH_M, OSM_SIBLING_M, OSM_TILE_DEG, OSM_WALK_M, OVERPASS_URL,
)

R = 6371008.8

# Roads a semi can drive. Driveways, parking aisles and paths are left out:
# a driveway next to a crossing is not the turn a through truck makes.
DRIVABLE = {
    "motorway", "motorway_link", "trunk", "trunk_link", "primary", "primary_link",
    "secondary", "secondary_link", "tertiary", "tertiary_link", "unclassified",
    "residential", "living_street", "service", "road",
}
MINOR_SERVICE = {"driveway", "parking_aisle", "drive-through", "emergency_access"}

# Half the track gauge: the OSM crossing node sits on the track centerline.
HALF_GAUGE_M = 0.75
# A traffic signal is usually mapped on the intersection's center node; the
# stop line is typically this far before it.
SIGNAL_SETBACK_M = 8.0


def haversine(a, b):
    la1, lo1, la2, lo2 = map(math.radians, (a[0], a[1], b[0], b[1]))
    s = math.sin((la2 - la1) / 2) ** 2 + math.cos(la1) * math.cos(la2) * math.sin((lo2 - lo1) / 2) ** 2
    return 2 * R * math.asin(min(1.0, math.sqrt(s)))


def bearing(a, b):
    """Initial bearing from a to b, degrees 0..360."""
    la1, lo1, la2, lo2 = map(math.radians, (a[0], a[1], b[0], b[1]))
    y = math.sin(lo2 - lo1) * math.cos(la2)
    x = math.cos(la1) * math.sin(la2) - math.sin(la1) * math.cos(la2) * math.cos(lo2 - lo1)
    return (math.degrees(math.atan2(y, x)) + 360) % 360


def angle_between(b1, b2):
    """Smallest angle between two bearings, 0..180."""
    d = abs(b1 - b2) % 360
    return 360 - d if d > 180 else d


def is_drivable(tags):
    hw = tags.get("highway")
    if hw not in DRIVABLE:
        return False
    if hw == "service" and tags.get("service") in MINOR_SERVICE:
        return False
    if tags.get("access") in ("no", "private") and hw == "service":
        return False
    return True


def oneway_dir(tags):
    """+1 forward only, -1 backward only, 0 both ways."""
    v = tags.get("oneway", "")
    if v in ("yes", "true", "1"):
        return 1
    if v == "-1":
        return -1
    if tags.get("junction") in ("roundabout", "circular") and v != "no":
        return 1
    if tags.get("highway") in ("motorway", "motorway_link") and v != "no":
        return 1
    return 0


class Graph:
    """Nodes, drivable ways, and which ways touch each node."""

    def __init__(self, elements):
        self.coords = {}
        self.tags = {}
        self.ways = {}
        for e in elements:
            if e.get("type") == "node":
                self.coords[e["id"]] = (e["lat"], e["lon"])
                if e.get("tags"):
                    self.tags[e["id"]] = e["tags"]
        for e in elements:
            if e.get("type") == "way" and is_drivable(e.get("tags", {})):
                nodes = [n for n in e.get("nodes", []) if n in self.coords]
                if len(nodes) >= 2:
                    self.ways[e["id"]] = {"nodes": nodes, "tags": e.get("tags", {})}
        self.node_ways = {}
        for wid, w in self.ways.items():
            for i, n in enumerate(w["nodes"]):
                self.node_ways.setdefault(n, []).append((wid, i))

    def degree(self, n):
        """Number of road legs leaving node n."""
        legs = 0
        for wid, i in self.node_ways.get(n, []):
            nodes = self.ways[wid]["nodes"]
            if i > 0:
                legs += 1
            if i < len(nodes) - 1:
                legs += 1
        return legs

    def legs(self, n):
        """(way id, index, step) for each road leg leaving node n."""
        out = []
        for wid, i in self.node_ways.get(n, []):
            nodes = self.ways[wid]["nodes"]
            if i > 0:
                out.append((wid, i, -1))
            if i < len(nodes) - 1:
                out.append((wid, i, 1))
        return out

    def leg_bearing(self, n, wid, i, step, look_m=15.0):
        """Bearing of a leg leaving node n, measured to a point about look_m along it."""
        nodes = self.ways[wid]["nodes"]
        origin = self.coords[n]
        j, far = i, None
        while 0 <= j + step < len(nodes):
            j += step
            far = self.coords[nodes[j]]
            if haversine(origin, far) >= look_m:
                break
        return bearing(origin, far)

    def crossings(self):
        return [n for n, t in self.tags.items() if t.get("railway") == "level_crossing" and n in self.node_ways]


def stop_applies(tags, step):
    """Does a stop/signal node apply to traffic moving along the way in `step`?"""
    d = tags.get("direction") or tags.get("traffic_signals:direction") or tags.get("stop:direction") or ""
    if d == "forward":
        return step == 1
    if d == "backward":
        return step == -1
    return True  # untagged: assume it applies (the cautious reading)


def stop_kind(tags):
    """'signal' or 'stop' for a node where traffic must stop, else None.

    Signalized pedestrian crossings count as signals: a truck stopped for one
    is just as stuck.
    """
    hw = tags.get("highway")
    if hw == "traffic_signals":
        return "signal"
    if hw == "crossing" and tags.get("crossing") == "traffic_signals":
        return "signal"
    if hw == "stop":
        return "stop"
    return None


def walk(g, start, wid, i, step, max_m=OSM_WALK_M):
    """Follow one road leg away from a crossing node.

    Stops at the first intersection (a node with 3+ legs) or after max_m.
    Returns a dict:
        travel:   True if traffic may drive this way (one-way roads)
        storage:  meters from the far rail to the first signal/stop line
                  that applies in this direction, or None
        kind:     "signal" or "stop"
        ix:       meters from the crossing to the intersection, or None
        ix_node:  the intersection node id
        approach: bearing arriving at the intersection (reversed: pointing
                  back toward the crossing), for the turn angle
    """
    w = g.ways[wid]
    ow = oneway_dir(w["tags"])
    travel = ow == 0 or ow == step
    nodes = w["nodes"]
    dist = 0.0
    rail_at = 0.0       # distance of the last crossing node passed (far track)
    prev = start
    j = i
    res = {"travel": travel, "storage": None, "kind": None, "ix": None, "ix_node": None, "approach": None}
    for _ in range(10000):  # guard against malformed loops in the data
        if not (0 <= j + step < len(nodes)):
            # End of this way: continue onto a way that carries on, if only one does.
            nxt = _continue(g, prev, wid)
            if not nxt:
                break
            wid, j, step = nxt
            w = g.ways[wid]
            nodes = w["nodes"]
            ow = oneway_dir(w["tags"])
            if ow and ow != step:
                res["travel"] = False
            continue
        j += step
        n = nodes[j]
        dist += haversine(g.coords[prev], g.coords[n])
        if dist > max_m:
            break
        tags = g.tags.get(n, {})
        if tags.get("railway") == "level_crossing" and dist - rail_at <= OSM_SIBLING_M:
            rail_at = dist  # another track of the same crossing
        kind = stop_kind(tags)
        if kind and res["storage"] is None and stop_applies(tags, step):
            at_ix = g.degree(n) >= 3
            setback = SIGNAL_SETBACK_M if kind == "signal" and at_ix else 0.0
            res["storage"] = max(0.0, dist - rail_at - HALF_GAUGE_M - setback)
            res["kind"] = kind
        if g.degree(n) >= 3:
            res["ix"] = dist
            res["ix_node"] = n
            res["approach"] = bearing(g.coords[n], g.coords[prev])
            res["ix_leg"] = (wid, j, -step)
            break
        prev = n
    return res


def _continue(g, node, from_wid):
    """At a node where a way ends, the single other way that continues the road."""
    if g.degree(node) != 2:
        return None
    for wid, i, step in g.legs(node):
        if wid != from_wid:
            return wid, i, step
    return None


def turn_angle(g, ix_node, approach, arrived_leg):
    """Sharpest turn a truck coming from the crossing makes at the intersection.

    Returns the interior angle in degrees between the road back to the
    crossing and the tightest other leg: 90 is a square corner, 45 a sharp
    hairpin-like turn, 180 straight on. None if there are no other legs.
    """
    best = None
    for wid, i, step in g.legs(ix_node):
        if (wid, i, step) == arrived_leg:
            continue
        b = g.leg_bearing(ix_node, wid, i, step)
        a = angle_between(approach, b)
        if a < 20:
            continue  # the same road doubled back on itself (mapping artifact)
        if best is None or a < best:
            best = a
    return best


def analyze_crossing(g, n):
    out = {"ix": None, "angle": None, "storage": None, "kind": None}
    for wid, i, step in g.legs(n):
        r = walk(g, n, wid, i, step)
        if r["ix"] is not None:
            a = turn_angle(g, r["ix_node"], r["approach"], r["ix_leg"])
            if a is not None:
                # Turns near a crossing matter only when the turn is a real one.
                if out["ix"] is None or r["ix"] < out["ix"]:
                    out["ix"] = r["ix"]
                if a < 160 and (out["angle"] is None or a < out["angle"]):
                    out["angle"] = a
        if r["travel"] and r["storage"] is not None:
            if out["storage"] is None or r["storage"] < out["storage"]:
                out["storage"], out["kind"] = r["storage"], r["kind"]
    if g.degree(n) >= 3:  # crossing node is itself an intersection
        out["ix"] = 0.0
    return out


def crossing_ref(tags):
    for t in OSM_REF_TAGS:
        v = (tags.get(t) or "").strip()
        if v:
            return v.replace("-", "").replace(" ", "").upper()
    return ""


def group_crossings(g, nodes):
    """Merge crossing nodes of one road crossing several tracks."""
    parent = {n: n for n in nodes}

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    node_set = set(nodes)
    for n in nodes:
        for wid, i, step in g.legs(n):
            ns = g.ways[wid]["nodes"]
            d, j = 0.0, i
            while 0 <= j + step < len(ns):
                d += haversine(g.coords[ns[j]], g.coords[ns[j + step]])
                j += step
                if d > OSM_SIBLING_M:
                    break
                if ns[j] in node_set:
                    parent[find(ns[j])] = find(n)
    groups = {}
    for n in nodes:
        groups.setdefault(find(n), []).append(n)
    return list(groups.values())


def analyze(elements):
    """Overpass elements -> list of per-crossing geometry rows."""
    g = Graph(elements)
    rows = []
    for group in group_crossings(g, g.crossings()):
        res = [analyze_crossing(g, n) for n in group]
        lat = sum(g.coords[n][0] for n in group) / len(group)
        lon = sum(g.coords[n][1] for n in group) / len(group)
        ref = next((crossing_ref(g.tags[n]) for n in group if crossing_ref(g.tags[n])), "")
        row = {"osm_ids": " ".join(str(n) for n in sorted(group)), "lat": round(lat, 7),
               "lon": round(lon, 7), "ref": ref, "ix_m": None, "angle": None,
               "storage_m": None, "stop_kind": ""}
        for r in res:
            if r["ix"] is not None and (row["ix_m"] is None or r["ix"] < row["ix_m"]):
                row["ix_m"] = round(r["ix"], 1)
            if r["angle"] is not None and (row["angle"] is None or r["angle"] < row["angle"]):
                row["angle"] = round(r["angle"])
            if r["storage"] is not None and (row["storage_m"] is None or r["storage"] < row["storage_m"]):
                row["storage_m"] = round(r["storage"], 1)
                row["stop_kind"] = r["kind"]
        rows.append(row)
    return rows


FIELDS = ["osm_ids", "lat", "lon", "ref", "ix_m", "angle", "storage_m", "stop_kind"]


def write_rows(rows, path):
    with open(path, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=FIELDS)
        w.writeheader()
        for r in rows:
            w.writerow({k: "" if r.get(k) is None else r[k] for k in FIELDS})


def read_rows(path):
    def num(v):
        return float(v) if v not in ("", None) else None

    out = []
    with open(path, newline="") as f:
        for r in csv.DictReader(f):
            out.append({
                "lat": float(r["lat"]), "lon": float(r["lon"]), "ref": r.get("ref", ""),
                "ix_m": num(r.get("ix_m")), "angle": num(r.get("angle")),
                "storage_m": num(r.get("storage_m")), "stop_kind": r.get("stop_kind", ""),
            })
    return out


class Index:
    """Nearest-crossing lookup over analyzed OSM rows."""

    CELL = 0.005  # degrees, ~500 m

    def __init__(self, rows):
        self.by_ref = {r["ref"]: r for r in rows if r.get("ref")}
        self.grid = {}
        for r in rows:
            self.grid.setdefault(self._key(r["lat"], r["lon"]), []).append(r)

    def _key(self, lat, lon):
        return (math.floor(lat / self.CELL), math.floor(lon / self.CELL))

    def match(self, crossing_id, lat, lon, radius_m):
        if crossing_id and crossing_id in self.by_ref:
            return self.by_ref[crossing_id]
        ky, kx = self._key(lat, lon)
        best, best_d = None, radius_m
        for y in (ky - 1, ky, ky + 1):
            for x in (kx - 1, kx, kx + 1):
                for r in self.grid.get((y, x), ()):
                    if r.get("ref") and r["ref"] != crossing_id:
                        continue  # tagged as a different FRA crossing
                    d = haversine((lat, lon), (r["lat"], r["lon"]))
                    if d <= best_d:
                        best, best_d = r, d
        return best


# ---------------------------------------------------------------- fetch

def overpass_query(south, west, north, east, search_m=OSM_SEARCH_M):
    hw = "|".join(sorted(DRIVABLE))
    bbox = f"{south},{west},{north},{east}"
    return (
        "[out:json][timeout:600][maxsize:1073741824];\n"
        f'node["railway"="level_crossing"]({bbox})->.x;\n'
        f'way(around.x:{search_m})["highway"~"^({hw})$"]->.roads;\n'
        "node(w.roads)->.rn;\n"
        "(.roads; .rn; .x;);\n"
        "out body qt;\n"
    )


def tiles_for_inventory(path, deg=OSM_TILE_DEG):
    from .build import inventory_record, open_csv
    from .columns import Row, resolve
    from .config import INVENTORY_COLUMNS

    f, reader = open_csv(path)
    cols = resolve(reader.fieldnames or [], INVENTORY_COLUMNS)
    keys = set()
    with f:
        for raw in reader:
            a = inventory_record(Row(raw, cols))
            if a:
                keys.add((math.floor(a["lat"] / deg) * deg, math.floor(a["lon"] / deg) * deg))
    return sorted(keys)


def fetch(inventory, dest, url=OVERPASS_URL, deg=OSM_TILE_DEG, pause=5.0, log=print):
    os.makedirs(dest, exist_ok=True)
    tiles = tiles_for_inventory(inventory, deg)
    log(f"{len(tiles)} tiles of {deg} degrees contain open crossings")
    for n, (lat, lon) in enumerate(tiles, 1):
        path = os.path.join(dest, f"{lat:.2f}_{lon:.2f}.json")
        if os.path.exists(path):
            continue
        q = overpass_query(lat, lon, lat + deg, lon + deg)
        body = urllib.parse.urlencode({"data": q}).encode()
        req = urllib.request.Request(url, data=body, headers={"User-Agent": "railxing-pipeline"})
        for attempt in range(4):
            try:
                with urllib.request.urlopen(req, timeout=900) as resp:
                    data = resp.read()
                json.loads(data)  # refuse to save a truncated or error response
                break
            except Exception as e:  # noqa: BLE001 - network errors vary
                wait = pause * 2 ** (attempt + 1)
                log(f"tile {lat},{lon}: {e}; retry in {wait:.0f}s")
                time.sleep(wait)
        else:
            log(f"tile {lat},{lon}: giving up; rerun fetch later to fill it in")
            continue
        tmp = path + ".part"
        with open(tmp, "wb") as fh:
            fh.write(data)
        os.replace(tmp, path)
        log(f"[{n}/{len(tiles)}] {path}")
        time.sleep(pause)


def analyze_dir(src, out, log=print):
    rows, seen = [], set()
    for name in sorted(os.listdir(src)):
        if not name.endswith(".json"):
            continue
        with open(os.path.join(src, name)) as f:
            elements = json.load(f).get("elements", [])
        for r in analyze(elements):
            # A crossing on a tile edge appears in both tiles' queries.
            if r["osm_ids"] in seen:
                continue
            seen.add(r["osm_ids"])
            rows.append(r)
    write_rows(rows, out)
    log(f"{len(rows)} OSM crossings analyzed -> {out}")
    return rows


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    f = sub.add_parser("fetch", help="Download OSM road geometry around crossings from Overpass")
    f.add_argument("--inventory", required=True)
    f.add_argument("--dest", default=os.path.join("raw", "osm"))
    f.add_argument("--url", default=OVERPASS_URL, help="Overpass API endpoint (self-host for national runs)")
    f.add_argument("--tile-deg", type=float, default=OSM_TILE_DEG)
    f.add_argument("--pause", type=float, default=5.0, help="Seconds between requests")
    a_ = sub.add_parser("analyze", help="Measure turns and stop distances from downloaded tiles")
    a_.add_argument("--src", default=os.path.join("raw", "osm"))
    a_.add_argument("--out", default=os.path.join("raw", "osm_geometry.csv"))
    a = p.parse_args(argv)

    def log(*parts):
        print(*parts, file=sys.stderr)

    if a.cmd == "fetch":
        fetch(a.inventory, a.dest, a.url, a.tile_deg, a.pause, log)
    else:
        analyze_dir(a.src, a.out, log)


if __name__ == "__main__":
    main()
