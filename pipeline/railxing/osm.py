"""Optional step: get road measurements for each crossing from OpenStreetMap.

    python -m railxing.osm fetch --inventory raw/inventory.csv --dest raw/osm
    python -m railxing.osm analyze --src raw/osm --out raw/osm_geometry.csv

`fetch` downloads the roads near every open crossing, one square area at a
time. It skips areas it already has, so you can stop it and run it again.
`analyze` measures them (see osm_geometry.py) and writes one row per crossing.
Pass that file to `railxing.build --osm` to use it.

They are separate because fetching is slow and analyzing is quick: you can
change how things are measured without downloading everything again.

`fetch` has not yet been run against a live Overpass server.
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

from .columns import Row, resolve
from .config import INVENTORY_COLUMNS, OSM_SEARCH_M, OSM_TILE_DEG, OVERPASS_URL
from .fra import inventory_record, open_csv
from .geo import haversine
from .osm_geometry import DRIVABLE, analyze

FETCH_ATTEMPTS = 4


# ------------------------------------------------------------------- fetch

def overpass_query(south, west, north, east, search_m=OSM_SEARCH_M):
    """Write the request for one area, in Overpass's own query language.

    Line by line: find the rail crossings in the box and call them x; find
    the drivable roads near x; find those roads' nodes; return all three.
    """
    kinds = "|".join(sorted(DRIVABLE))
    bbox = f"{south},{west},{north},{east}"
    return (
        "[out:json][timeout:600][maxsize:1073741824];\n"
        f'node["railway"="level_crossing"]({bbox})->.x;\n'
        f'way(around.x:{search_m})["highway"~"^({kinds})$"]->.roads;\n'
        "node(w.roads)->.rn;\n"
        "(.roads; .rn; .x;);\n"
        "out body qt;\n"
    )


def tiles_for_inventory(path, deg=OSM_TILE_DEG):
    """South-west corners of every area that contains an open crossing.

    Most of the country has none, and this avoids asking about it.
    """
    f, reader = open_csv(path)
    with f:
        cols = resolve(reader.fieldnames or [], INVENTORY_COLUMNS)
        corners = set()
        for raw in reader:
            attrs = inventory_record(Row(raw, cols))
            if attrs:
                corners.add((math.floor(attrs["lat"] / deg) * deg, math.floor(attrs["lon"] / deg) * deg))
    return sorted(corners)


def fetch(inventory, dest, url=OVERPASS_URL, deg=OSM_TILE_DEG, pause=5.0, log=print):
    """Download every area we don't have yet, pausing between requests."""
    os.makedirs(dest, exist_ok=True)
    tiles = tiles_for_inventory(inventory, deg)
    log(f"{len(tiles)} tiles of {deg} degrees contain open crossings")
    for n, (lat, lon) in enumerate(tiles, 1):
        path = os.path.join(dest, f"{lat:.2f}_{lon:.2f}.json")
        if os.path.exists(path):
            continue
        data = _download_tile(lat, lon, deg, url, pause, log)
        if data is None:
            log(f"tile {lat},{lon}: giving up; rerun fetch later to fill it in")
            continue
        # Write then rename, so an interrupted save is never mistaken for a
        # finished tile on the next run.
        partial = path + ".part"
        with open(partial, "wb") as out:
            out.write(data)
        os.replace(partial, path)
        log(f"[{n}/{len(tiles)}] {path}")
        time.sleep(pause)


def _download_tile(lat, lon, deg, url, pause, log):
    """Download one area, or return None if every attempt fails.

    The wait doubles after each failure ("exponential backoff"), which gives
    a busy shared server room to recover.
    """
    query = overpass_query(lat, lon, lat + deg, lon + deg)
    body = urllib.parse.urlencode({"data": query}).encode()
    request = urllib.request.Request(url, data=body, headers={"User-Agent": "railxing-pipeline"})
    for attempt in range(FETCH_ATTEMPTS):
        try:
            with urllib.request.urlopen(request, timeout=900) as response:
                data = response.read()
            json.loads(data)  # raises if the reply is cut short or an error page
            return data
        except Exception as e:  # noqa: BLE001 - network errors come in many types
            wait = pause * 2 ** (attempt + 1)
            log(f"tile {lat},{lon}: {e}; retry in {wait:.0f}s")
            time.sleep(wait)
    return None


# ----------------------------------------------------------------- analyze

