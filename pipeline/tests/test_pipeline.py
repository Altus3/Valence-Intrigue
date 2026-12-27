"""Tests for the data pipeline.

    cd pipeline && python3 -m unittest discover -s tests

Most tests check one small function on made-up input. BuildSample, near the
end, runs the whole build on the sample data and checks what comes out.

These also work as examples. To see what a function does with a given input,
find its test. When you change a scoring weight, expect some of these to fail:
update the expected numbers once you are sure the change is what you want.
"""

import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from railxing import codes, osm, osm_geometry, structures  # noqa: E402
from railxing.build import build  # noqa: E402
from railxing.columns import resolve  # noqa: E402
from railxing.config import INVENTORY_COLUMNS  # noqa: E402
from railxing.scoring import (  # noqa: E402
    FT_PER_M, IncidentSummary, add_incident, combine, score_crossing, storage_score, turn_score,
)

SAMPLE = os.path.join(os.path.dirname(__file__), "..", "sample")

# An ordinary paved crossing with nothing wrong. Tests add one thing to it at a
# time, like this: {**BASE, "hump": True}
BASE = {"hump": False, "low_clearance_signs": 0, "paved": True, "unconsolidated": False}


def incidents(*rows, year=2026):
    """Build a collision history from (year, vehicle, position, killed, injured) rows."""
    s = IncidentSummary()
    for y, user, pos, k, i in rows:
        add_incident(s, year=y, user=user, position=pos, killed=k, injured=i, current_year=year)
    return s


class Codes(unittest.TestCase):
    """The same fact, spelled different ways, must decode to the same value."""

    def test_highway_user(self):
        self.assertEqual(codes.highway_user("C"), "C")
        self.assertEqual(codes.highway_user("Truck-trailer"), "C")
        self.assertEqual(codes.highway_user("TRUCK-TRAILER"), "C")
        self.assertEqual(codes.highway_user("Pick-up truck"), "D")
        self.assertEqual(codes.highway_user("Truck"), "B")
        self.assertEqual(codes.highway_user("School Bus"), "G")
        self.assertEqual(codes.highway_user(""), "")

    def test_position(self):
        self.assertEqual(codes.user_position("1"), 1)
        self.assertEqual(codes.user_position("Stalled or stuck on crossing"), 1)
        self.assertEqual(codes.user_position("Moving over crossing"), 3)
        self.assertEqual(codes.user_position(""), 0)

    def test_grade_and_closed(self):
        self.assertTrue(codes.is_at_grade("1"))
        self.assertTrue(codes.is_at_grade("At Grade"))
        self.assertFalse(codes.is_at_grade("2"))
        self.assertFalse(codes.is_at_grade("RR Over"))
        self.assertTrue(codes.is_closed("Y"))
        self.assertTrue(codes.is_closed("", "Closed Crossing"))
        self.assertFalse(codes.is_closed("N"))

    def test_counts(self):
        self.assertEqual(codes.parse_count("2"), 2)
        self.assertEqual(codes.parse_count("Yes"), 1)
        self.assertEqual(codes.parse_count(""), 0)

    def test_year(self):
        self.assertEqual(codes.parse_year("2019", ""), 2019)
        self.assertEqual(codes.parse_year("", "06/15/2019 12:00"), 2019)
        self.assertEqual(codes.parse_year("98", ""), 1998)
        self.assertEqual(codes.parse_year("05", ""), 2005)


class Columns(unittest.TestCase):
    def test_resolve_ignores_case_and_punctuation(self):
        cols = resolve(["Crossing ID", "LATITUDE", "longitude", "Hump Crossing"], INVENTORY_COLUMNS)
        self.assertEqual(cols["crossing_id"], "Crossing ID")
        self.assertEqual(cols["latitude"], "LATITUDE")
        self.assertEqual(cols["hump"], "Hump Crossing")
        self.assertIsNone(cols["aadt"])


