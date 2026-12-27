// Puts it all together: every hazard for this truck on one route, in the
// order the driver will meet them.
//
// This file asks each specialist module for its opinion and gathers the
// answers into one list of items. There are three kinds:
//
//   crossing   a rail crossing           (scoring.js, storage.js)
//   structure  a low bridge or overpass  (structures.js)
//   turn       a hard turn               (turns.js)
//
// Each item has at least { kind, along, location, level, tags, reasons }, so
// the screen can list them all in the same way.
//
// `opts` describes the truck, as entered in the form:
//   { profile: "low" or "standard", heightIn, vehicleFt }

import { FT_PER_M, matchToRoute } from "./geo.js";
import { ALERT_LABEL, MEDIUM_SCORE, alertsFor, effectiveLevel } from "./scoring.js";
import { assessStorage, inventoryStoragePoints } from "./storage.js";
import { assessStructure, describe, feetInches, routePosition } from "./structures.js";
import { namesAt, nextJunction, routeJunctions, turnsFromGeometry, turnsFromSteps } from "./turns.js";

// A crossing counts as on the route if it is within this distance of it. Any
// more and we would pick up crossings on parallel streets.
export const ROUTE_BUFFER_M = 30;
// Bridges get a little more, because each is mapped as one point that may be
// some way from where the route passes.
const STRUCTURE_BUFFER_M = 40;

export const KINDS = ["crossing", "structure", "turn"];

// ---------------------------------------------------------------- without a route
// For markers on the map. We don't know which way the truck is going, so
// these use only what holds in any direction.

export function crossingLevel(c, opts) {
  return effectiveLevel({ ...c, sg: inventoryStoragePoints(c, opts.vehicleFt) }, opts.profile);
}

export function structureLevel(s, opts) {
  return assessStructure(s, opts.heightIn, "unknown").level;
}

// ---------------------------------------------------------------- along a route

// Find every hazard on a route.
//
//   route  { coords, steps, junctions }: steps and junctions come from
//          normalizeSteps() and are empty for an imported route
//   data   { crossings, structures }: records from the tiles the route touches
//
// Returns { items, counts, byKind, crossingsOnRoute }. items includes
// crossings with no hazards, so the app can say how many it checked.
export function analyzeRoute(route, data, opts) {
  const hasSteps = route.steps && route.steps.length > 1;
  const turns = hasSteps
    ? turnsFromSteps(route.steps, route.junctions, opts.vehicleFt)
    : turnsFromGeometry(route.coords);
  const junctions = routeJunctions(route.steps || [], route.junctions || [], hasSteps ? [] : turns);

  const crossings = matchToRoute(route.coords, data.crossings, ROUTE_BUFFER_M)
    .map((match) => crossingItem(match, junctions, opts));

  // A long bridge's point may be far from its ends, so allow half its length.
  const structures = matchToRoute(
    route.coords, data.structures || [], (s) => Math.max(STRUCTURE_BUFFER_M, (s.m || 0) / 2),
  )
    .map((match) => structureItem(match, hasSteps ? namesAt(route.steps, match.along) : [], opts))
    .filter((item) => item.level !== "none");

  const items = [...crossings, ...structures, ...turns.map((t) => ({ ...t, tags: ["Tight turn"] }))];
  items.sort((a, b) => a.along - b.along);
  return { items, ...countHazards(items), crossingsOnRoute: crossings.length };
}

function crossingItem({ record: c, along }, junctions, opts) {
  const next = nextJunction(junctions, along);
  const storage = assessStorage(
    c, opts.vehicleFt, next && { distanceFt: (next.along - along) * FT_PER_M, turns: next.turns },
  );
  // Replace the pipeline's storage score with ours, which knows this truck
  // and this route.
  const rescored = { ...c, sg: storage.points };
  return {
    kind: "crossing",
    along,
    location: [c.la, c.lo],
    level: effectiveLevel(rescored, opts.profile),
    ref: c,
    tags: alertsFor(rescored, opts.profile).map((key) => ALERT_LABEL[key]),
    reasons: [...(c.r || []), ...storage.reasons],
    storage,
  };
}

function structureItem({ record: s, along }, roadNames, opts) {
  const position = routePosition(s, roadNames);
  const { level, clear, reasons } = assessStructure(s, opts.heightIn, position);
  return {
    kind: "structure",
    along,
    location: [s.la, s.lo],
    level,
    ref: s,
    tags: level === "none" ? [] : [`${feetInches(clear)} clearance`],
    title: describe(s),
    reasons,
    position,
  };
}

// Totals for the route cards: by level, and by kind of hazard.
function countHazards(items) {
  const counts = { high: 0, medium: 0, low: 0, none: 0 };
  // storage is a subset of crossing, counted separately because it is the
  // hazard drivers are least likely to expect.
  const byKind = { crossing: 0, structure: 0, turn: 0, storage: 0 };
  for (const item of items) {
    counts[item.level]++;
    if (item.level !== "none") byKind[item.kind]++;
    if (item.kind === "crossing" && item.storage.points >= MEDIUM_SCORE) byKind.storage++;
  }
  return { counts, byKind };
}

// Sorts routes from best to worst: fewest high hazards, then fewest medium,
// then the quickest. (`||` moves on to the next test when one is a tie, which
// gives 0.) Imported routes have no duration, so they compare by distance.
export function hazardOrder(a, b) {
  return a.analysis.counts.high - b.analysis.counts.high ||
    a.analysis.counts.medium - b.analysis.counts.medium ||
    (a.duration ?? a.distance) - (b.duration ?? b.distance);
}
