import { test } from "node:test";
import assert from "node:assert/strict";
import {
  haversine, pointToSegment, tilesForRoute, matchCrossings, effectiveLevel, levelFor,
} from "../src/geo.js";
import { parseRouteFile } from "../src/routefile.js";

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

test("matchCrossings keeps crossings in buffer, ordered along route", () => {
  const route = [[37, -97.1], [37, -97.0], [37.1, -97.0]];
  const crossings = [
    { id: "far", la: 37.01, lo: -97.05 },     // ~1.1 km off
    { id: "second", la: 37.05, lo: -97.0001 }, // on the northbound leg
    { id: "first", la: 37.0001, lo: -97.08 },  // ~11 m off the first leg
  ];
  const m = matchCrossings(route, crossings, 30);
  assert.deepEqual(m.map((x) => x.crossing.id), ["first", "second"]);
  assert.ok(m[0].offset < 15);
  assert.ok(m[1].along > m[0].along);
  // along: 0.1 deg lon at 37N (~8.88 km) + 0.05 deg lat (~5.56 km)
  assert.ok(Math.abs(m[1].along - 14440) < 100, m[1].along);
});

test("matchCrossings reports each crossing once", () => {
  const route = [[37, -97.1], [37, -97.0], [37, -97.1]]; // doubles back
  const m = matchCrossings(route, [{ id: "x", la: 37, lo: -97.05 }], 30);
  assert.equal(m.length, 1);
});

test("trailer profile: clearance counts half for standard trailers", () => {
  const sign = { cl: 40, sk: 0 };
  assert.equal(effectiveLevel(sign, "low"), "medium");
  assert.equal(effectiveLevel(sign, "standard"), "low");
  const strikes = { cl: 0, sk: 60 };
  assert.equal(effectiveLevel(strikes, "standard"), "high");
  assert.equal(levelFor(0), "none");
});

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
