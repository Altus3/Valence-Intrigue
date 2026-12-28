// Tests for the building blocks: geometry, crossing scores and route files.
//
// Run every web test with `npm test`. Each test() is one example of how the
// code should behave, so these are also a good place to see how it is used.

import { test } from "node:test";
import assert from "node:assert/strict";
import { haversine, matchToRoute, pointToSegment, tilesForRoute } from "../src/geo.js";
import { parseRouteFile } from "../src/routefile.js";
import { alertsFor, effectiveLevel, effectiveScore, levelFor } from "../src/scoring.js";

// ---------------------------------------------------------------- geometry
test("haversine: one degree of latitude is ~111 km", () => {
  const d = haversine([37, -97], [38, -97]);
  assert.ok(Math.abs(d - 111195) < 200, d);
});

test("pointToSegment: perpendicular offset", () => {
  // 0.001 deg north of an east-west segment at 37N is ~111 m
  const { d, t } = pointToSegment([37.001, -97.0], [37, -97.01], [37, -96.99]);
  assert.ok(Math.abs(d - 111.2) < 1, d);
  assert.ok(Math.abs(t - 0.5) < 1e-9);
});

test("pointToSegment: clamps to endpoints", () => {
  const { t } = pointToSegment([37, -96.9], [37, -97.01], [37, -96.99]);
  assert.equal(t, 1);
});

test("tilesForRoute covers buffered tiles and long segments", () => {
  const keys = tilesForRoute([[37.5, -97.5], [37.5, -94.5]], 1, 100);
  for (const k of ["37_-98", "37_-97", "37_-96", "37_-95"]) assert.ok(keys.includes(k), k);
  const edge = tilesForRoute([[37.9995, -97.5], [37.9995, -97.4]], 1, 100);
  assert.ok(edge.includes("38_-98"), "buffer reaches the tile to the north");
});

test("matchToRoute keeps crossings in buffer, ordered along route", () => {
  const route = [[37, -97.1], [37, -97.0], [37.1, -97.0]];
  const crossings = [
    { id: "far", la: 37.01, lo: -97.05 },     // ~1.1 km off
    { id: "second", la: 37.05, lo: -97.0001 }, // on the northbound leg
    { id: "first", la: 37.0001, lo: -97.08 },  // ~11 m off the first leg
  ];
  const m = matchToRoute(route, crossings, 30);
  assert.deepEqual(m.map((x) => x.record.id), ["first", "second"]);
  assert.ok(m[0].offset < 15);
  assert.ok(m[1].along > m[0].along);
  // along: 0.1 deg lon at 37N (~8.88 km) + 0.05 deg lat (~5.56 km)
  assert.ok(Math.abs(m[1].along - 14440) < 100, m[1].along);
});

test("matchToRoute reports each crossing once", () => {
  const route = [[37, -97.1], [37, -97.0], [37, -97.1]]; // doubles back
  const m = matchToRoute(route, [{ id: "x", la: 37, lo: -97.05 }], 30);
  assert.equal(m.length, 1);
});

// ---------------------------------------------------------------- crossing scores
test("trailer profile: clearance counts half for standard trailers", () => {
  const sign = { cl: 40, sk: 0 };
  assert.equal(effectiveLevel(sign, "low"), "medium");
  assert.equal(effectiveLevel(sign, "standard"), "low");
  const strikes = { cl: 0, sk: 60 };
  assert.equal(effectiveLevel(strikes, "standard"), "high");
  assert.equal(levelFor(0), "none");
});

test("tight-turn and stop-past-tracks scores raise the level for every trailer", () => {
  const turn = { cl: 0, sk: 0, tu: 60 };
  assert.equal(effectiveLevel(turn, "low"), "high");
  assert.equal(effectiveLevel(turn, "standard"), "high");
  const storage = { cl: 0, sk: 0, sg: 40 };
  assert.equal(effectiveLevel(storage, "standard"), "medium");
  assert.deepEqual(alertsFor(storage, "standard"), ["storage"]);
});

test("two medium-or-worse hazards add 10, matching the pipeline", () => {
  assert.equal(effectiveScore({ cl: 0, sk: 0, tu: 30, sg: 30 }), 40);
  assert.equal(effectiveScore({ cl: 0, sk: 30, tu: 0, sg: 0 }), 30);
  assert.equal(effectiveScore({ cl: 80, sk: 0, tu: 0, sg: 0 }, "standard"), 40);
});

test("alertsFor lists each hazard type at medium or worse", () => {
  const c = { cl: 50, sk: 10, tu: 35, sg: 0 };
  assert.deepEqual(alertsFor(c, "low"), ["clearance", "turn"]);
  assert.deepEqual(alertsFor(c, "standard"), ["clearance", "turn"]);
  assert.deepEqual(alertsFor({ cl: 40 }, "standard"), []);
});

// ---------------------------------------------------------------- route files
test("parseRouteFile reads GPX tracks and GeoJSON lines", () => {
  const gpx = `<?xml version="1.0"?><gpx><trk><trkseg>
    <trkpt lat="37.1" lon="-97.1"></trkpt><trkpt lat="37.2" lon="-97.2"/></trkseg></trk></gpx>`;
  assert.deepEqual(parseRouteFile(gpx, "r.gpx"), [[37.1, -97.1], [37.2, -97.2]]);
  const gj = JSON.stringify({
    type: "FeatureCollection",
    features: [{ type: "Feature", geometry: { type: "LineString", coordinates: [[-97.1, 37.1], [-97.2, 37.2]] } }],
  });
  assert.deepEqual(parseRouteFile(gj, "r.geojson"), [[37.1, -97.1], [37.2, -97.2]]);
});
