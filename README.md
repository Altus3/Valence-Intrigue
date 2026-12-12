# Railxing Warning

Railxing warns semi truck drivers about dangerous highway-rail grade crossings
when they plan a route. It maps every open at-grade crossing in the FRA Crossing
Inventory and flags two kinds of danger:

* **Clearance risk**: crossings where a low-ground-clearance trailer (lowboy,
  drop deck, car hauler, moving van) can hang up on the tracks.
* **Strike history**: crossings where vehicles have been hit by trains, from
  FRA Form 57 incident reports.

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

The build also logs which column it used for each field and warns if the hump
or W10-5 fields are missing. If a field shows as missing, add the file's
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
