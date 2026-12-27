// Low bridges and overpasses (from the FHWA National Bridge Inventory, or NBI).
//
// A structure record from the pipeline looks like this. Clearances are in
// inches, and missing means unknown or unlimited:
//
//   { id, la, lo,
//     u   clearance for traffic going under it
//     o   clearance for traffic driving over it, such as through a truss
//     c   what it carries, such as "I 135"
//     x   what it crosses, such as "MAIN ST"
//     ur  route numbers passing underneath, such as ["US 54"]
//     m } length in meters
//
// The hard part is knowing whether the route goes UNDER the bridge or OVER
// it. On a flat map both look the same, yet a low underpass is no concern to
// a truck driving across the top. So we compare road names: if the route is
// on "MAIN ST" and the bridge crosses "MAIN ST", we must be going under it.

// Words that say nothing about which road it is. "MAIN ST" and "ELM ST" share
// "ST", but they aren't the same road.
const GENERIC_WORDS = new Set([
  "ST", "STREET", "RD", "ROAD", "AVE", "AVENUE", "HWY", "HIGHWAY", "BLVD", "DR", "DRIVE", "LN", "LANE",
  "N", "S", "E", "W", "NORTH", "SOUTH", "EAST", "WEST", "THE", "AND", "OVER", "UNDER", "OF", "AT",
  "US", "SR", "SH", "CR", "STATE", "ROUTE", "RT", "INTERSTATE", "IH", "I", "COUNTY", "PKWY", "WAY",
  "FWY", "EXPY", "TRL", "CT", "PL", "CIR", "TER", "BYPASS", "BUS", "OLD", "NEW",
]);

// Railroads and waterways give away what a bridge carries or crosses.
const RAIL = /\b(RR|R\.R\.|RAILROAD|RAILWAY|RY|BNSF|UPRR|UP RR|CSX|CSXT|NS|NORFOLK SOUTHERN|AMTRAK|KCS|CN|CPKC|CP RAIL|UNION PACIFIC|SPUR)\b/;
const WATER = /\b(CREEK|RIVER|BRANCH|BAYOU|CANAL|DRAIN|DITCH|WASH|LAKE|STREAM|SLOUGH|BROOK|ARROYO|CHANNEL|TRIB)\b/;

// ---------------------------------------------------------------- under or over?

// Pull the parts of a road name worth comparing out of some text.
// "US 81 & BROADWAY AVE" -> numbers {81}, words {BROADWAY}
function nameParts(text) {
  const t = String(text || "").toUpperCase().replace(/[^A-Z0-9 ]/g, " ");
  const numbers = new Set(t.match(/\b\d{1,4}[A-Z]?\b/g) || []);
  const words = new Set(
    t.split(/\s+/).filter((w) => w.length >= 3 && !GENERIC_WORDS.has(w) && !/^\d/.test(w)),
  );
  return { numbers, words };
}

// How alike two names are. A shared route number is stronger evidence than a
// shared word, so it counts double.
function similarity(a, b) {
  let score = 0;
  for (const n of a.numbers) if (b.numbers.has(n)) score += 2;
  for (const w of a.words) if (b.words.has(w)) score += 1;
  return score;
}

// Does the route go "under" the structure, or is it "on" it? "unknown" if we
// can't tell. routeNames are the roads the route uses near the structure.
export function routePosition(s, routeNames = []) {
  const carried = String(s.c || "").toUpperCase();
  const crossed = String(s.x || "").toUpperCase();
  const refsUnder = s.ur || [];

  // Trucks don't drive on railroad bridges, so we must be under it. Nor do
  // they drive in creeks, so if that is all the bridge crosses, we're on it.
  if (RAIL.test(carried)) return "under";
  if (WATER.test(crossed) && !refsUnder.length) return "on";

  if (!routeNames.length) return "unknown";
  const route = nameParts(routeNames.join(" "));
  const on = similarity(route, nameParts(carried));
  const under = similarity(route, nameParts(`${crossed} ${refsUnder.join(" ")}`));
  if (on > under) return "on";
  if (under > on) return "under";
  return "unknown";
}

// ---------------------------------------------------------------- is it too low?

// 152 -> 12′8″. Always rounds down, which is the safe direction for a bridge.
export function feetInches(inches) {
  const total = Math.floor(inches);
  return `${Math.floor(total / 12)}′${total % 12}″`;
}

// Compare a clearance with the height of the load, both in inches. A bridge
// that is only just high enough is still flagged: roads get resurfaced, snow
// builds up, and trailers bounce.
export function levelForClearance(clearIn, heightIn) {
  if (clearIn == null) return "none";
  if (clearIn < heightIn) return "high";
  if (clearIn < heightIn + 6) return "medium";
  if (clearIn < heightIn + 12) return "low";
  return "none";
}

// The clearance that applies, or null. When we can't tell whether the route
// goes over or under, assume the worse of the two.
function applicableClearance(s, position) {
  if (position === "under") return s.u ?? null;
  if (position === "on") return s.o ?? null;
  const known = [s.u, s.o].filter((v) => v != null);
  return known.length ? Math.min(...known) : null;
}

const CLEARANCE_TEXT = {
  on: (clear) => `Overhead clearance on the bridge is ${clear}`,
  under: (clear) => `Clearance under the structure is ${clear}`,
  unknown: (clear) => `Lowest recorded clearance ${clear} (could not tell if the route goes over or under)`,
};

// Rate one structure for a load heightIn inches tall. position comes from
// routePosition(). Returns { level, clear, position, reasons }.
export function assessStructure(s, heightIn, position = "unknown") {
  const clear = applicableClearance(s, position);
  const level = levelForClearance(clear, heightIn);
  if (level === "none") return { level, clear, position, reasons: [] };

  const gap = clear - heightIn;
  const reasons = [
    `${CLEARANCE_TEXT[position](feetInches(clear))}; your load is ${feetInches(heightIn)}`,
    gap < 0
      ? `About ${Math.ceil(-gap)} in too low: do not attempt`
      : `Only about ${Math.floor(gap)} in to spare: resurfacing, snow and suspension bounce can eat that`,
  ];
  return { level, clear, position, reasons };
}

// A title for the structure, such as "I 135 over MAIN ST".
export function describe(s) {
  const carried = s.c || "Structure";
  return s.x ? `${carried} over ${s.x}` : carried;
}