class Scoring(unittest.TestCase):
    """Hang-up and strike scores, and how they turn into levels."""

    def test_clean_crossing_is_none(self):
        r = score_crossing(BASE, None)
        self.assertEqual(r["level"], "none")
        self.assertEqual(r["reasons"], [])

    def test_hump_is_high(self):
        r = score_crossing({**BASE, "hump": True}, None)
        self.assertEqual(r["level"], "high")
        self.assertIn("humped", r["reasons"][0])

    def test_sign_alone_is_medium(self):
        r = score_crossing({**BASE, "low_clearance_signs": 1}, None)
        self.assertEqual(r["level"], "medium")

    def test_truck_trailer_hangups_are_high(self):
        inc = incidents((2020, "C", 1, 0, 0), (2023, "C", 1, 0, 0))
        r = score_crossing(BASE, inc)
        self.assertGreaterEqual(r["clearance"], 50)
        self.assertEqual(r["level"], "high")

    def test_car_stuck_is_not_clearance(self):
        inc = incidents((2020, "A", 1, 0, 0))
        r = score_crossing(BASE, inc)
        self.assertEqual(r["clearance"], 0)
        self.assertGreater(r["strike"], 0)

    def test_recency(self):
        recent = score_crossing(BASE, incidents((2024, "A", 3, 0, 0)))
        old = score_crossing(BASE, incidents((1995, "A", 3, 0, 0)))
        self.assertGreater(recent["strike"], old["strike"])

    def test_fatal_strikes_raise_score(self):
        plain = score_crossing(BASE, incidents((2024, "A", 3, 0, 0)))
        fatal = score_crossing(BASE, incidents((2024, "A", 3, 1, 0)))
        self.assertGreater(fatal["strike"], plain["strike"])

    def test_scores_are_capped(self):
        inc = incidents(*[(2024, "C", 1, 1, 0)] * 20)
        r = score_crossing({**BASE, "hump": True, "low_clearance_signs": 3, "paved": False}, inc)
        self.assertEqual(r["clearance"], 100)
        self.assertEqual(r["strike"], 100)
        self.assertEqual(r["score"], 100)


class TurnAndStorageCodes(unittest.TestCase):
    def test_positive_float(self):
        self.assertEqual(codes.positive_float("60"), 60.0)
        self.assertIsNone(codes.positive_float("0"))
        self.assertIsNone(codes.positive_float(""))

    def test_interconnection(self):
        self.assertTrue(codes.is_interconnected_for_signals("2", ""))
        self.assertTrue(codes.is_interconnected_for_signals("For Traffic Signals", ""))
        self.assertFalse(codes.is_interconnected_for_signals("1", ""))
        self.assertFalse(codes.is_interconnected_for_signals("3", ""))  # warning signs only
        self.assertTrue(codes.is_interconnected_for_signals("", "2"))   # advance preemption
        self.assertFalse(codes.is_interconnected_for_signals("", ""))


class TightTurn(unittest.TestCase):
    """The "turn at crossing" score."""

    def test_no_intersection_no_score(self):
        self.assertEqual(turn_score(BASE), (0, []))

    def test_fra_distance_tiers(self):
        self.assertEqual(turn_score({**BASE, "fra_ix_ft": 40})[0], 50)
        self.assertEqual(turn_score({**BASE, "fra_ix_ft": 90})[0], 35)
        # 101-150 ft counts only when measured along the road on OSM
        self.assertEqual(turn_score({**BASE, "fra_ix_ft": 140})[0], 0)
        self.assertEqual(turn_score({**BASE, "osm_ix_m": 140 / FT_PER_M})[0], 15)

    def test_sharp_turn_and_gates_add(self):
        s, reasons = turn_score({**BASE, "osm_ix_m": 20, "osm_turn_deg": 50, "gates": 2})
        self.assertEqual(s, 35 + 20 + 10)
        self.assertTrue(any("Sharp turn" in r for r in reasons))

    def test_square_turn_is_not_sharp(self):
        self.assertEqual(turn_score({**BASE, "osm_ix_m": 20, "osm_turn_deg": 90})[0], 35)

    def test_passive_crossing_halved(self):
        s, reasons = turn_score({**BASE, "fra_ix_ft": 40, "active": False})
        self.assertEqual(s, 25)
        self.assertTrue(any("only signs" in r for r in reasons))

    def test_closest_source_wins(self):
        s, reasons = turn_score({**BASE, "fra_ix_ft": 300, "osm_ix_m": 10})
        self.assertEqual(s, 50)
        self.assertIn("OpenStreetMap", reasons[0])


