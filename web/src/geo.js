// Geometry: distances, bearings, map tiles, and finding what lies on a route.
//
// Everything here is a pure function: it depends only on its arguments and
// changes nothing else. That makes it easy to test and safe to reuse.
//
// Conventions:
//   * A point is [lat, lon] in degrees. GeoJSON and OSRM use [lon, lat], so
//     anything read from them is swapped at the door (services.js,
//     routefile.js, turns.js).
//   * Distances are meters unless a name says otherwise.
//   * "along" means the distance traveled from the start of the route.
//   * "coords" is a route's line: an array of points.
//
// pipeline/railxing/geo.py is the Python version of haversine, bearing and
// tileKey. tileKey must match it exactly, because it is how the app works out
// the names of the files the pipeline wrote.

const EARTH_RADIUS_M = 6371008.8;
const RAD = Math.PI / 180;               // multiply degrees by this to get radians
const M_PER_DEG_LAT = 111000;            // roughly, anywhere on Earth
export const METERS_PER_MILE = 1609.344;
export const FT_PER_M = 3.28084;

// Degrees of longitude per degree of latitude for the same distance on the
// ground. Lines of longitude get closer together toward the poles, so it
// takes more of them. The 0.1 floor avoids dividing by almost zero there.
const lonStretch = (lat) => 1 / Math.max(0.1, Math.cos(lat * RAD));

// ---------------------------------------------------------------- distance

// Distance between two points, allowing for the Earth's curve. "Haversine" is
// the name of the standard formula for this.
export function haversine(a, b) {
  const dLat = (b[0] - a[0]) * RAD;
  const dLon = (b[1] - a[1]) * RAD;
  const s =
    Math.sin(dLat / 2) ** 2 +
    Math.cos(a[0] * RAD) * Math.cos(b[0] * RAD) * Math.sin(dLon / 2) ** 2;
  return 2 * EARTH_RADIUS_M * Math.asin(Math.min(1, Math.sqrt(s)));
}

// Distance from point p to the line segment a-b.
// Returns { d, t }: the distance, and where on the segment the nearest point
// is, from t = 0 (at a) to t = 1 (at b).
//
// Over a few miles the Earth is as good as flat, so we squash longitude to
// the same scale as latitude and use ordinary school geometry. That is much
// faster than curved math and accurate to well under 1% at this scale.
export function pointToSegment(p, a, b) {
  const k = Math.cos(((a[0] + b[0]) / 2) * RAD);
  const ax = a[1] * k, ay = a[0];
  const bx = b[1] * k, by = b[0];
  const px = p[1] * k, py = p[0];
  const dx = bx - ax, dy = by - ay;
  const len2 = dx * dx + dy * dy;
  // Drop a perpendicular from p onto the line, then clamp to the segment.
  let t = len2 ? ((px - ax) * dx + (py - ay) * dy) / len2 : 0;
  t = Math.max(0, Math.min(1, t));
  const nx = ax + t * dx, ny = ay + t * dy;
  const d = Math.hypot(px - nx, py - ny) * RAD * EARTH_RADIUS_M;
  return { d, t };
}

// ---------------------------------------------------------------- direction

// Compass direction from a to b: 0 is north, 90 east, 180 south, 270 west.
export function bearing(a, b) {
  const lat1 = a[0] * RAD, lat2 = b[0] * RAD, dLon = (b[1] - a[1]) * RAD;
  const y = Math.sin(dLon) * Math.cos(lat2);
  const x = Math.cos(lat1) * Math.sin(lat2) - Math.sin(lat1) * Math.cos(lat2) * Math.cos(dLon);
  return (Math.atan2(y, x) / RAD + 360) % 360;
}

// How far a change of bearing turns, and which way: -180 to 180, where
// positive is a right turn. The arithmetic handles wrapping past north, so
// going from 350 to 10 is a gentle +20, not -340.
export function signedDeflection(before, after) {
  return ((after - before + 540) % 360) - 180;
}

// The same without the direction: 0 is straight on, 180 is a U-turn.
export function deflection(before, after) {
  return Math.abs(signedDeflection(before, after));
}

// ---------------------------------------------------------------- positions along a line

// Distance traveled on reaching each point of the route. Working this out
// once lets later code look distances up instead of adding them up again.
export function cumulative(coords) {
  const out = new Float64Array(coords.length);
  for (let i = 1; i < coords.length; i++) out[i] = out[i - 1] + haversine(coords[i - 1], coords[i]);
  return out;
}

// The point reached after traveling distance d. cum comes from cumulative().
export function pointAt(coords, cum, d) {
  if (d <= 0) return coords[0];
  const n = coords.length - 1;
  if (d >= cum[n]) return coords[n];
  // Binary search: halve the range until lo and hi are the points either
  // side of d. A long route has tens of thousands of points.
  let lo = 0, hi = n;
  while (hi - lo > 1) {
    const mid = (lo + hi) >> 1;
    if (cum[mid] <= d) lo = mid; else hi = mid;
  }
  const segment = cum[hi] - cum[lo];
  const f = segment ? (d - cum[lo]) / segment : 0;
  const a = coords[lo], b = coords[hi];
  return [a[0] + (b[0] - a[0]) * f, a[1] + (b[1] - a[1]) * f];
}

