# Developer guide

This guide is for someone opening the code for the first time. It explains how
the parts fit together and what the vocabulary means, then walks through
common changes. The [README](../README.md) covers what the app does, how to run
it, and the reasoning behind each score.

## The idea in one minute

Railxing has two halves that never talk to each other directly:

```
 government data                 plain files                   the driver
┌────────────────┐   pipeline   ┌──────────────┐   web app   ┌──────────────┐
│ FRA crossings  │  (Python)    │ hazards.json │ (JavaScript)│ map, routes, │
│ FRA collisions │ ───────────► │ tiles/*.json │ ──────────► │ hazard list  │
│ NBI bridges    │  run now and │ meta.json    │  runs in    │              │
│ OpenStreetMap  │  then        │              │  a browser  │              │
└────────────────┘              └──────────────┘             └──────────────┘
```

- **The pipeline** does the slow work ahead of time. It reads huge government
  files, scores every crossing, and writes small JSON files.
- **The web app** reads those files. It adds what only it can know: the truck,
  and the route.

There is no server and no database. Any web host that can serve files will do.

## Vocabulary

| Term | Meaning |
|---|---|
| At-grade crossing | Road and rails meet at the same level. The opposite, *grade-separated*, means one goes over the other. |
| Hang-up | A low trailer gets stuck on the hump of the tracks. |
| Off-tracking | In a turn, a trailer cuts the corner behind its tractor. |
| Storage | The room between the tracks and the next place a truck must stop. |
| Foul the tracks | To stop with part of the vehicle still on them. |
| Preemption | A traffic signal turns green to clear the tracks when a train is coming. A signal wired up to do this is *interconnected*. |
| Pre-signal | An extra traffic signal before the tracks, which holds vehicles back from them. |
| Passive / active | Warning by signs only / by lights or gates. |
| W10-5 | The official number of the "Low Ground Clearance" road sign. |
| FRA | Federal Railroad Administration. Publishes *Form 71* (crossings) and *Form 57* (collisions). |
| NBI | National Bridge Inventory, published by the Federal Highway Administration (FHWA). |
| OSM / Overpass | OpenStreetMap, a free map / the service used to query it. |
| OSRM | The routing service that plans the driver's route. |
| Tile | One square of the map, 1 degree on each side, saved as its own file. |

## Where to find things

Read each list from top to bottom. Each file depends mostly on those above it.

**Pipeline** (`pipeline/railxing/`)

| File | What it does |
|---|---|
| `config.py` | Data sources and column names. No logic. |
| `columns.py` | Finds the columns we need in a file. |
| `codes.py` | Decodes cell values such as `"Y"`, `"1"` or `"At Grade"`. |
| `geo.py` | Distances, bearings, tile names. |
| `scoring.py` | Facts in, score and reasons out. **All the pipeline's scoring rules are here.** |
| `fra.py` | Reads the two FRA files. |
| `osm_geometry.py` | Measures roads around a crossing. |
| `osm.py` | Command: downloads OSM data and saves the measurements. |
| `build.py` | Command: builds the crossing data. |
| `structures.py` | Command: builds the low bridge data. |
| `fetch.py` | Command: downloads the government files. |

**Web app** (`web/src/`)

| File | What it does |
|---|---|
| `geo.js` | Distances, bearings, and finding records near a route. |
| `scoring.js` | Levels, and scoring a crossing for the trailer type. |
| `storage.js` | Will this truck fit past the tracks? |
| `structures.js` | Is this bridge too low, and do we go over or under it? |
| `turns.js` | Which turns are hard, and where the intersections are. |
| `hazards.js` | Combines the four above into one list for a route. |
| `routefile.js` | Reads imported GPX and GeoJSON files. |
| `services.js` | Everything fetched over the network. |
| `state.js` | The truck, the routes, and the saved settings. |
| `format.js` | Turns values into text and safe HTML. |
| `popups.js` | The boxes that open from map markers. |
| `map.js` | The map and its markers. |
| `panel.js` | The side panel. |
| `main.js` | Connects the buttons to everything else. **Start here to follow a click.** |

The files from `geo.js` to `routefile.js` don't touch the page, which is why
Node can test them without a browser. Please keep it that way.

## Following one crossing through the system

Take the sample crossing `SYN0009J`, which has a traffic signal 60 ft past the
tracks.

1. `fra.inventory_record` reads its row and records `fra_storage_ft: 60`.
2. `scoring.storage_score` compares that with the 80 ft a semi needs (74 ft of
   truck and 6 ft of clearance). It doesn't fit, so it scores 70.
3. `scoring.combine` takes the highest of the four scores, and 70 is "high".
4. `build.compact` shrinks it to a short record, and it is written to
   `tiles/37_-98.json` and `hazards.json`.