class StopAfterTracks(unittest.TestCase):
    """The "stop past tracks" score. A semi needs 80 ft (74 ft plus 6 ft of clearance)."""

    def test_tiers(self):
        self.assertEqual(storage_score({**BASE, "fra_storage_ft": 60})[0], 70)   # semi fouls
        self.assertEqual(storage_score({**BASE, "fra_storage_ft": 90})[0], 40)   # one car ahead
        self.assertEqual(storage_score({**BASE, "fra_storage_ft": 120})[0], 15)  # short queue
        self.assertEqual(storage_score({**BASE, "fra_storage_ft": 200})[0], 0)

    def test_osm_stop_sign(self):
        s, reasons = storage_score({**BASE, "osm_storage_m": 15, "osm_stop_kind": "stop"})
        self.assertEqual(s, 70)
        self.assertTrue(reasons[0].startswith("Stop sign 49 ft past the tracks"))

    def test_fra_signal_side_unknown_is_discounted(self):
        s, reasons = storage_score({**BASE, "fra_ix_ft": 50, "nearby_signal": True})
        self.assertEqual(s, 42)
        self.assertIn("either side", reasons[0])
        # no signal there: not a stop-after-tracks hazard
        self.assertEqual(storage_score({**BASE, "fra_ix_ft": 50})[0], 0)

    def test_preemption_credit_for_signals_only(self):
        sig = storage_score({**BASE, "fra_storage_ft": 60, "preempted": True})
        self.assertEqual(sig[0], 55)
        stop = storage_score({**BASE, "osm_storage_m": 15, "osm_stop_kind": "stop", "preempted": True})
        self.assertEqual(stop[0], 70)

    def test_worst_evidence_wins(self):
        s, _ = storage_score({**BASE, "fra_storage_ft": 200, "osm_storage_m": 20, "osm_stop_kind": "signal"})
        self.assertEqual(s, 70)

    def test_levels_and_combination(self):
        r = score_crossing({**BASE, "fra_storage_ft": 60}, None)
        self.assertEqual((r["storage"], r["level"]), (70, "high"))
        self.assertEqual(combine(30, 0, 30, 0), 40)
        self.assertEqual(combine(70, 0, 0, 0), 70)


def _osm(nodes, ways):
    """Draw a tiny road map in the layout Overpass replies with.

    nodes: {id: (meters north, meters east, tags)}, measured from a fixed point
    ways:  [([node ids], tags)]
    """
    import math

    lat0, lon0 = 37.0, -97.0
    els = []
    for nid, (n, e, tags) in nodes.items():
        els.append({"type": "node", "id": nid, "lat": lat0 + n / 111320.0,
                    "lon": lon0 + e / (111320.0 * math.cos(math.radians(lat0))), "tags": tags})
    for i, (ns, tags) in enumerate(ways):
        els.append({"type": "way", "id": 1000 + i, "nodes": ns, "tags": tags})
    return els


XING = {"railway": "level_crossing"}


