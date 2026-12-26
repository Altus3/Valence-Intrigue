# Railxing

Railxing warns semi truck drivers about hazards on a planned route. It maps
every open at-grade crossing in the FRA Crossing Inventory and every low bridge
in the FHWA National Bridge Inventory, and flags:

* **Hang-up risk**: rail crossings where a low-ground-clearance trailer (lowboy,
  drop deck, car hauler, moving van) can hang up on the tracks.
* **Strike history**: crossings where vehicles have been hit by trains, from
  FRA Form 57 incident reports.
* **Short clear storage**: crossings where the gap between the tracks and the
  next intersection's stop line is shorter than the rig, so a truck waiting at
  the intersection is left hanging over the tracks.
* **Low clearances**: bridges and overpasses lower than the load, or within a
  foot of it.
* **Tight turns**: U-turns, sharp turns, roundabouts and right turns between
  local streets in a tight grid.

Enter a start and end point (or import a GPX/GeoJSON route from your truck
navigation app) and your rig's height and length. Railxing shows up to three
route alternatives, counts the high, medium and low hazards on each, picks the
one with the fewest serious hazards, and lists every hazard by mile marker with
the reasons.

> Railxing is a planning aid. FRA inventory records are reported by railroads
> and states and can be wrong or out of date. An unflagged crossing is not a
> guarantee of clearance. Always obey posted signs.

## How it works

```
pipeline/   Python (standard library only): download, join, score, write tiles
            railxing.build (crossings), railxing.structures (bridges)
web/        Static web app (Vite + Leaflet): map, routing, route hazard check
```

1. `railxing.fetch` downloads the two FRA datasets from data.transportation.gov
   and the National Bridge Inventory from fhwa.dot.gov.
2. `railxing.build` streams the inventory, drops closed and grade-separated
   crossings, joins each crossing to its incident history, scores it, and
   writes static JSON:
   * `hazards.json`: every medium and high crossing nationwide, drawn at all zoom levels
   * `tiles/LAT_LON.json`: every open at-grade crossing, in 1-degree tiles, loaded on demand
   * `meta.json`: counts, build date, and the column mapping used
3. `railxing.structures` keeps every bridge or overpass with a vertical
   clearance under 18 ft and writes the same kind of tiles under `structures/`.
