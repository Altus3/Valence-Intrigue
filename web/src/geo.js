// Geometry for matching crossings to a route. Pure functions, no DOM.
// Coordinates are [lat, lon] in degrees; distances are meters.

const R = 6371008.8;
const RAD = Math.PI / 180;
export const METERS_PER_MILE = 1609.344;

export function haversine(a, b) {
  const dLat = (b[0] - a[0]) * RAD;
  const dLon = (b[1] - a[1]) * RAD;
  const s =
    Math.sin(dLat / 2) ** 2 +
    Math.cos(a[0] * RAD) * Math.cos(b[0] * RAD) * Math.sin(dLon / 2) ** 2;
  return 2 * R * Math.asin(Math.min(1, Math.sqrt(s)));
}

// Distance from point p to segment a-b, using a local flat projection
// centred on the segment (accurate to well under 1% at these scales).
// Returns { d, t } where t in [0,1] is the position of the nearest point.
export function pointToSegment(p, a, b) {
  const k = Math.cos(((a[0] + b[0]) / 2) * RAD);
  const ax = a[1] * k, ay = a[0];
  const bx = b[1] * k, by = b[0];
  const px = p[1] * k, py = p[0];
  const dx = bx - ax, dy = by - ay;
  const len2 = dx * dx + dy * dy;
  let t = len2 ? ((px - ax) * dx + (py - ay) * dy) / len2 : 0;
  t = Math.max(0, Math.min(1, t));
  const nx = ax + t * dx, ny = ay + t * dy;
  const d = Math.hypot(px - nx, py - ny) * RAD * R;
  return { d, t };
}

export function tileKey(lat, lon, deg = 1) {
  return `${Math.floor(lat / deg) * deg}_${Math.floor(lon / deg) * deg}`;
}

// Every data tile within bufferM of the route.
export function tilesForRoute(coords, deg = 1, bufferM = 100) {
  const keys = new Set();
  const padLat = bufferM / 111000;
  const add = (lat, lon) => {
    const padLon = padLat / Math.max(0.1, Math.cos(lat * RAD));
    for (const dLat of [-padLat, 0, padLat])
      for (const dLon of [-padLon, 0, padLon]) keys.add(tileKey(lat + dLat, lon + dLon, deg));
  };
  for (let i = 0; i < coords.length; i++) {
    const a = coords[i];
    add(a[0], a[1]);
    const b = coords[i + 1];
    if (!b) break;
    // Long straight segments can skip over a tile; sample along them.
    const steps = Math.ceil(Math.max(Math.abs(b[0] - a[0]), Math.abs(b[1] - a[1])) / (deg / 4));
    for (let s = 1; s < steps; s++) {
      const f = s / steps;
      add(a[0] + (b[0] - a[0]) * f, a[1] + (b[1] - a[1]) * f);
    }
  }
  return [...keys];
}

// Cumulative distance along the route at each vertex.
export function cumulative(coords) {
  const out = new Float64Array(coords.length);
  for (let i = 1; i < coords.length; i++) out[i] = out[i - 1] + haversine(coords[i - 1], coords[i]);
  return out;
}

// Points (records with .id/.la/.lo) within a buffer of the route, ordered
// by distance along it. bufferM is a number, or a function of the record
// (capped at maxBufferM). Returns
// [{ crossing, offset (m from route), along (m from start) }].
export function matchCrossings(coords, crossings, bufferM = 30, maxBufferM = 150) {
  const bufferOf = typeof bufferM === "function" ? (c) => Math.min(maxBufferM, bufferM(c)) : () => bufferM;
  const reach = typeof bufferM === "function" ? maxBufferM : bufferM;
  if (coords.length < 2 || !crossings.length) return [];
  const cell = 0.01; // ~1 km grid for the candidate lookup
  const grid = new Map();
  for (const c of crossings) {
    const k = `${Math.floor(c.la / cell)},${Math.floor(c.lo / cell)}`;
    let list = grid.get(k);
    if (!list) grid.set(k, (list = []));
    list.push(c);
  }
  const cum = cumulative(coords);
  const best = new Map(); // id -> match
  const padLat = reach / 111000;
  for (let i = 0; i < coords.length - 1; i++) {
    const a = coords[i], b = coords[i + 1];
    const padLon = padLat / Math.max(0.1, Math.cos(a[0] * RAD));
    const lat0 = Math.floor((Math.min(a[0], b[0]) - padLat) / cell);
    const lat1 = Math.floor((Math.max(a[0], b[0]) + padLat) / cell);
    const lon0 = Math.floor((Math.min(a[1], b[1]) - padLon) / cell);
    const lon1 = Math.floor((Math.max(a[1], b[1]) + padLon) / cell);
    const segLen = cum[i + 1] - cum[i];
    for (let y = lat0; y <= lat1; y++) {
      for (let x = lon0; x <= lon1; x++) {
        const list = grid.get(`${y},${x}`);
        if (!list) continue;
        for (const c of list) {
          const { d, t } = pointToSegment([c.la, c.lo], a, b);
          if (d > bufferOf(c)) continue;
          const prev = best.get(c.id);
          if (!prev || d < prev.offset) {
            best.set(c.id, { crossing: c, offset: d, along: cum[i] + t * segLen });
          }
        }
      }
    }
  }
  return [...best.values()].sort((p, q) => p.along - q.along);
}