FIELDS = ["osm_ids", "lat", "lon", "ref", "ix_m", "angle", "storage_m", "stop_kind"]


def analyze_dir(src, out, log=print):
    """Measure every downloaded area and save the results as one CSV."""
    rows, seen = [], set()
    for name in sorted(os.listdir(src)):
        if not name.endswith(".json"):
            continue
        with open(os.path.join(src, name)) as f:
            elements = json.load(f).get("elements", [])
        for row in analyze(elements):
            # A crossing on the edge of an area is in both areas' downloads.
            if row["osm_ids"] in seen:
                continue
            seen.add(row["osm_ids"])
            rows.append(row)
    write_rows(rows, out)
    log(f"{len(rows)} OSM crossings analyzed -> {out}")
    return rows


def write_rows(rows, path):
    """Save measurements as CSV. Unknown values become empty cells."""
    with open(path, "w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=FIELDS)
        writer.writeheader()
        for row in rows:
            writer.writerow({k: "" if row.get(k) is None else row[k] for k in FIELDS})


def read_rows(path):
    """Read back what write_rows() saved."""
    def number(text):
        return float(text) if text not in ("", None) else None

    with open(path, newline="") as f:
        return [
            {
                "lat": float(row["lat"]),
                "lon": float(row["lon"]),
                "ref": row.get("ref", ""),
                "ix_m": number(row.get("ix_m")),
                "angle": number(row.get("angle")),
                "storage_m": number(row.get("storage_m")),
                "stop_kind": row.get("stop_kind", ""),
            }
            for row in csv.DictReader(f)
        ]


# ------------------------------------------- matching OSM to FRA crossings

class Index:
    """Finds the OSM measurement that belongs to an FRA crossing.

    Comparing every FRA crossing with every OSM one would take billions of
    steps. Instead we sort the OSM ones into a grid of small cells, and look
    only in the cell a crossing falls in and the eight around it.
    """

    # About 500 m, comfortably more than the match radius. If the radius ever
    # grew past the cell size, checking just the neighbors would miss some.
    CELL = 0.005

    def __init__(self, rows):
        self.by_ref = {r["ref"]: r for r in rows if r.get("ref")}
        self.grid = {}
        for r in rows:
            self.grid.setdefault(self._cell(r["lat"], r["lon"]), []).append(r)

    def _cell(self, lat, lon):
        return (math.floor(lat / self.CELL), math.floor(lon / self.CELL))

    def match(self, crossing_id, lat, lon, radius_m):
        """The matching row, or None.

        A shared USDOT number is certain, so that is tried first. Otherwise
        the nearest crossing within radius_m is used, unless its number says
        it is a different crossing.
        """
        if crossing_id and crossing_id in self.by_ref:
            return self.by_ref[crossing_id]

        row_y, row_x = self._cell(lat, lon)
        best, best_distance = None, radius_m
        for y in (row_y - 1, row_y, row_y + 1):
            for x in (row_x - 1, row_x, row_x + 1):
                for r in self.grid.get((y, x), ()):
                    if r.get("ref") and r["ref"] != crossing_id:
                        continue
                    distance = haversine((lat, lon), (r["lat"], r["lon"]))
                    if distance <= best_distance:
                        best, best_distance = r, distance
        return best


# ------------------------------------------------------------ command line

def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = p.add_subparsers(dest="cmd", required=True)
    f = commands.add_parser("fetch", help="Download OSM road geometry around crossings from Overpass")
    f.add_argument("--inventory", required=True)
    f.add_argument("--dest", default=os.path.join("raw", "osm"))
    f.add_argument("--url", default=OVERPASS_URL, help="Overpass API endpoint (self-host for national runs)")
    f.add_argument("--tile-deg", type=float, default=OSM_TILE_DEG)
    f.add_argument("--pause", type=float, default=5.0, help="Seconds between requests")
    an = commands.add_parser("analyze", help="Measure turns and stop distances from downloaded tiles")
    an.add_argument("--src", default=os.path.join("raw", "osm"))
    an.add_argument("--out", default=os.path.join("raw", "osm_geometry.csv"))
    a = p.parse_args(argv)

    # Progress goes to stderr, leaving stdout free for piping.
    def log(*parts):
        print(*parts, file=sys.stderr)

    if a.cmd == "fetch":
        fetch(a.inventory, a.dest, a.url, a.tile_deg, a.pause, log)
    else:
        analyze_dir(a.src, a.out, log)


if __name__ == "__main__":
    main()
