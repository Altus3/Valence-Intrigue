// Stand-ins for the real router, so tests can run offline and always get the
// same answer. (Test data like this is called a "fixture".)
//
// osrmRoute() takes a simple description of a trip and produces a reply in the
// same shape as OSRM's:
//
//   legs: [{ name, ref?, type?, points: [[lat, lon], ...],
//            junctions?: [[lat, lon, number of roads that meet], ...] }]
//
// Each leg must start where the one before it ended.

import { bearing, haversine, signedDeflection } from "../src/geo.js";

const lonlat = ([lat, lon]) => [lon, lat];

// Total length of a line, in meters.
function length(points) {
  let d = 0;
  for (let i = 1; i < points.length; i++) d += haversine(points[i - 1], points[i]);
  return d;
}

// OSRM's word for a turn of this many degrees. Positive is to the right.
function modifier(signed) {
  const a = Math.abs(signed);
  if (a >= 150) return "uturn";
  const dir = signed > 0 ? "right" : "left";
  if (a >= 115) return `sharp ${dir}`;
  if (a >= 30) return dir;
  if (a >= 10) return `slight ${dir}`;
  return "straight";
}

export function osrmRoute(legs) {
  const steps = [];
  let prevBearing = null;
  for (let i = 0; i < legs.length; i++) {
    const leg = legs[i];
    const p = leg.points;
    const after = bearing(p[0], p[1]);
    const signed = prevBearing == null ? 0 : signedDeflection(prevBearing, after);
    steps.push({
      name: leg.name,
      ref: leg.ref || "",
      distance: length(p),
      geometry: { type: "LineString", coordinates: p.map(lonlat) },
      maneuver: {
        type: i === 0 ? "depart" : leg.type || "turn",
        modifier: i === 0 ? undefined : modifier(signed),
        location: lonlat(p[0]),
        bearing_before: prevBearing ?? 0,
        bearing_after: after,
      },
      intersections: [
        { location: lonlat(p[0]), bearings: i === 0 ? [after] : [0, 90, 180, 270] },
        ...(leg.junctions || []).map(([lat, lon, n]) => ({ location: [lon, lat], bearings: new Array(n).fill(0) })),
      ],
    });
    prevBearing = bearing(p[p.length - 2], p[p.length - 1]);
  }
  // OSRM always finishes with an "arrive" step that has no length.
  const last = legs[legs.length - 1].points.at(-1);
  steps.push({
    name: legs[legs.length - 1].name, distance: 0,
    geometry: { type: "LineString", coordinates: [lonlat(last), lonlat(last)] },
    maneuver: { type: "arrive", location: lonlat(last), bearing_before: prevBearing, bearing_after: 0 },
    intersections: [{ location: lonlat(last), bearings: [prevBearing] }],
  });
  const coords = [legs[0].points[0], ...legs.flatMap((l) => l.points.slice(1))];
  const distance = steps.reduce((d, s) => d + s.distance, 0);
  return {
    geometry: { type: "LineString", coordinates: coords.map(lonlat) },
    distance,
    duration: distance / 11, // ~25 mph
    legs: [{ steps }],
  };
}

// The demo trip through the sample data (see pipeline/sample/make_sample.py).
// Route A runs into nearly every kind of hazard. Route B goes around them all,
// so the app should recommend B.
export function sampleOsrmResponse() {
  const a = osrmRoute([
    { name: "Synthetic Rd", points: [[37.6501, -97.5], [37.6501, -97.3301]],
      junctions: [[37.6501, -97.40085, 3]] },           // 100 ft past crossing SYN0003C
    { name: "Synthetic Ave", points: [[37.6501, -97.3301], [37.6872, -97.3301]],
      junctions: [[37.6865, -97.3301, 4], [37.6858, -97.3301, 4]] }, // tight grid before the turn
    { name: "Synthetic Hump Rd", points: [[37.6872, -97.3301], [37.6872, -97.2]],
      junctions: [[37.6872, -97.3292, 4]] },
  ]);
  const b = osrmRoute([
    { name: "Synthetic South Rd", points: [[37.6501, -97.5], [37.62, -97.5]] },
    { name: "Synthetic Bypass", ref: "K 15", points: [[37.62, -97.5], [37.62, -97.2]] },
    { name: "Synthetic North Rd", points: [[37.62, -97.2], [37.6872, -97.2]] },
  ]);
  return { code: "Ok", routes: [a, b] };
}
