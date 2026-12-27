# Railxing Warning

Railxing warns semi truck drivers about hazards on a planned route. It maps
every open at-grade crossing in the FRA Crossing Inventory and every low bridge
in the FHWA National Bridge Inventory, and flags:

At rail crossings:

* **Hang-up risk**: crossings where a low-ground-clearance trailer (lowboy,
  drop deck, car hauler, moving van) can hang up on the tracks.
* **Strike history**: crossings where vehicles have been hit by trains, from
  FRA Form 57 incident reports.
* **Turn at crossing**: crossings right next to an intersection, where a semi
  turning there off-tracks and its trailer can strike the crossing's gates,
  lights or signal masts.
* **Stop past tracks** (limited clear storage distance): a traffic signal,
  stop sign or intersection so soon after the tracks that a rig stopped there
  is left with its trailer on the crossing.

Elsewhere on the route:

* **Low bridges and overpasses**: vertical clearance below the load, or within
  a foot of it.
* **Tight turns**: U-turns, sharp turns, roundabouts and right turns between
  local streets in a tight grid.

Enter a start and end point (or import a GPX/GeoJSON route from your truck
navigation app) and your rig's height and length. Railxing shows up to three
route alternatives, counts the high, medium and low hazards on each, picks the
one with the fewest serious hazards, and lists every hazard by mile marker with
the reasons.

> Railxing is a planning aid. FRA and NBI records are reported by railroads
> and states and can be wrong or out of date, and clear storage and turn
> difficulty are estimates. An unflagged hazard is not a guarantee of
> clearance. Always obey posted signs.

## How it works

**New to the code?** Start with the [developer guide](docs/DEVELOPER_GUIDE.md).
It explains the vocabulary, what each file does, and how to make common changes.

```
pipeline/   Python (standard library only): download, join, score, write tiles
            railxing.build (crossings), railxing.osm (road geometry),
            railxing.structures (bridges)
docs/       Developer guide
web/        Static web app (Vite + Leaflet): map, routing, route hazard check
```