// The reverse: distance traveled along a (short) line to the place nearest p.
export function alongLine(coords, p) {
  let nearest = Infinity, along = 0, traveled = 0;
  for (let i = 0; i < coords.length - 1; i++) {
    const length = haversine(coords[i], coords[i + 1]);
    const { d, t } = pointToSegment(p, coords[i], coords[i + 1]);
    if (d < nearest) {
      nearest = d;
      along = traveled + t * length;
    }
    traveled += length;
  }
  return along;
}

// ---------------------------------------------------------------- data tiles

// Name of the data tile holding a point, from the tile's south-west corner.
export function tileKey(lat, lon, deg = 1) {
  return `${Math.floor(lat / deg) * deg}_${Math.floor(lon / deg) * deg}`;
}

// Names of every data tile the route touches, or passes within bufferM of.
export function tilesForRoute(coords, deg = 1, bufferM = 100) {
  const keys = new Set();
  const padLat = bufferM / M_PER_DEG_LAT;
  // Add the tile of a point and of the points bufferM away on each side, so
  // that a crossing just over a tile boundary isn't missed.
  const add = (lat, lon) => {
    const padLon = padLat * lonStretch(lat);
    for (const dLat of [-padLat, 0, padLat])
      for (const dLon of [-padLon, 0, padLon]) keys.add(tileKey(lat + dLat, lon + dLon, deg));
  };
  for (let i = 0; i < coords.length; i++) {
    const a = coords[i];
    add(a[0], a[1]);
    const b = coords[i + 1];
    if (!b) break;
    // A long straight stretch may have no points for miles and could jump
    // clean over a tile, so also check places in between.
    const steps = Math.ceil(Math.max(Math.abs(b[0] - a[0]), Math.abs(b[1] - a[1])) / (deg / 4));
    for (let s = 1; s < steps; s++) {
      const f = s / steps;
      add(a[0] + (b[0] - a[0]) * f, a[1] + (b[1] - a[1]) * f);
    }
  }
  return [...keys];
}

// ---------------------------------------------------------------- matching records to a route

const GRID_DEG = 0.01; // grid cell size for the search below, about 1 km

// Finds the records (anything with .id, .la and .lo) close to the route.
//
// bufferM is how close counts: a number, or a function that gives a number
// for each record, limited to maxBufferM.
//
// Returns [{ record, offset, along }] in the order you would reach them.
// offset is meters from the route and along is meters from its start.
//
// Checking every record against every piece of the route could take hundreds
// of millions of steps. Instead we sort records into a grid, then for each
// piece of the route look only in the cells it passes through.
export function matchToRoute(coords, records, bufferM = 30, maxBufferM = 150) {
  if (coords.length < 2 || !records.length) return [];
  const perRecord = typeof bufferM === "function";
  const bufferOf = perRecord ? (r) => Math.min(maxBufferM, bufferM(r)) : () => bufferM;
  const reach = perRecord ? maxBufferM : bufferM; // the farthest we ever need to look

  const grid = new Map(); // "row,column" -> records in that cell
  for (const r of records) {
    const key = `${Math.floor(r.la / GRID_DEG)},${Math.floor(r.lo / GRID_DEG)}`;
    if (!grid.has(key)) grid.set(key, []);
    grid.get(key).push(r);
  }

  const cum = cumulative(coords);
  const padLat = reach / M_PER_DEG_LAT;
  const closest = new Map(); // record id -> its best match so far
  for (let i = 0; i < coords.length - 1; i++) {
    const a = coords[i], b = coords[i + 1];
    const segmentLength = cum[i + 1] - cum[i];

    // The block of grid cells around this piece of the route.
    const padLon = padLat * lonStretch(a[0]);
    const lat0 = Math.floor((Math.min(a[0], b[0]) - padLat) / GRID_DEG);
    const lat1 = Math.floor((Math.max(a[0], b[0]) + padLat) / GRID_DEG);
    const lon0 = Math.floor((Math.min(a[1], b[1]) - padLon) / GRID_DEG);
    const lon1 = Math.floor((Math.max(a[1], b[1]) + padLon) / GRID_DEG);

    for (let y = lat0; y <= lat1; y++) {
      for (let x = lon0; x <= lon1; x++) {
        for (const r of grid.get(`${y},${x}`) || []) {
          const { d, t } = pointToSegment([r.la, r.lo], a, b);
          if (d > bufferOf(r)) continue;
          // Neighboring pieces both come close to a record where they join.
          // Keeping only the closest reports it once.
          const best = closest.get(r.id);
          if (!best || d < best.offset) {
            closest.set(r.id, { record: r, offset: d, along: cum[i] + t * segmentLength });
          }
        }
      }
    }
  }
  return [...closest.values()].sort((p, q) => p.along - q.along);
}
