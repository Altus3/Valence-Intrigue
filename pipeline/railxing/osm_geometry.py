"""Measures the road around each crossing, from OpenStreetMap (OSM) data.

The FRA inventory doesn't say how sharp a nearby turn is, or whether there is
a stop sign past the tracks. We work both out from the map. This module only
does the measuring; osm.py handles downloading and files.

How OSM describes roads
-----------------------
* A *node* is a point. It may have *tags*, such as railway=level_crossing,
  highway=stop or highway=traffic_signals.
* A *way* is a line drawn through a list of nodes, such as one road.
* Two roads meet when they share a node.

So a road network is a graph, and measuring means walking along it:

        side road
            \\
    ---X-----S-------->      X  crossing node
       |<-a->|               S  stop sign at the first intersection
                             a  the storage distance and intersection distance

From each crossing node we walk along the road in both directions until the
first intersection, noting any stop on the way. Then we look at the angles of
the roads that leave that intersection.

Vocabulary used below
---------------------
* leg:    one way out of a node. The middle of a road has 2 legs, a T-junction
          3 and a crossroads 4. Three or more makes it an intersection.
* step:   direction of travel along a way's node list, +1 forward or -1 back.
* degree: a node's number of legs (the usual graph theory word).

All distances are meters.
"""

from dataclasses import dataclass
from typing import NamedTuple, Optional

from .config import OSM_REF_TAGS, OSM_SIBLING_M, OSM_WALK_M
from .geo import angle_between, bearing, haversine

# Values of the "highway" tag that a semi can drive on. (In OSM "highway"
# means any road or path, so footpaths have the tag too.)
DRIVABLE = {
    "motorway", "motorway_link", "trunk", "trunk_link", "primary", "primary_link",
    "secondary", "secondary_link", "tertiary", "tertiary_link", "unclassified",
    "residential", "living_street", "service", "road",
}
# Service roads to ignore. A driveway beside a crossing is not a turn that a
# through truck makes, so it shouldn't count as an intersection.
MINOR_SERVICE = {"driveway", "parking_aisle", "drive-through", "emergency_access"}

# The crossing node is on the track's centerline. This is half the distance
# between the rails, so subtracting it measures from the rail itself.
HALF_GAUGE_M = 0.75
# A traffic signal is usually mapped at the middle of the intersection. Trucks
# stop at the stop line, which is typically about this far before it.
SIGNAL_SETBACK_M = 8.0

INTERSECTION_LEGS = 3
# Two roads leaving an intersection less than this many degrees apart are
# really one road drawn twice, not a turn.
SAME_ROAD_DEG = 20
# Anything straighter than this is just carrying on, not a turn.
STRAIGHT_ON_DEG = 160
# Safety stop, so malformed map data can't loop forever.
MAX_WALK_STEPS = 10000


# ------------------------------------------------------- understanding tags

def is_drivable(tags):
    """True if a semi might use this way."""
    kind = tags.get("highway")
    if kind not in DRIVABLE:
        return False
    if kind == "service":
        if tags.get("service") in MINOR_SERVICE or tags.get("access") in ("no", "private"):
            return False
    return True


def oneway_dir(tags):
    """Which way traffic may flow: +1 forward only, -1 backward only, 0 both."""
    oneway = tags.get("oneway", "")
    if oneway in ("yes", "true", "1"):
        return 1
    if oneway == "-1":
        return -1
    # Roundabouts and motorways are one-way unless tagged otherwise.
    if oneway != "no":
        if tags.get("junction") in ("roundabout", "circular"):
            return 1
        if tags.get("highway") in ("motorway", "motorway_link"):
            return 1
    return 0


def stop_kind(tags):
    """"signal" or "stop" if traffic must stop at this node, otherwise None.

    A pedestrian crossing with lights counts as a signal, because a truck
    waiting at one is just as stuck.
    """
    kind = tags.get("highway")
    if kind == "traffic_signals":
        return "signal"
    if kind == "crossing" and tags.get("crossing") == "traffic_signals":
        return "signal"
    if kind == "stop":
        return "stop"
    return None


def stop_applies(tags, step):
    """Does this sign or signal face traffic traveling in direction `step`?

    Mappers can say which direction it is for. When they haven't, we assume
    it applies to us, which is the cautious reading.
    """
    direction = (
        tags.get("direction") or tags.get("traffic_signals:direction") or tags.get("stop:direction") or ""
    )
    if direction == "forward":
        return step == 1
    if direction == "backward":
        return step == -1
    return True