1. `railxing.fetch` downloads the two FRA datasets from data.transportation.gov
   and the National Bridge Inventory from fhwa.dot.gov.
   Optionally, `railxing.osm` downloads OpenStreetMap roads, traffic signals
   and stop signs around every crossing and measures the turn and stop
   distances (see [Turns at the crossing and stops past the tracks](#turns-at-the-crossing-and-stops-past-the-tracks)).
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
   re-rates storage for the driver's rig length and the direction of travel,
   and checks every turn.

Because the output is static files, the whole app can be hosted on any static
host (GitHub Pages, S3, Netlify) with no server.

## Scoring

Each crossing gets four 0-100 scores (clearance, strike, tight turn, stop past
tracks); the risk level comes from the highest one (high >= 50, medium >= 25,
low >= 1). When two or more are 25 or more, 10 points are added. Weights live in `pipeline/railxing/scoring.py` (`WEIGHTS`).

| Evidence | Source | Points |
|---|---|---|
| Inventory lists a humped crossing | Form 71 | clearance +50 |
| Low Ground Clearance sign (W10-5) posted | Form 71, Part III | clearance +40 |
| Truck-trailer stalled or stuck on the crossing | Form 57 highway user C, position 1 | clearance +30 each (max 60) |
| Other truck or bus stalled or stuck | Form 57 highway user B/F/G, position 1 | clearance +12 each (max 24) |
| Unpaved roadway | Form 71, Part IV | clearance +10 |
| Unconsolidated surface | Form 71, Part IV | clearance +5 |
| Each vehicle strike | Form 57 | strike +15, +5 if a truck or bus, +10 if fatal or +4 if injuries |
| Intersection within 50 ft / 100 ft of the crossing | Form 71 IV.6 or OpenStreetMap | turn +50 / +35 |
| Intersection within 150 ft, measured along the road | OpenStreetMap | turn +15 |
| Sharp turn there (roads meet at 70° or less) | OpenStreetMap | turn +20 |
| Gate arms at the crossing | Form 71 III.3.A | turn +10 |
| No lights or gates (signs only) | Form 71 | turn score halved |
| Signal or stop sign closer past the far rail than 80 ft (a 74 ft semi plus the 6 ft track envelope) | Form 71 III.5 storage distance, or OpenStreetMap | stop +70 |
| ...closer than 105 ft (a semi stopped behind one car fouls) | same | stop +40 |
| ...closer than 130 ft (behind two cars) | same | stop +15 |
| Signalized intersection at that distance, side of the tracks unknown | Form 71 IV.6 + III.4.A | stop points x 0.6 |
| Signal interconnected with the crossing (preemption) or pre-signals | Form 71 III.4.B/C, III.5 | stop -15 (signals only) |

Strike points count in full for the last 10 years, half for 10-20 years ago,
and a quarter for older ones. A truck-trailer reported "stalled or stuck" is
the closest proxy the FRA data has for a hang-up, so it counts toward both
scores.

The **trailer** setting in the app changes how much clearance evidence counts:
"Low clearance" uses it in full, "Standard" counts it at half. Turn-at-crossing
and stop-past-tracks scores apply to every semi. The pipeline scores stop past
tracks for a 74 ft semi; the app re-rates it for the rig length the driver
enters, keeping any preemption credit (see
[Clear storage distance](#clear-storage-distance)).

Train volume, train speed and warning devices (passive crossbucks vs. gates)
are shown in each crossing's details but don't change the score: they say how
bad a hang-up would be, not how likely it is.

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

Or, to try the app offline, use the **synthetic** sample (253 invented crossings
and 4 invented bridges near Wichita, KS, with ids starting `SYN`; the app shows
a banner saying so):

```bash
python3 sample/make_sample.py && python3 -m railxing.build --inventory sample/inventory_SYNTHETIC.csv --incidents sample/incidents_SYNTHETIC.csv --out ../web/public/data && python3 -m railxing.structures --nbi sample/nbi_SYNTHETIC.txt --out ../web/public/data
```

Add the OpenStreetMap step (optional but recommended: the FRA inventory has no
turn angles and doesn't record stop signs past the tracks):

```bash
python3 -m railxing.osm fetch --inventory raw/inventory.csv --dest raw/osm
```

```bash
python3 -m railxing.osm analyze --src raw/osm --out raw/osm_geometry.csv
```

Then add `--osm raw/osm_geometry.csv` to the `railxing.build` command. The
synthetic sample has OSM geometry for two crossings:

```bash
python3 -m railxing.osm analyze --src sample/osm_SYNTHETIC --out sample/osm_geometry_SYNTHETIC.csv && python3 -m railxing.build --inventory sample/inventory_SYNTHETIC.csv --incidents sample/incidents_SYNTHETIC.csv --osm sample/osm_geometry_SYNTHETIC.csv --out ../web/public/data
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

## Turns at the crossing and stops past the tracks

Two sources, used together; the worse reading wins.

**FRA Crossing Inventory (Form 71).** Fields from the
[GCIS data dictionary](https://railroads.dot.gov/sites/fra.dot.gov/files/2023-08/GCIS_Data_Dictionary_External_Use_v3-2-0-152_Rel_06-21-2022.pdf):
intersecting roadway within 500 ft and its approximate distance (`HwyNear`,
`HwynDist`), whether that intersection is signalized (`HwynrSig`) or traffic
signals control the crossing (`HwyTrafSignl`), interconnection and preemption
(`Intrprmp`, `PrempType`), pre-signals and their storage distance (`HwtrfPsig`,
`HwtrfPsigsdis`), and signal hardware counts (`Gates`, `FlashPost`, `FlashOv`,
`FlashNov`). Many of these are optional on the form and often blank.

**OpenStreetMap**, through the Overpass API. `railxing.osm` walks each road
away from every `railway=level_crossing` node to the first intersection
(driveways and parking aisles don't count) and measures:

* the distance to that intersection and the sharpest turn there;
* the distance from the far rail to the first `highway=traffic_signals`,
  `highway=stop` or signalized pedestrian crossing that applies in that
  direction (one-way roads and `direction=forward/backward` tags respected;
  untagged stop signs are assumed to apply). Signals mapped on an
  intersection's center node are moved 8 m back to approximate the stop line.
  Several tracks of one crossing are merged and measured from the far track.

OSM crossings are joined to FRA crossings by a USDOT number tag
(`ref:usdot` and similar) when present, otherwise by the nearest OSM crossing
within 50 m. Tunables are in `pipeline/railxing/config.py` (`OSM_*`) and
`pipeline/railxing/osm_geometry.py`.

Limits: OSM coverage of stop signs is patchy in rural areas, so a missing stop
sign is not proof there isn't one. Nothing here knows the actual turning radius
or where the signal masts stand; a short distance to an intersection is a
warning, not a measurement of the swept path. The public Overpass server is
shared and rate limited: a national run is thousands of requests, so use a
self-hosted Overpass (`--url`) for that. OSM data is © OpenStreetMap
contributors under the ODbL; the app credits it.

## Clear storage distance

Definitions follow MUTCD Part 8 and TTI report 1439-9:

* **Clear storage distance (CSD)**: from 6 ft past the rail nearest the
  intersection to the intersection's stop line.
* **Minimum track clearance distance (MTCD)**: from 12 ft before the near
  track's centerline to 6 ft past the far rail.
* **Queue clearance time**: how long a rig stopped just inside the MTCD needs
  to start moving and clear the tracks.

Railxing estimates it two ways and keeps the worse:

1. **Per crossing, in the pipeline**: the stop-past-tracks score above, from
   FRA storage and intersection distances and OpenStreetMap stop signs and
   signals. It is scored for a 74 ft semi (a tractor plus a 53 ft trailer; the
   AASHTO WB-67 design vehicle is 73.5 ft). The app re-rates it for the rig
   length the driver enters, so a 40 ft straight truck isn't warned about room
   it doesn't need.
2. **Along the planned route, in the app**: the distance from the crossing to
   the next intersection *in the direction of travel*, from the router's
   intersection list, which the inventory, having no direction, can't know.
   `CSD ≈ distance − (half the track spread + 6 ft) − 20 ft stop-line
   setback`. It is high when CSD is shorter than the rig and medium within
   25 ft of it. If the route turns at that intersection the rig will stop, so
   the level stands; if it goes straight through it only stops for a signal
   or a queue, so the level drops one step.

Each crossing flagged medium or worse also shows the queue clearance time,
assuming 4 s to get moving and 1.6 ft/s² acceleration, marked when it exceeds
the MUTCD 20 s minimum warning time. The constants are in `web/src/storage.js`.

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

## Tight turns on the route

Separate from turns at a crossing: every turn on the route is checked. No
national dataset records curb radii, so turns are judged from the route's own
turn-by-turn steps:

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

## FRA column names

Socrata exports name columns differently depending on how they are pulled, and
the FRA changed the inventory form in 2015. The pipeline therefore matches each
field against a list of candidate names, ignoring case and punctuation
(`pipeline/railxing/config.py`). After downloading, check the mapping:

```bash
python3 -m railxing.build --print-columns raw/inventory.csv
```

The build also logs which column it used for each field and warns if the hump,
W10-5, intersection or storage distance fields are missing. The intersection and
storage field spellings in `config.py` beyond the GCIS names are best guesses
at the Socrata display names, so check them against a real download. If a field shows as missing, add the file's
spelling to its candidate list. The same applies to the NBI (`NBI_COLUMNS`):
FHWA is moving the NBI to the new SNBI format, whose files use different field
names.

## Configuration

The web app's external services are set at build time:

| Variable | Default | Notes |
|---|---|---|
| `VITE_OSRM_URL` | public OSRM demo | Car profile, rate limited. Use your own OSRM/Valhalla/GraphHopper with a truck profile in production. |
| `VITE_GEOCODER_URL` | public Nominatim | Rate limited; self-host or use a commercial geocoder at scale. |
| `VITE_TILE_URL` | OpenStreetMap tiles | Use a tile provider for real traffic. |
| `VITE_DATA_URL` | `data/` | Where the pipeline output is served. |

## Known limits and next steps

* **Storage along the route and tight turns are estimates.** The router
  doesn't say which intersections have stop signs or signals, or how wide the
  curb returns are. The OpenStreetMap step covers crossings; the same Overpass
  data (`traffic_signals`, `stop`, `maxheight` tags) could sharpen route
  turns and bridge clearances too.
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
