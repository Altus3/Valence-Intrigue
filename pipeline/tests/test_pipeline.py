import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from railxing import codes  # noqa: E402
from railxing.build import build, parse_year  # noqa: E402
from railxing.columns import resolve  # noqa: E402
from railxing.config import INVENTORY_COLUMNS  # noqa: E402
from railxing.scoring import IncidentSummary, add_incident, score_crossing  # noqa: E402

SAMPLE = os.path.join(os.path.dirname(__file__), "..", "sample")

BASE = {"hump": False, "low_clearance_signs": 0, "paved": True, "unconsolidated": False}


def incidents(*rows, year=2026):
    s = IncidentSummary()
    for y, user, pos, k, i in rows:
        add_incident(s, year=y, user=user, position=pos, killed=k, injured=i, current_year=year)
    return s


class Codes(unittest.TestCase):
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
        self.assertEqual(parse_year("2019", ""), 2019)
        self.assertEqual(parse_year("", "06/15/2019 12:00"), 2019)
        self.assertEqual(parse_year("98", ""), 1998)
        self.assertEqual(parse_year("05", ""), 2005)


class Columns(unittest.TestCase):
    def test_resolve_ignores_case_and_punctuation(self):
        cols = resolve(["Crossing ID", "LATITUDE", "longitude", "Hump Crossing"], INVENTORY_COLUMNS)
        self.assertEqual(cols["crossing_id"], "Crossing ID")
        self.assertEqual(cols["latitude"], "LATITUDE")
        self.assertEqual(cols["hump"], "Hump Crossing")
        self.assertIsNone(cols["aadt"])


class Scoring(unittest.TestCase):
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


class BuildSample(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import subprocess

        subprocess.run([sys.executable, os.path.join(SAMPLE, "make_sample.py")], check=True,
                       capture_output=True)
        cls.out = tempfile.mkdtemp()
        cls.meta = build(
            os.path.join(SAMPLE, "inventory_SYNTHETIC.csv"),
            os.path.join(SAMPLE, "incidents_SYNTHETIC.csv"),
            cls.out, current_year=2026, log=lambda *a: None,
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

    def test_tiles(self):
        self.assertIn("37_-98", self.meta["tiles"])
        self.assertEqual(self.meta["crossings"], len(self.all))


if __name__ == "__main__":
    unittest.main()