def crossing_ref(tags):
    """The official USDOT crossing number, if a mapper recorded it. Else ""."""
    for tag in OSM_REF_TAGS:
        value = (tags.get(tag) or "").strip()
        if value:
            return value.replace("-", "").replace(" ", "").upper()
    return ""


# --------------------------------------------------------- the road network

class Leg(NamedTuple):
    """One way out of a node: which way, our position in it, and which direction."""

    way_id: int
    index: int
    step: int


class Graph:
    """The road network in one download, arranged for walking along."""

    def __init__(self, elements):
        """elements is the "elements" list of an Overpass API response."""
        self.coords = {}      # node id -> (lat, lon)
        self.tags = {}        # node id -> tags, only for nodes that have some
        self.ways = {}        # way id  -> {"nodes": [node ids], "tags": {...}}
        self.node_ways = {}   # node id -> [(way id, position in that way)]

        # Nodes first, because ways refer to them.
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
        for way_id, way in self.ways.items():
            for i, n in enumerate(way["nodes"]):
                self.node_ways.setdefault(n, []).append((way_id, i))

    def crossings(self):
        """Every node where a drivable road crosses a railroad."""
        return [
            n for n, tags in self.tags.items()
            if tags.get("railway") == "level_crossing" and n in self.node_ways
        ]

    def legs(self, node):
        """Every Leg leaving a node."""
        out = []
        for way_id, i in self.node_ways.get(node, []):
            if i > 0:
                out.append(Leg(way_id, i, -1))
            if i < len(self.ways[way_id]["nodes"]) - 1:
                out.append(Leg(way_id, i, 1))
        return out

    def degree(self, node):
        """How many legs a node has."""
        return len(self.legs(node))

    def is_intersection(self, node):
        return self.degree(node) >= INTERSECTION_LEGS

    def leg_bearing(self, node, leg, look_m=15.0):
        """Compass direction in which a leg leaves a node.

        We aim at a point about look_m along the road rather than the very
        next node, which may be a tiny kink that points the wrong way.
        """
        nodes = self.ways[leg.way_id]["nodes"]
        origin = self.coords[node]
        j, far = leg.index, None
        while 0 <= j + leg.step < len(nodes):
            j += leg.step
            far = self.coords[nodes[j]]
            if haversine(origin, far) >= look_m:
                break
        return bearing(origin, far)

    def continuation(self, node, from_way):
        """Where a road carries on when its way ends at this node.

        One street is often drawn as several ways end to end. If exactly one
        other way touches this node, it is the same road. Otherwise None.
        """
        if self.degree(node) != 2:
            return None
        return next((leg for leg in self.legs(node) if leg.way_id != from_way), None)


# ---------------------------------------------------- measuring one crossing

@dataclass
class Walk:
    """What we found by following the road one way from a crossing."""

    travel: bool                          # may traffic drive in this direction?
    storage: Optional[float] = None       # far rail to the first stop
    kind: Optional[str] = None            # "signal" or "stop"
    ix: Optional[float] = None            # crossing to the first intersection
    ix_node: Optional[int] = None         # that intersection's node
    back_bearing: Optional[float] = None  # direction from it back to the crossing
    back_leg: Optional[Leg] = None        # the leg we arrived on


def walk(g, start, leg, max_m=OSM_WALK_M):
    """Follow a road away from a crossing to the first intersection.

    Gives up after max_m, or where the road ends.
    """
    way_id, j, step = leg
    way = g.ways[way_id]
    found = Walk(travel=oneway_dir(way["tags"]) in (0, step))
    prev = start
    dist = 0.0
    last_rail = 0.0  # distance to the last track we passed

    for _ in range(MAX_WALK_STEPS):
        # At the end of this way, move on to the next piece of the same road.
        if not 0 <= j + step < len(way["nodes"]):
            following = g.continuation(prev, way_id)
            if following is None:
                break
            way_id, j, step = following
            way = g.ways[way_id]
            if oneway_dir(way["tags"]) not in (0, step):
                found.travel = False
            continue

        j += step
        node = way["nodes"][j]
        dist += haversine(g.coords[prev], g.coords[node])
        if dist > max_m:
            break
        tags = g.tags.get(node, {})

        # Another track of the same crossing. What matters is the room past
        # the *last* track, so start measuring again from here.
        if tags.get("railway") == "level_crossing" and dist - last_rail <= OSM_SIBLING_M:
            last_rail = dist

        kind = stop_kind(tags)
        if kind and found.storage is None and stop_applies(tags, step):
            setback = SIGNAL_SETBACK_M if kind == "signal" and g.is_intersection(node) else 0.0
            found.storage = max(0.0, dist - last_rail - HALF_GAUGE_M - setback)
            found.kind = kind

        if g.is_intersection(node):
            found.ix = dist
            found.ix_node = node
            found.back_bearing = bearing(g.coords[node], g.coords[prev])
            found.back_leg = Leg(way_id, j, -step)
            break
        prev = node
    return found