class OsmGeometry(unittest.TestCase):
    """Measuring roads. In these maps node 2 is the crossing, at (0, 0)."""

    def test_stop_sign_and_sharp_turn(self):
        els = _osm(
            {1: (-100, 0, {}), 2: (0, 0, XING), 3: (20, 0, {"highway": "stop"}), 4: (120, 0, {}),
             5: (-40, 60, {})},
            [([1, 2, 3, 4], {"highway": "tertiary"}), ([3, 5], {"highway": "residential"})],
        )
        [row] = osm.analyze(els)
        self.assertAlmostEqual(row["ix_m"], 20, delta=0.5)
        self.assertAlmostEqual(row["storage_m"], 20 - osm_geometry.HALF_GAUGE_M, delta=0.5)
        self.assertEqual(row["stop_kind"], "stop")
        self.assertLess(row["angle"], 70)

    def test_signal_setback_at_intersection(self):
        els = _osm(
            {1: (-100, 0, {}), 2: (0, 0, XING), 3: (40, 0, {"highway": "traffic_signals"}),
             4: (140, 0, {}), 5: (40, 80, {}), 6: (40, -80, {})},
            [([1, 2, 3, 4], {"highway": "primary"}), ([5, 3, 6], {"highway": "primary"})],
        )
        [row] = osm.analyze(els)
        self.assertAlmostEqual(row["storage_m"], 40 - osm_geometry.HALF_GAUGE_M - osm_geometry.SIGNAL_SETBACK_M, delta=0.5)
        self.assertAlmostEqual(row["angle"], 90, delta=2)
        self.assertEqual(row["stop_kind"], "signal")

    def test_stop_for_other_direction_ignored(self):
        # The stop sign faces traffic heading back toward the tracks (backward).
        els = _osm(
            {1: (-100, 0, {}), 2: (0, 0, XING), 3: (20, 0, {"highway": "stop", "direction": "backward"}),
             4: (120, 0, {})},
            [([1, 2, 3, 4], {"highway": "tertiary"})],
        )
        [row] = osm.analyze(els)
        self.assertIsNone(row["storage_m"])

    def test_one_way_toward_crossing_ignored(self):
        # One-way traffic flows from the stop sign toward the tracks.
        els = _osm(
            {1: (100, 0, {}), 3: (20, 0, {"highway": "stop"}), 2: (0, 0, XING), 4: (-100, 0, {})},
            [([1, 3, 2, 4], {"highway": "tertiary", "oneway": "yes"})],
        )
        [row] = osm.analyze(els)
        self.assertIsNone(row["storage_m"])

    def test_multi_track_measured_from_far_track(self):
        els = _osm(
            {1: (-100, 0, {}), 2: (0, 0, XING), 3: (5, 0, XING), 4: (30, 0, {"highway": "stop"}),
             5: (130, 0, {})},
            [([1, 2, 3, 4, 5], {"highway": "tertiary"})],
        )
        rows = osm.analyze(els)
        self.assertEqual(len(rows), 1)  # both tracks are one crossing
        self.assertAlmostEqual(rows[0]["storage_m"], 25 - osm_geometry.HALF_GAUGE_M, delta=0.5)

    def test_driveway_is_not_an_intersection(self):
        els = _osm(
            {1: (-100, 0, {}), 2: (0, 0, XING), 3: (15, 0, {}), 4: (120, 0, {}), 5: (15, 30, {})},
            [([1, 2, 3, 4], {"highway": "tertiary"}),
             ([3, 5], {"highway": "service", "service": "driveway"})],
        )
        [row] = osm.analyze(els)
        self.assertIsNone(row["ix_m"])

    def test_index_matches_by_ref_then_distance(self):
        rows = [{"lat": 37.0, "lon": -97.0, "ref": "123456A"},
                {"lat": 37.0003, "lon": -97.0, "ref": ""}]
        idx = osm.Index(rows)
        self.assertIs(idx.match("123456A", 38.0, -90.0, 50), rows[0])
        self.assertIs(idx.match("999999Z", 37.00031, -97.0, 50), rows[1])
        self.assertIsNone(idx.match("999999Z", 37.01, -97.0, 50))


class BuildSample(unittest.TestCase):
    """Runs the whole build once, then checks the files it wrote."""

    @classmethod
    def setUpClass(cls):
        import subprocess

        subprocess.run([sys.executable, os.path.join(SAMPLE, "make_sample.py")], check=True,
                       capture_output=True)
        cls.out = tempfile.mkdtemp()
        geometry = os.path.join(cls.out, "osm_geometry.csv")
        osm.analyze_dir(os.path.join(SAMPLE, "osm_SYNTHETIC"), geometry, log=lambda *a: None)
        cls.meta = build(
            os.path.join(SAMPLE, "inventory_SYNTHETIC.csv"),
            os.path.join(SAMPLE, "incidents_SYNTHETIC.csv"),
            cls.out, current_year=2026, log=lambda *a: None, osm=geometry,
        )
        cls.all = {}
        for key in cls.meta["tiles"]:
            with open(os.path.join(cls.out, "tiles", f"{key}.json")) as f:
                for rec in json.load(f):
                    cls.all[rec["id"]] = rec

    def test_closed_and_grade_separated_dropped(self):
        self.assertNotIn("SYN0006F", self.all)
        self.assertNotIn("SYN0007G", self.all)

    def test_levels(self):
        self.assertEqual(self.all["SYN0001A"]["lv"], "high")
        self.assertEqual(self.all["SYN0001A"]["in"]["ts"], 2)
        self.assertEqual(self.all["SYN0002B"]["lv"], "medium")
        self.assertIn(self.all["SYN0003C"]["lv"], ("medium", "high"))
        self.assertEqual(self.all["SYN0005E"]["lv"], "low")

    def test_hazard_index(self):
        with open(os.path.join(self.out, "hazards.json")) as f:
            hz = json.load(f)
        ids = [h["id"] for h in hz]
        self.assertIn("SYN0001A", ids)
        self.assertTrue(all(h["lv"] in ("high", "medium") for h in hz))
        self.assertEqual(ids[0], "SYN0001A")  # sorted by score

    def test_turn_and_storage_alerts(self):
        corner = self.all["SYN0008H"]
        self.assertEqual(corner["lv"], "high")
        self.assertEqual(corner["ix"], 40)
        self.assertGreaterEqual(corner["tu"], 50)
        presignal = self.all["SYN0009J"]
        self.assertEqual((presignal["sg"], presignal["sd"]), (70, 60))
        stop = self.all["SYN0011L"]  # from the synthetic OSM geometry
        self.assertGreaterEqual(stop["sg"], 70)
        self.assertEqual(stop["ia"], 50)
        self.assertTrue(any(r.startswith("Stop sign") for r in stop["r"]))
        double = self.all["SYN0012M"]
        self.assertEqual(double["sg"], 40)
        self.assertEqual(self.meta["osm_matched"], 2)
        self.assertGreaterEqual(self.meta["alerts"]["storage"], 3)

    def test_ordinary_crossings_have_no_new_alerts(self):
        self.assertNotIn("tu", self.all["SYN0100A"])
        self.assertNotIn("sg", self.all["SYN0100A"])

    def test_tiles(self):
        self.assertIn("37_-98", self.meta["tiles"])
        self.assertEqual(self.meta["crossings"], len(self.all))


