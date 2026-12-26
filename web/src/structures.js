// Low bridges and overpasses (FHWA National Bridge Inventory).
//
// A structure record: { id, la, lo, u (under clearance, in), o (over
// clearance, in), c (facility carried), x (features intersected),
// ur (route refs underneath), m (length, m) }.
//
// The hard part is knowing whether the route passes UNDER the structure
// (under clearance applies) or drives OVER it (only a truss or other
// overhead member matters). A map point cannot say, so this compares the
// route's road names and numbers near the structure with what the NBI says
// the structure carries and crosses.

const STOP = new Set([
  "ST", "STREET", "RD", "ROAD", "AVE", "AVENUE", "HWY", "HIGHWAY", "BLVD", "DR", "DRIVE", "LN", "LANE",
  "N", "S", "E", "W", "NORTH", "SOUTH", "EAST", "WEST", "THE", "AND", "OVER", "UNDER", "OF", "AT",
  "US", "SR", "SH", "CR", "STATE", "ROUTE", "RT", "INTERSTATE", "IH", "I", "COUNTY", "PKWY", "WAY",
  "FWY", "EXPY", "TRL", "CT", "PL", "CIR", "TER", "BYPASS", "BUS", "OLD", "NEW",
]);
const RAIL = /\b(RR|R\.R\.|RAILROAD|RAILWAY|RY|BNSF|UPRR|UP RR|CSX|CSXT|NS|NORFOLK SOUTHERN|AMTRAK|KCS|CN|CPKC|CP RAIL|UNION PACIFIC|SPUR)\b/;
const WATER = /\b(CREEK|RIVER|BRANCH|BAYOU|CANAL|DRAIN|DITCH|WASH|LAKE|STREAM|SLOUGH|BROOK|ARROYO|CHANNEL|TRIB)\b/;

function tokens(text) {
  const t = String(text || "").toUpperCase().replace(/[^A-Z0-9 ]/g, " ");
  const numbers = new Set(t.match(/\b\d{1,4}[A-Z]?\b/g) || []);
  const words = new Set(t.split(/\s+/).filter((w) => w.length >= 3 && !STOP.has(w) && !/^\d/.test(w)));
  return { numbers, words };
}

function overlap(a, b) {
  let n = 0;
  for (const x of a.numbers) if (b.numbers.has(x)) n += 2;
  for (const w of a.words) if (b.words.has(w)) n += 1;
  return n;
}

// routeNames: road names and refs the route uses near the structure.
// Returns "under", "on" or "unknown".
export function routePosition(s, routeNames = []) {
  const carried = String(s.c || "").toUpperCase();
  // A railroad bridge cannot carry the route; a bridge over a creek cannot have it underneath.
  if (RAIL.test(carried)) return "under";
  if (WATER.test(String(s.x || "").toUpperCase()) && !(s.ur || []).length) return "on";
  if (!routeNames.length) return "unknown";
  const route = tokens(routeNames.join(" "));
  const on = overlap(route, tokens(carried));
  const under = overlap(route, tokens(`${s.x || ""} ${(s.ur || []).join(" ")}`));
  if (on > under) return "on";
  if (under > on) return "under";
  return "unknown";
}

export function feetInches(inches) {
  const total = Math.floor(inches);
  return `${Math.floor(total / 12)}′${total % 12}″`;
}

export function levelForClearance(clearIn, heightIn) {
  if (clearIn == null) return "none";
  if (clearIn < heightIn) return "high";
  if (clearIn < heightIn + 6) return "medium";
  if (clearIn < heightIn + 12) return "low";
  return "none";
}

// position: "under" | "on" | "unknown" (unknown: be conservative, use the
// lowest clearance that could apply).
export function assessStructure(s, heightIn, position = "unknown") {
  let clear = null;
  if (position === "under") clear = s.u ?? null;
  else if (position === "on") clear = s.o ?? null;
  else {
    const vals = [s.u, s.o].filter((v) => v != null);
    clear = vals.length ? Math.min(...vals) : null;
  }
  const level = levelForClearance(clear, heightIn);
  const reasons = [];
  if (level !== "none") {
    const what = position === "on"
      ? `Overhead clearance on the bridge is ${feetInches(clear)}`
      : position === "under"
        ? `Clearance under the structure is ${feetInches(clear)}`
        : `Lowest recorded clearance ${feetInches(clear)} (could not tell if the route goes over or under)`;
    const gap = clear - heightIn;
    reasons.push(`${what}; your load is ${feetInches(heightIn)}`);
    reasons.push(gap < 0
      ? `About ${Math.ceil(-gap)} in too low: do not attempt`
      : `Only about ${Math.floor(gap)} in to spare: resurfacing, snow and suspension bounce can eat that`);
  }
  return { level, clear, position, reasons };
}

export function describe(s) {
  const carried = s.c ? `${s.c}` : "Structure";
  return s.x ? `${carried} over ${s.x}` : carried;
}
