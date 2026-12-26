// Everything that can go wrong for a truck along one route, in travel order.
//
// Item kinds:
//   crossing   - rail crossing: hang-up risk, strike history, turn at the
//                crossing, stop past the tracks (short clear storage)
//   structure  - bridge or overpass with a low vertical clearance
//   turn       - turn a tractor-trailer will struggle to make

import { ALERT_LABEL, alertsFor, effectiveLevel, matchCrossings } from "./geo.js";
import { assessStorage, inventoryStoragePoints } from "./storage.js";
import { assessStructure, describe, feetInches, routePosition } from "./structures.js";
import { namesAt, nextJunction, routeJunctions, turnsFromGeometry, turnsFromSteps } from "./turns.js";

export const ROUTE_BUFFER_M = 30;
export const RANK = { none: 0, low: 1, medium: 2, high: 3 };
export const KINDS = ["crossing", "structure", "turn"];

// A crossing's level off-route (map markers): no direction is known, so
// storage comes from the pipeline's score alone, re-rated for this rig.
export function crossingLevel(c, opts) {
  return effectiveLevel({ ...c, sg: inventoryStoragePoints(c, opts.vehicleFt) }, opts.profile);
}

export function structureLevel(s, opts) {
  return assessStructure(s, opts.heightIn, "unknown").level;
}

// Alert labels (medium or worse), with storage as rated for this rig and route.
function crossingTags(c, opts, storagePoints) {
  return alertsFor({ ...c, sg: storagePoints }, opts.profile).map((k) => ALERT_LABEL[k]);
}

// route: { coords, steps (normalized), junctions }; data: { crossings, structures }
// opts: { profile, heightIn, vehicleFt }
export function analyzeRoute(route, data, opts) {
  const items = [];
  const hasSteps = route.steps && route.steps.length > 1;
  const turns = hasSteps
    ? turnsFromSteps(route.steps, route.junctions, opts.vehicleFt)
    : turnsFromGeometry(route.coords);
  const junctions = routeJunctions(route.steps || [], route.junctions || [], hasSteps ? [] : turns);

  const crossings = matchCrossings(route.coords, data.crossings, ROUTE_BUFFER_M);
  for (const m of crossings) {
    const c = m.crossing;
    const j = nextJunction(junctions, m.along);
    const junction = j && { distanceFt: (j.along - m.along) * 3.28084, turns: j.turns };
    const storage = assessStorage(c, opts.vehicleFt, junction);
    const level = effectiveLevel({ ...c, sg: storage.points }, opts.profile);
    items.push({
      kind: "crossing",
      along: m.along,
      location: [c.la, c.lo],
      level,
      ref: c,
      tags: crossingTags(c, opts, storage.points),
      reasons: [...(c.r || []), ...storage.reasons],
      storage,
    });
  }

  const structures = matchCrossings(route.coords, data.structures || [], (s) => Math.max(40, (s.m || 0) / 2));
  for (const m of structures) {
    const s = m.crossing;
    const position = routePosition(s, hasSteps ? namesAt(route.steps, m.along) : []);
    const a = assessStructure(s, opts.heightIn, position);
    if (a.level === "none") continue;
    items.push({
      kind: "structure",
      along: m.along,
      location: [s.la, s.lo],
      level: a.level,
      ref: s,
      tags: [`${feetInches(a.clear)} clearance`],
      title: describe(s),
      reasons: a.reasons,
      position,
    });
  }

  for (const t of turns) items.push({ ...t, tags: ["Tight turn"] });

  items.sort((a, b) => a.along - b.along);
  const counts = { high: 0, medium: 0, low: 0, none: 0 };
  const byKind = { crossing: 0, structure: 0, turn: 0, storage: 0 };
  for (const it of items) {
    counts[it.level]++;
    if (it.level !== "none") byKind[it.kind]++;
    if (it.kind === "crossing" && it.storage.points >= 25) byKind.storage++;
  }
  return { items, counts, byKind, crossingsOnRoute: crossings.length };
}

// Fewest serious hazards first, then the faster route.
export function hazardOrder(a, b) {
  return a.analysis.counts.high - b.analysis.counts.high ||
    a.analysis.counts.medium - b.analysis.counts.medium ||
    (a.duration ?? a.distance) - (b.duration ?? b.distance);
}