class Structures(unittest.TestCase):
    """Low bridges from the National Bridge Inventory."""

    def test_clearance(self):
        self.assertAlmostEqual(structures.clearance_in("4.11"), 161.8, places=1)
        self.assertAlmostEqual(structures.clearance_in("0411"), 161.8, places=1)
        self.assertIsNone(structures.clearance_in("99.99"))
        self.assertIsNone(structures.clearance_in("0"))
        self.assertIsNone(structures.clearance_in("'9999'"))

    def test_coords(self):
        self.assertAlmostEqual(structures.nbi_coord("37390036", False), 37.6501, places=4)
        self.assertAlmostEqual(structures.nbi_coord("097262400", True), -97.44, places=4)
        self.assertAlmostEqual(structures.nbi_coord("97262400", True), -97.44, places=4)
        self.assertAlmostEqual(structures.nbi_coord("-97.44", True), -97.44)

    def test_route_ref(self):
        self.assertEqual(structures.route_ref("1", "00035"), "I 35")
        self.assertEqual(structures.route_ref("2", "'00081'"), "US 81")

    def test_build_sample(self):
        out = tempfile.mkdtemp()
        meta = structures.build(os.path.join(SAMPLE, "nbi_SYNTHETIC.txt"), out, log=lambda *a: None)
        self.assertEqual(meta["structures"], 3)  # the 5.5 m one is not a hazard
        with open(os.path.join(out, "structures", "tiles", "37_-98.json")) as f:
            recs = {r["id"]: r for r in json.load(f)}
        self.assertAlmostEqual(recs["20-SYNB0001"]["u"], 152.0, places=0)
        self.assertEqual(recs["20-SYNB0001"]["x"], "SYNTHETIC RD")
        self.assertIn("o", recs["20-SYNB0004"])
        self.assertNotIn("u", recs["20-SYNB0004"])

    def test_route_under_records(self):
        path = os.path.join(tempfile.mkdtemp(), "nbi.txt")
        with open(path, "w") as f:
            f.write("'STATE_CODE_001','STRUCTURE_NUMBER_008','RECORD_TYPE_005A','ROUTE_PREFIX_005B',"
                    "'ROUTE_NUMBER_005D','FEATURES_DESC_006A','FACILITY_CARRIED_007','MIN_VERT_CLR_010',"
                    "'LAT_016','LONG_017','VERT_CLR_UND_REF_054A','VERT_CLR_UND_054B'\n")
            f.write("'20','X1','1','','','I-35, MAIN ST','ELM ST','99.99','37390036','097262400','H','4.50'\n")
            f.write("'20','X1','2','1','00035','','','4.20','37390036','097262400','',''\n")
        s = structures.read_structures(path, log=lambda *a: None)["20-X1"]
        self.assertEqual(s["features"], "I-35, MAIN ST")  # comma inside quotes survives
        self.assertEqual(structures.compact(s)["u"], structures.clearance_in("4.20"))
        self.assertEqual(structures.compact(s)["ur"], ["I 35"])


if __name__ == "__main__":
    unittest.main()