4. The web app routes with OSRM (with turn-by-turn steps), loads only the
   tiles the route passes through, matches crossings within 30 m and
   structures within 40 m (or half the structure's length) of the route line,
   and checks every turn.

Because the output is static files, the whole app can be hosted on any static
host (GitHub Pages, S3, Netlify) with no server.

## Scoring

Each crossing gets two 0-100 scores; the risk level comes from the higher one
(high >= 50, medium >= 25, low >= 1). When both are 25 or more, 10 points are
added. Weights live in `pipeline/railxing/scoring.py` (`WEIGHTS`).

| Evidence | Source | Points |
|---|---|---|
| Inventory lists a humped crossing | Form 71 | clearance +50 |
| Low Ground Clearance sign (W10-5) posted | Form 71, Part III | clearance +40 |
| Truck-trailer stalled or stuck on the crossing | Form 57 highway user C, position 1 | clearance +30 each (max 60) |
| Other truck or bus stalled or stuck | Form 57 highway user B/F/G, position 1 | clearance +12 each (max 24) |
| Unpaved roadway | Form 71, Part IV | clearance +10 |
| Unconsolidated surface | Form 71, Part IV | clearance +5 |
| Each vehicle strike | Form 57 | strike +15, +5 if a truck or bus, +10 if fatal or +4 if injuries |

Strike points count in full for the last 10 years, half for 10-20 years ago,
and a quarter for older ones. A truck-trailer reported "stalled or stuck" is
the closest proxy the FRA data has for a hang-up, so it counts toward both
scores.

The **trailer** setting in the app changes how much clearance evidence counts:
"Low clearance" uses it in full, "Standard" counts it at half.

Train volume, train speed and warning devices (passive crossbucks vs. gates)
are shown in each crossing's details but don't change the score: they say how
bad a hang-up would be, not how likely it is.

## Clear storage distance

Definitions follow MUTCD Part 8 and TTI report 1439-9:

* **Clear storage distance (CSD)**: from 6 ft past the rail nearest the
  intersection to the intersection's stop line.
* **Minimum track clearance distance (MTCD)**: from 12 ft before the near
  track's centerline to 6 ft past the far rail.
* **Queue clearance time**: how long a rig stopped just inside the MTCD needs
  to start moving and clear the tracks.

Railxing estimates CSD two ways and keeps the worse:

1. **From the FRA inventory**: the distance to the nearest intersecting
   roadway (Form 71 Part IV, "within 500 feet?" and its distance), or the
   pre-signal storage distance where one is recorded. Nearby signals that are
   interconnected and preempted for trains lower the level one step.
2. **From the planned route**: the distance from the crossing to the next
   intersection *in the direction of travel*, from the router's intersection
   list. If the route turns there, the rig will stop, so the level stands. If
   it goes straight through, it only stops for a signal or queue, so the level
   drops one step.

Either way: `CSD ≈ distance − (half the track spread + 6 ft) − 20 ft stop-line
setback`. It is **high** when CSD is shorter than the rig and **medium** within
25 ft of it. The default rig is 75 ft (a tractor plus a 53 ft trailer; the
AASHTO WB-67 design vehicle is 73.5 ft); drivers set their own. Each flagged
crossing also shows the queue clearance time, assuming 4 s to get moving and
1.6 ft/s² acceleration. It is marked when that exceeds the MUTCD 20 s minimum
warning time. The constants are in `pipeline/railxing/storage.py`, mirrored in
`web/src/storage.js`, with matching tests on both sides.

## Low bridges and overpasses

From the NBI, per structure: **under clearance** (item 54B when 54A is "H",
highway beneath, and item 10 on the "route under" records) and **over-deck
clearance** (item 53, for trusses and covered bridges). Against the driver's
load height:

| Clearance | Level |
|---|---|
| below the load | high: do not attempt |
| within 6 in | medium |
| within 12 in | low |

A map point can't say whether the route passes over or under a structure, so
Railxing compares the route's road names and numbers near the structure with
what the NBI says it carries and crosses. A railroad bridge is always over the
route; a bridge over a creek always carries it. When it still can't tell, it
uses the lower clearance. NBI clearances are measured, not posted: posted
signs are usually a few inches lower and always govern.

## Tight turns

No national dataset records curb radii, so turns are judged from the route's
own turn-by-turn steps:

| Turn | Level |
|---|---|
| U-turn (150° or more) or sharp turn (115° or more) | high |
| Right turn between local streets (no route number) in a tight grid | high |
| Right turn between local streets, or a roundabout | medium |
| Left turn between local streets in a tight grid | medium |
| Left turn between local streets; turns among closely spaced intersections | low |

"Tight grid" means two or more other intersections within 120 m. Ramps are not
flagged. Imported GPX routes have no street details, so only the angle of each
bend is used.

## Running it

### 1. Build the data

Real FRA data (the inventory download is several hundred MB):

```bash
cd pipeline
```

```bash
python3 -m railxing.fetch --dest raw
```

```bash
python3 -m railxing.build --inventory raw/inventory.csv --incidents raw/incidents.csv --out ../web/public/data
```

```bash
python3 -m railxing.structures --nbi raw/nbi.txt --out ../web/public/data
```

Or, to try the app offline, use the **synthetic** sample (250 invented crossings
and 4 invented bridges near Wichita, KS, with ids starting `SYN`; the app shows
a banner saying so):

```bash
python3 sample/make_sample.py && python3 -m railxing.build --inventory sample/inventory_SYNTHETIC.csv --incidents sample/incidents_SYNTHETIC.csv --out ../web/public/data && python3 -m railxing.structures --nbi sample/nbi_SYNTHETIC.txt --out ../web/public/data
```

### 2. Run the web app

```bash
cd web && npm install && npm run dev
```

`npm run build` writes a static site to `web/dist/` (copy `public/data` along with it).

### Tests

```bash
cd pipeline && python3 -m unittest discover -s tests
```

```bash
cd web && npm test
```

## FRA column names

Socrata exports name columns differently depending on how they are pulled, and
the FRA changed the inventory form in 2015. The pipeline therefore matches each
field against a list of candidate names, ignoring case and punctuation
(`pipeline/railxing/config.py`). After downloading, check the mapping:

```bash
python3 -m railxing.build --print-columns raw/inventory.csv
```

The build also logs which column it used for each field and warns if the hump,
W10-5 or intersecting-roadway fields are missing. The same applies to the NBI
(`NBI_COLUMNS`): FHWA is moving the NBI to the new SNBI format, whose files
use different field names. If a field shows as missing, add the file's
spelling to its candidate list.

## Configuration

The web app's external services are set at build time:

| Variable | Default | Notes |
|---|---|---|
| `VITE_OSRM_URL` | public OSRM demo | Car profile, rate limited. Use your own OSRM/Valhalla/GraphHopper with a truck profile in production. |
| `VITE_GEOCODER_URL` | public Nominatim | Rate limited; self-host or use a commercial geocoder at scale. |
| `VITE_TILE_URL` | OpenStreetMap tiles | Use a tile provider for real traffic. |
| `VITE_DATA_URL` | `data/` | Where the pipeline output is served. |

## Known limits and next steps

* **Clear storage and turns are estimates.** The router doesn't say which
  intersections have stop signs or signals, or how wide the curb returns are.
  State DOT intersection inventories or OpenStreetMap `traffic_signals`,
  `stop` and `maxheight` tags could sharpen both.
* **No vertical profile data.** The FRA inventory records whether a crossing is
  humped and whether a W10-5 sign is posted, but not how high the hump is, so
  Railxing can't compare a crossing to a specific trailer's ground clearance.
  Several state DOTs publish humped-crossing surveys that could be joined in.
* **Truck routing.** The default OSRM demo routes for cars. A truck-aware
  router (height, weight, hazmat restrictions) is the most valuable upgrade,
  and could also be asked to avoid high-risk crossings outright.
* **Route matching** uses a 30 m buffer around the route line. A crossing on a
  parallel street closer than that could be reported in error; grade-separated
  crossings are already excluded.
* Refresh the data regularly: the FRA updates both datasets monthly.