// Risk thresholds, kept in step with pipeline/railxing/scoring.py LEVELS.
export function levelFor(score) {
  if (score >= 50) return "high";
  if (score >= 25) return "medium";
  if (score >= 1) return "low";
  return "none";
}

// The trailer profile changes how much clearance evidence counts.
// "low": lowboy, drop deck, car hauler, moving van. Full clearance weight.
// "standard": a typical dry van or reefer. Clearance counts half.
// Tight-turn (tu) and stop-after-tracks (sg) scores apply to every semi.
// Kept in step with pipeline/railxing/scoring.py combine().
export function effectiveScore(c, profile = "low") {
  const clearance = profile === "low" ? c.cl || 0 : (c.cl || 0) / 2;
  const scores = [clearance, c.sk || 0, c.tu || 0, c.sg || 0];
  let s = Math.max(...scores);
  if (scores.filter((x) => x >= 25).length >= 2) s = Math.min(100, s + 10);
  return Math.round(s);
}

export function effectiveLevel(c, profile = "low") {
  return levelFor(effectiveScore(c, profile));
}

// Initial bearing from a to b, degrees clockwise from north.
export function bearing(a, b) {
  const f1 = a[0] * RAD, f2 = b[0] * RAD, dl = (b[1] - a[1]) * RAD;
  const y = Math.sin(dl) * Math.cos(f2);
  const x = Math.cos(f1) * Math.sin(f2) - Math.sin(f1) * Math.cos(f2) * Math.cos(dl);
  return (Math.atan2(y, x) / RAD + 360) % 360;
}

// How far a heading change turns: 0 = straight on, 180 = U-turn.
export function deflection(before, after) {
  return Math.abs(((after - before + 540) % 360) - 180);
}

// Signed: positive = right turn, negative = left.
export function signedDeflection(before, after) {
  return ((after - before + 540) % 360) - 180;
}

// The point at distance d along the route (cum from cumulative()).
export function pointAt(coords, cum, d) {
  if (d <= 0) return coords[0];
  const n = coords.length - 1;
  if (d >= cum[n]) return coords[n];
  let lo = 0, hi = n;
  while (hi - lo > 1) {
    const mid = (lo + hi) >> 1;
    if (cum[mid] <= d) lo = mid; else hi = mid;
  }
  const seg = cum[hi] - cum[lo];
  const f = seg ? (d - cum[lo]) / seg : 0;
  const a = coords[lo], b = coords[hi];
  return [a[0] + (b[0] - a[0]) * f, a[1] + (b[1] - a[1]) * f];
}

// Distance along a (short) line to the point on it nearest p.
export function alongLine(coords, p) {
  let best = Infinity, along = 0, run = 0;
  for (let i = 0; i < coords.length - 1; i++) {
    const seg = haversine(coords[i], coords[i + 1]);
    const { d, t } = pointToSegment(p, coords[i], coords[i + 1]);
    if (d < best) { best = d; along = run + t * seg; }
    run += seg;
  }
  return coords.length < 2 ? 0 : along;
}

export const FT_PER_M = 3.28084;

// Alert types a crossing raises, for labels and route counts. An alert
// counts once its own score reaches medium (25). "Hang-up risk" is the
// crossing's own low ground clearance (humps); low bridges are separate.
export const ALERTS = [
  { key: "clearance", label: "Hang-up risk", score: (c, p) => (p === "low" ? c.cl || 0 : (c.cl || 0) / 2) },
  { key: "strike", label: "Strike history", score: (c) => c.sk || 0 },
  { key: "turn", label: "Turn at crossing", score: (c) => c.tu || 0 },
  { key: "storage", label: "Stop past tracks", score: (c) => c.sg || 0 },
];

export function alertsFor(c, profile = "low") {
  return ALERTS.filter((a) => a.score(c, profile) >= 25).map((a) => a.key);
}

export const ALERT_LABEL = Object.fromEntries(ALERTS.map((a) => [a.key, a.label]));