5. In the browser, a driver with a 40 ft truck opens the map.
   `storage.inventoryStoragePoints` works out that they need only 46 ft, so
   they fit unless a car is waiting ahead. Its storage score drops to 40.

Step 5 is why some scoring happens twice. The pipeline has to assume a truck,
and the app knows the real one.

## The data files

Keys are short because there are a great many records. A missing key means
none or unknown.

**Crossings** (`hazards.json`, `tiles/*.json`), written by `build.compact`:

| Key | Meaning | Key | Meaning |
|---|---|---|---|
| `id` | USDOT crossing number | `st` | street |
| `la`, `lo` | latitude, longitude | `hw` | highway |
| `lv` | level: high, medium, low, none | `ci`, `co`, `s` | city, county, state |
| `sc` | overall score | `rr` | railroad |
| `cl` | clearance (hang-up) score | `wd` | warning device |
| `sk` | strike score | `ac` | 1 active warning, 0 passive |
| `tu` | turn score | `tr` | trains a day |
| `sg` | storage score | `sp` | highest train speed, mph |
| `ix` | feet to nearest intersection | `tk` | number of tracks |
| `ia` | sharpest turn there, degrees | `pt` | percent of traffic that is trucks |
| `sd` | feet of storage past the tracks | `pv` | 1 if private |
| `hu` | 1 if humped | `r` | reasons, as sentences |
| `lg` | number of W10-5 signs | `in` | collision totals (below) |

Inside `in`: `n` total, `r` in the last 10 years, `k` killed, `i` injured,
`tt` with a truck-trailer, `ts` with a truck-trailer stuck, `y` latest year.

**Structures** (`structures/index.json`, `structures/tiles/*.json`), written by
`structures.compact`. Clearances are in inches:

| Key | Meaning | Key | Meaning |
|---|---|---|---|
| `id` | state and structure number | `c` | what it carries |
| `la`, `lo` | latitude, longitude | `x` | what it crosses |
| `u` | clearance underneath | `l` | location description |
| `o` | clearance above its deck | `ur` | route numbers underneath |
| `m` | length, meters | | |

## Rules kept in two places

The pipeline and the app are in different languages, so these are written
twice. Change both sides together.

| Rule | Python | JavaScript |
|---|---|---|
| Level thresholds (50, 25, 1) | `scoring.LEVELS` | `scoring.js` `levelFor` |
| Overall score and the +10 bonus | `scoring.combine` | `scoring.js` `effectiveScore` |
| Storage points (70, 40, 15) and distances | `scoring._storage_points`, `WEIGHTS` | `storage.js` `storagePoints`, `POINTS` |
| Discount when the signal's side is unknown (0.6) | `WEIGHTS["storage_side_unknown"]` | `storage.js` `SIDE_UNKNOWN` |
| Tile names | `geo.tile_key` | `geo.js` `tileKey` |

## Common changes

**A new download is missing a column.** Run
`python3 -m railxing.build --print-columns raw/inventory.csv`, find the file's
own spelling, and add it to that field's list in `config.py`.

**A score seems too high or low.** Change `WEIGHTS` in `scoring.py`, check the
table above for a JavaScript copy, and rebuild the data. Some tests will fail,
because they state the old numbers. Update them once you're happy.

**Add a new reason for a crossing to be risky.**
1. Add the column to `config.py`.
2. Read it in `fra.inventory_record`.
3. Add points and a reason in the matching `*_score` function in `scoring.py`.
4. Add a test. The app shows new reasons without any change.

**Add a new kind of hazard on routes.** Write a module that finds it, then
include its items in `hazards.analyzeRoute` and its name in `KINDS`. Give it a
label and shape in `panel.js`, and a marker and popup in `map.js` and `popups.js`.

## Tests

```bash
cd pipeline && python3 -m unittest discover -s tests
```

```bash
cd web && npm install && npm test
```

The last web test runs the real pipeline on the sample data, then checks a
whole trip. If you rename something on one side only, that is the test most
likely to catch it.

## What hasn't been proven yet

Please don't treat these as settled:

- **FRA column names** in `config.py` haven't been checked against a real
  download. Many are best guesses.
- **Blank yes/no answers count as no**, and so does a column that isn't found
  (`codes.parse_bool`). This matters for two fields. A blank "paved?" scores the
  road as unpaved (+10), which would put a "low" flag on every such crossing. A
  blank "intersection within 500 ft?" ignores the distance, even if one is given.
- **Number of W10-5 signs.** `codes.parse_count` reads `"2"` as two signs. If a
  real file uses 1 for yes and 2 for no in that column, it would be misread.
- **The OpenStreetMap download** has never been run against a live server. The
  measuring code has only been tested on made-up roads.
- **Scores are judgment calls**, not measured probabilities.