def turn_angle(g, found):
    """The sharpest turn available at the intersection a walk ended at.

    This is the angle between the road back to the crossing and the closest
    other road: 90 is a square corner, 45 is very tight, 180 is straight on.
    None if no other road leaves the intersection.
    """
    angles = [
        angle_between(found.back_bearing, g.leg_bearing(found.ix_node, leg))
        for leg in g.legs(found.ix_node)
        if leg != found.back_leg
    ]
    return min((a for a in angles if a >= SAME_ROAD_DEG), default=None)


@dataclass
class Measurement:
    """The worst values found in any direction from a crossing. None if not found."""

    ix: Optional[float] = None       # nearest intersection
    angle: Optional[float] = None    # sharpest turn at an intersection
    storage: Optional[float] = None  # least room past the tracks before a stop
    kind: Optional[str] = None       # what that stop is


def _is_less(value, current):
    """True if value is known and smaller than the best so far."""
    return value is not None and (current is None or value < current)


def analyze_crossing(g, node):
    """Measure in every direction from a crossing node and keep the worst."""
    out = Measurement()
    for leg in g.legs(node):
        found = walk(g, node, leg)

        if found.ix is not None:
            angle = turn_angle(g, found)
            if angle is not None:
                if _is_less(found.ix, out.ix):
                    out.ix = found.ix
                if angle < STRAIGHT_ON_DEG and _is_less(angle, out.angle):
                    out.angle = angle

        # A stop only matters to trucks that can drive toward it.
        if found.travel and _is_less(found.storage, out.storage):
            out.storage, out.kind = found.storage, found.kind

    if g.is_intersection(node):  # the tracks run right through an intersection
        out.ix = 0.0
    return out


# --------------------------------------------------- measuring a whole area

def group_crossings(g, nodes):
    """Group the crossing nodes that belong to one crossing.

    A road over three tracks has three crossing nodes in OSM, but a driver
    sees one crossing. Nodes within OSM_SIBLING_M along the same way are
    grouped.

    This is the "union-find" technique. Every node starts as its own group,
    pointing at itself. Joining two groups makes one group's root point at the
    other's. find() follows the pointers to a node's root, and nodes with the
    same root are in the same group.
    """
    parent = {n: n for n in nodes}

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]  # shorten the chain for next time
            x = parent[x]
        return x

    for n in nodes:
        for leg in g.legs(n):
            way_nodes = g.ways[leg.way_id]["nodes"]
            dist, j = 0.0, leg.index
            while 0 <= j + leg.step < len(way_nodes):
                dist += haversine(g.coords[way_nodes[j]], g.coords[way_nodes[j + leg.step]])
                j += leg.step
                if dist > OSM_SIBLING_M:
                    break
                if way_nodes[j] in parent:
                    parent[find(way_nodes[j])] = find(n)

    groups = {}
    for n in nodes:
        groups.setdefault(find(n), []).append(n)
    return list(groups.values())


def analyze(elements):
    """Measure every crossing in one Overpass response. One dict per crossing."""
    g = Graph(elements)
    return [_crossing_row(g, group) for group in group_crossings(g, g.crossings())]


def _crossing_row(g, group):
    """Combine the nodes of one crossing into a row for the output CSV."""
    row = {
        "osm_ids": " ".join(str(n) for n in sorted(group)),
        "lat": round(sum(g.coords[n][0] for n in group) / len(group), 7),
        "lon": round(sum(g.coords[n][1] for n in group) / len(group), 7),
        "ref": next(filter(None, (crossing_ref(g.tags[n]) for n in group)), ""),
        "ix_m": None,        # nearest intersection
        "angle": None,       # sharpest turn there, degrees
        "storage_m": None,   # room past the tracks before a stop
        "stop_kind": "",     # "signal" or "stop"
    }
    for n in group:
        m = analyze_crossing(g, n)
        if _is_less(m.ix, row["ix_m"]):
            row["ix_m"] = round(m.ix, 1)
        if _is_less(m.angle, row["angle"]):
            row["angle"] = round(m.angle)
        if _is_less(m.storage, row["storage_m"]):
            row["storage_m"] = round(m.storage, 1)
            row["stop_kind"] = m.kind
    return row
