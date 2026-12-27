// Tests for each kind of hazard, then one test of the whole system together.
//
// That last test runs the real Python pipeline on the sample data and checks
// a trip through it, so it needs python3. It is what catches the pipeline and
// the app disagreeing, for example if a record key is renamed on one side.

import { test } from "node:test";
import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { existsSync, mkdtempSync, readFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { fileURLToPath } from "node:url";

import { assessRoute, assessStorage, csdFromDistance, inventoryStoragePoints, mtcdFt, queueClearanceS } from "../src/storage.js";
import { assessStructure, feetInches, routePosition } from "../src/structures.js";
import { normalizeSteps, turnsFromGeometry, turnsFromSteps, namesAt } from "../src/turns.js";
import { analyzeRoute, hazardOrder } from "../src/hazards.js";
import { osrmRoute, sampleOsrmResponse } from "./fixtures.js";

// ---------------------------------------------------------------- storage
test("pipeline stop-past-tracks score is re-rated for the rig length", () => {
  // Measured room past the tracks (sd): 60 ft fouls a 74 ft semi.
  assert.equal(inventoryStoragePoints({ sg: 70, sd: 60 }, 74), 70);
  assert.equal(inventoryStoragePoints({ sg: 70, sd: 60 }, 40), 40);
  assert.equal(inventoryStoragePoints({ sg: 70, sd: 60 }, 20), 15);
  // The pipeline's preemption credit (70 -> 55) is kept.
  assert.equal(inventoryStoragePoints({ sg: 55, sd: 70 }, 40), 25);
  assert.equal(inventoryStoragePoints({ sg: 55, sd: 70 }, 30), 0);
  // Signal distance with the side of the tracks unknown (x 0.6).
  assert.equal(inventoryStoragePoints({ sg: 42, ix: 60 }, 74), 42);
  assert.equal(inventoryStoragePoints({ sg: 42, ix: 60 }, 30), 24);
  assert.equal(inventoryStoragePoints({ ix: 60 }, 74), 0); // no pipeline evidence
});

test("route storage: turning at the junction keeps the level, going straight drops it", () => {
  assert.ok(Math.abs(mtcdFt(1) - (12 + 4.71 / 2 + 6)) < 1e-9);
  assert.ok(Math.abs(csdFromDistance(100, 1) - (100 - 4.71 / 2 - 6 - 20)) < 1e-9);
  assert.equal(assessRoute({ tk: 1 }, { distanceFt: 80, turns: true }).level, "high");
  assert.equal(assessRoute({ tk: 1 }, { distanceFt: 80, turns: false }).level, "medium");
  assert.equal(assessRoute({ tk: 1 }, { distanceFt: 600, turns: true }).level, "none");
  assert.equal(assessRoute({ tk: 1 }, null).level, "none");
});

test("assessStorage takes the worse source and adds queue clearance time", () => {
  const r = assessStorage({ tk: 3 }, 74, { distanceFt: 90, turns: true });
  assert.equal(r.level, "high");
  assert.equal(r.points, 70);
  assert.ok(r.reasons.some((x) => /needs about \d+ s/.test(x)));
  const short = assessStorage({ sg: 40, sd: 80, tk: 1 }, 20); // 80 ft of room, 20 ft truck
  assert.equal(short.level, "none");
  assert.ok(short.reasons.some((x) => /fits past the tracks/.test(x)));
  assert.equal(assessStorage({ tk: 1 }, 74, null).reasons.length, 0);
  const t1 = queueClearanceS(74, 1);
  assert.ok(t1 > 10 && t1 < 20, t1);
  assert.ok(queueClearanceS(74, 4) > t1);
});

// ---------------------------------------------------------------- structures
test("structure position from names, railroads and waterways", () => {
  const overpass = { c: "I 135", x: "SYNTHETIC HUMP RD" };
  assert.equal(routePosition(overpass, ["Synthetic Hump Rd"]), "under");
  assert.equal(routePosition(overpass, ["I 135", "Canal Route"]), "on");
  assert.equal(routePosition(overpass, []), "unknown");
  assert.equal(routePosition({ c: "BNSF RAILWAY", x: "MAIN ST" }, ["Elm St"]), "under");
  assert.equal(routePosition({ c: "ELM ST", x: "WALNUT CREEK" }, ["Elm St"]), "on");
  assert.equal(routePosition({ c: "US-81", x: "I-35" }, ["US 81"]), "on");
});

test("clearance levels against load height", () => {
  const h = 162; // 13'6"
  assert.equal(assessStructure({ u: 152 }, h, "under").level, "high");
  assert.equal(assessStructure({ u: 164 }, h, "under").level, "medium");
  assert.equal(assessStructure({ u: 170 }, h, "under").level, "low");
  assert.equal(assessStructure({ u: 190 }, h, "under").level, "none");
  assert.equal(assessStructure({ u: 152 }, h, "on").level, "none"); // driving over it
  assert.equal(assessStructure({ u: 170, o: 150 }, h, "unknown").level, "high");
  assert.equal(feetInches(152), "12′8″");
});

// ---------------------------------------------------------------- turns
test("turns from OSRM steps", () => {
  const sq = 0.002; // ~180 m blocks
  const r = osrmRoute([
    { name: "A St", points: [[37, -97], [37, -97 + sq]] },
    { name: "B St", points: [[37, -97 + sq], [37 + sq, -97 + sq]] },          // left turn, local
    { name: "C St", points: [[37 + sq, -97 + sq], [37 + sq, -97 + 2 * sq]],   // right turn, local, dense
      junctions: [[37 + sq, -97 + sq + 0.0008, 4], [37 + sq, -97 + sq + 0.0012, 4]] },
    { name: "C St", points: [[37 + sq, -97 + 2 * sq], [37 + sq, -97 + sq + 0.0005]] }, // U-turn
    { name: "Loop", type: "roundabout", points: [[37 + sq, -97 + sq + 0.0005], [37 + 2 * sq, -97 + sq + 0.0005]] },
  ]);
  const { steps, junctions } = normalizeSteps(r.legs[0].steps);
  const turns = turnsFromSteps(steps, junctions);
  assert.deepEqual(turns.map((t) => [t.dir, t.level]), [
    ["left", "low"], ["right", "high"], [turns[2].dir, "high"], [turns[3].dir, "medium"],
  ]);
  assert.match(turns[2].reasons[0], /U-turn/);
  assert.match(turns[3].reasons[0], /Roundabout/);
  assert.deepEqual(namesAt(steps, 10), ["A St"]);
});

test("highway ramps and gentle bends are not tight turns", () => {
  const r = osrmRoute([
    { name: "", ref: "I 35", points: [[37, -97], [37, -96.99]] },
    { name: "", ref: "US 81", type: "off ramp", points: [[37, -96.99], [37.01, -96.99]] },
    { name: "", ref: "US 81", points: [[37.01, -96.99], [37.02, -96.985]] },
  ]);
  const { steps, junctions } = normalizeSteps(r.legs[0].steps);
  assert.equal(turnsFromSteps(steps, junctions).length, 0);
});

test("turns from imported geometry", () => {
  const coords = [[37, -97], [37, -96.995], [37.005, -96.995], [37.005, -96.996]];
  const t = turnsFromGeometry(coords);
  assert.equal(t.length, 2);
  assert.equal(t[0].dir, "left");
  assert.equal(t[0].level, "low");
  assert.equal(t[1].dir, "left");
});

// ---------------------------------------------------------------- whole route on the synthetic sample
const here = fileURLToPath(new URL(".", import.meta.url));
const pipeline = join(here, "..", "..", "pipeline");

// Build the sample data in a temporary folder and load the tile the trip uses.
function buildSample() {
  const out = mkdtempSync(join(tmpdir(), "railxing-"));
  const py = (args) => execFileSync("python3", args, { cwd: pipeline, stdio: "pipe" });
  py(["sample/make_sample.py"]);
  py(["-m", "railxing.build", "--inventory", "sample/inventory_SYNTHETIC.csv",
    "--incidents", "sample/incidents_SYNTHETIC.csv", "--osm", "sample/osm_geometry_SYNTHETIC.csv",
    "--out", out, "--year", "2026"]);
  py(["-m", "railxing.structures", "--nbi", "sample/nbi_SYNTHETIC.txt", "--out", out]);
  const read = (p) => JSON.parse(readFileSync(join(out, p), "utf8"));
  return { crossings: read("tiles/37_-98.json"), structures: read("structures/tiles/37_-98.json") };
}

test("sample trip: every hazard kind is found, in order", { skip: !existsSync(pipeline) }, () => {
  const data = buildSample();
  const res = sampleOsrmResponse();
  const routes = res.routes.map((r) => ({
    coords: r.geometry.coordinates.map(([lon, lat]) => [lat, lon]),
    distance: r.distance, duration: r.duration,
    ...normalizeSteps(r.legs[0].steps),
  }));
  const opts = { profile: "low", heightIn: 162, vehicleFt: 74 };
  for (const r of routes) r.analysis = analyzeRoute(r, data, opts);
  const a = routes[0].analysis;
  const flagged = a.items.filter((i) => i.level !== "none");
  const find = (kind, id) => flagged.find((i) => i.kind === kind && i.ref?.id === id);

  const short = find("crossing", "SYN0013N");                          // signal 60 ft away (FRA)
  assert.equal(short.level, "high");
  assert.deepEqual(short.tags, ["Turn at crossing", "Stop past tracks"]);
  const s3 = find("crossing", "SYN0003C");
  assert.ok(s3.tags.includes("Stop past tracks"), "route-derived storage"); // junction 100 ft ahead
  assert.ok(s3.reasons.some((r) => /past the tracks: about \d+ ft of clear storage/.test(r)));
  assert.equal(find("crossing", "SYN0014P").level, "high");              // 70 ft pre-signal storage
  assert.equal(find("crossing", "SYN0001A").level, "high");
  assert.equal(find("structure", "20-SYNB0001").position, "under");        // railroad bridge
  assert.equal(find("structure", "20-SYNB0001").level, "high");            // 12'8"
  assert.equal(find("structure", "20-SYNB0004").position, "on");           // truss over a creek
  assert.equal(find("structure", "20-SYNB0002").level, "medium");          // 13'8" under I 135
  assert.ok(!a.items.some((i) => i.ref?.id === "20-SYNB0003"));
  const turns = flagged.filter((i) => i.kind === "turn");
  assert.deepEqual(turns.map((t) => [t.dir, t.level]), [["left", "low"], ["right", "high"]]);
  for (let i = 1; i < a.items.length; i++) assert.ok(a.items[i].along >= a.items[i - 1].along);

  // The bypass avoids all of it and is picked first.
  assert.equal(routes[1].analysis.counts.high, 0);
  assert.equal([...routes].sort(hazardOrder)[0], routes[1]);

  // A 12 ft straight truck fits under the 12'8" railroad bridge.
  const small = analyzeRoute(routes[0], data, { profile: "standard", heightIn: 144, vehicleFt: 35 });
  const rr = small.items.find((i) => i.ref?.id === "20-SYNB0001");
  assert.equal(rr.level, "low");
  // ...and fits in the 70 ft of storage past SYN0014P.
  const ps = small.items.find((i) => i.ref?.id === "SYN0014P");
  assert.equal(ps.storage.points, 0);
});
