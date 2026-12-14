# Railxing Warning

Railxing warns semi truck drivers about dangerous highway-rail grade crossings
when they plan a route. It maps every open at-grade crossing in the FRA Crossing
Inventory and flags four kinds of danger:

* **Clearance risk**: crossings where a low-ground-clearance trailer (lowboy,
  drop deck, car hauler, moving van) can hang up on the tracks.
* **Strike history**: crossings where vehicles have been hit by trains, from
  FRA Form 57 incident reports.
* **Tight turn**: crossings right next to an intersection, where a semi turning
  there off-tracks and its trailer can strike the crossing's gates, lights or
  signal masts.
* **Stop past tracks**: crossings with a traffic signal or stop sign so soon
  after the tracks that a semi stopped for it is left with its trailer on the
  crossing.

Enter a start and end point (or import a GPX/GeoJSON route from your truck
navigation app). Railxing shows up to three route alternatives, counts the high,
medium and low risk crossings on each, picks the one with the fewest serious
hazards, and lists every flagged crossing by mile marker with the reasons.

> Railxing is a planning aid. FRA inventory records are reported by railroads
> and states and can be wrong or out of date. An unflagged crossing is not a
> guarantee of clearance. Always obey posted signs.

## How it works

```
pipeline/   Python (standard library only): download, join, score, write tiles
web/        Static web app (Vite + Leaflet): map, routing, route hazard check
```

1. `railxing.fetch` downloads the two FRA datasets from data.transportation.gov.
   Optionally, `railxing.osm` downloads OpenStreetMap roads, traffic signals
   and stop signs around every crossing and measures the turn and stop
   distances (see [Tight turns and stops past the tracks](#tight-turns-and-stops-past-the-tracks)).
2. `railxing.build` streams the inventory, drops closed and grade-separated
   crossings, joins each crossing to its incident history, scores it, and
   writes static JSON:
   * `hazards.json`: every medium and high crossing nationwide, drawn at all zoom levels
   * `tiles/LAT_LON.json`: every open at-grade crossing, in 1-degree tiles, loaded on demand
   * `meta.json`: counts, build date, and the column mapping used
3. The web app routes with OSRM, loads only the tiles the route passes
   through, and matches crossings within 30 m of the route line.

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
"Low clearance" uses it in full, "Standard" counts it at half. Tight-turn and
stop-past-tracks scores apply to every semi.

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

Or, to try the app offline, use the **synthetic** sample (247 invented crossings
near Wichita, KS, with ids starting `SYN`; the app shows a banner saying so):

```bash
python3 sample/make_sample.py && python3 -m railxing.build --inventory sample/inventory_SYNTHETIC.csv --incidents sample/incidents_SYNTHETIC.csv --out ../web/public/data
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

## Tight turns and stops past the tracks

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
`scoring.py`.

Limits: OSM coverage of stop signs is patchy in rural areas, so a missing stop
sign is not proof there isn't one. Nothing here knows the actual turning radius
or where the signal masts stand; a short distance to an intersection is a
warning, not a measurement of the swept path. The public Overpass server is
shared and rate limited: a national run is thousands of requests, so use a
self-hosted Overpass (`--url`) for that. OSM data is © OpenStreetMap
contributors under the ODbL; the app credits it.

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
