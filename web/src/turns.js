// Two things we learn from a route's turn-by-turn directions:
//
//   1. which turns are hard for a tractor-trailer
//   2. where the intersections are, which storage.js needs in order to tell
//      whether there is room to stop after a crossing
//
// No national dataset records how tight each corner is, so we judge a turn by
// its angle and surroundings. The classic trouble spot is a right turn
// between two small streets in a tight grid, where the trailer cuts the
// corner over curbs, signs and cars. U-turns and sharp hairpins are worse.
//
// Routes come in two forms. The router gives us *steps* with street names and
// intersections. An imported file is just a line, so the angle is all we have.
//
// Router terms (from OSRM, the routing service we use):
//   step      one instruction and the road that follows it
//   maneuver  the turn at the start of a step
//   modifier  its rough direction, such as "right" or "uturn"

import { alongLine, bearing, cumulative, deflection, pointAt, signedDeflection } from "./geo.js";

// Maneuvers that don't involve turning at an intersection.
const NOT_TURNS = new Set(["depart", "arrive", "new name", "notification", "merge", "exit roundabout", "exit rotary"]);
// Ramps are built for trucks, so an ordinary bend on one isn't flagged.
const RAMPS = new Set(["on ramp", "off ramp", "fork"]);
const ROUNDABOUTS = new Set(["roundabout", "rotary", "roundabout turn"]);

// How far the road's direction changes, in degrees. 90 is a square corner.
const U_TURN_DEG = 150;
const SHARP_DEG = 115;
const TURN_DEG = 60;
const SLIGHT_TURN_DEG = 30;

const DENSE_RADIUS_M = 120;     // two other intersections this close make a "tight grid"
const SAME_JUNCTION_M = 10;     // closer than this is the turn's own intersection
const SHORT_VEHICLE_FT = 50;    // trucks shorter than this get around corners more easily
const INTERSECTION_LEGS = 3;    // roads meeting at a point; two is just a bend

const flip = ([lon, lat]) => [lat, lon];
const sideOf = (signedDeg) => (signedDeg > 0 ? "right" : "left");
const capitalized = { right: "Right", left: "Left" };

// ---------------------------------------------------------------- reading the router's steps

// Convert OSRM's steps into the simpler form that the rest of the app uses:
//
//   steps:     [{ along, location, type, modifier, before, after, name, ref, length }]
//   junctions: [{ along, location, legs }]   every intersection passed
//
// before and after are the bearings into and out of the maneuver. ref is a
// route number, such as "US 81".
export function normalizeSteps(osrmSteps = []) {
  const steps = [];
  const junctions = [];
  let along = 0; // where the current step starts
  for (const step of osrmSteps) {
    const maneuver = step.maneuver || {};
    const line = (step.geometry?.coordinates || []).map(flip);
    const length = step.distance || 0;
    steps.push({
      along,
      location: maneuver.location ? flip(maneuver.location) : line[0],
      type: maneuver.type,
      modifier: maneuver.modifier || "",
      before: maneuver.bearing_before,
      after: maneuver.bearing_after,
      name: step.name || "",
      ref: step.ref || "",
      length,
    });
    for (const intersection of step.intersections || []) {
      const location = flip(intersection.location);
      junctions.push({
        along: along + alongLine(line, location),
        location,
        legs: (intersection.bearings || []).length, // one bearing for each road that meets here
      });
    }
    along += length;
  }
  return { steps, junctions };
}

// Names and route numbers of the roads in use around a point on the route.
// The window allows for the point falling right where one road becomes another.
export function namesAt(steps, along, windowM = 60) {
  const names = new Set();
  for (const step of steps) {
    const end = step.along + step.length;
    if (along > end + windowM || along < step.along - windowM) continue;
    if (step.name) names.add(step.name);
    if (step.ref) step.ref.split(";").forEach((r) => names.add(r.trim())); // "US 54;US 400"
  }
  return [...names];
}

// ---------------------------------------------------------------- hard turns, from steps

// Every turn on the route that is hard for a truck of this length.
export function turnsFromSteps(steps, junctions, vehicleFt = 75) {
  const turns = [];
  for (let i = 1; i < steps.length; i++) {
    const step = steps[i];
    if (NOT_TURNS.has(step.type) || step.before == null || step.after == null) continue;
    const { level, reasons } = rateTurn(step, steps[i - 1], junctions, vehicleFt);
    if (level === "none") continue;
    turns.push({
      kind: "turn",
      along: step.along,
      location: step.location,
      level,
      reasons,
      defl: Math.round(deflection(step.before, step.after)),
      dir: sideOf(signedDeflection(step.before, step.after)),
    });
  }
  return turns;
}

// Rate one maneuver. The checks run from most to least specific, and the
// first that fits decides.
function rateTurn(step, previous, junctions, vehicleFt) {
  const degrees = deflection(step.before, step.after);
  const dir = sideOf(signedDeflection(step.before, step.after));
  const from = previous.name || previous.ref || "unnamed road";
  const onto = step.name || step.ref || "unnamed road";
  const where = `from ${from} onto ${onto}`;

  if (ROUNDABOUTS.has(step.type)) {
    return {
      level: "medium",
      reasons: [`Roundabout ${where}: long trailers may need the truck apron or both lanes`],
    };
  }
  if (step.modifier === "uturn" || degrees >= U_TURN_DEG) {
    return {
      level: "high",
      reasons: [`U-turn ${where}: most intersections cannot fit a tractor-trailer U-turn`],
    };
  }
  if (degrees >= SHARP_DEG) {
    return { level: "high", reasons: [`Sharp ${dir} turn (about ${Math.round(degrees)}°) ${where}`] };
  }
  if (degrees < TURN_DEG || RAMPS.has(step.type)) return { level: "none", reasons: [] };

  // An ordinary corner. Numbered routes are usually built with wider corners,
  // so we call a street "local" when neither road has a number. A right turn
  // is worse than a left because it is tighter: there is no lane to cross first.
  const local = !previous.ref && !step.ref;
  const dense = isTightGrid(step.along, junctions);
  const turn = `${capitalized[dir]} turn`;
  let level = "none";
  const reasons = [];
  if (local) {
    if (dir === "right") {
      level = dense ? "high" : "medium";
      reasons.push(`${turn} between local streets ${where}: the trailer will track inside the curb`);
    } else {
      level = dense ? "medium" : "low";
      reasons.push(`${turn} between local streets ${where}`);
    }
    if (dense) reasons.push("Tight street grid: closely spaced intersections leave little room to swing wide");
  } else if (dense) {
    level = "low";
    reasons.push(`${turn} ${where} among closely spaced intersections`);
  }
  if (vehicleFt < SHORT_VEHICLE_FT && level === "medium") level = "low";
  return { level, reasons };
}

function isTightGrid(along, junctions) {
  const nearby = junctions.filter((j) => {
    const distance = Math.abs(j.along - along);
    return j.legs >= INTERSECTION_LEGS && distance > SAME_JUNCTION_M && distance <= DENSE_RADIUS_M;
  });
  return nearby.length >= 2;
}

// ---------------------------------------------------------------- hard turns, from a line alone

const LOOK_M = 25;        // measure direction this far before and after each point
const SAME_BEND_M = 50;   // bends closer together than this are one turn

// For imported routes, look for sharp bends in the line itself.
export function turnsFromGeometry(coords) {
  return findBends(coords).map(rateBend);
}

function findBends(coords) {
  const cum = cumulative(coords);
  const total = cum[cum.length - 1];
  const bends = [];
  for (let i = 1; i < coords.length - 1; i++) {
    const along = cum[i];
    if (along < LOOK_M || along > total - LOOK_M) continue;

    // Compare directions a little way back and a little way ahead. Looking
    // only at the neighboring points would make every GPS wobble a turn.
    const before = bearing(pointAt(coords, cum, along - LOOK_M), coords[i]);
    const after = bearing(coords[i], pointAt(coords, cum, along + LOOK_M));
    const bend = {
      along,
      location: coords[i],
      degrees: deflection(before, after),
      dir: sideOf(signedDeflection(before, after)),
    };
    if (bend.degrees < TURN_DEG) continue;

    // A rounded corner is drawn with several points, and each looks like a
    // bend. Keep only the sharpest of them.
    const last = bends[bends.length - 1];
    if (!last || along - last.along >= SAME_BEND_M) bends.push(bend);
    else if (bend.degrees > last.degrees) bends[bends.length - 1] = bend;
  }
  return bends;
}

function rateBend({ along, location, degrees, dir }) {
  const rounded = Math.round(degrees);
  let level = "low";
  let reason = `${capitalized[dir]} turn (about ${rounded}°); street details are not available for imported routes`;
  if (degrees >= U_TURN_DEG) {
    level = "high";
    reason = "U-turn or hairpin in the imported route";
  } else if (degrees >= SHARP_DEG) {
    level = "high";
    reason = `Sharp ${dir} turn (about ${rounded}°)`;
  }
  return { kind: "turn", along, location, level, reasons: [reason], defl: rounded, dir };
}

// ---------------------------------------------------------------- intersections on the route

// Every intersection in travel order, as { along, turns }, where turns says
// whether the route turns there. Imported routes don't list intersections, so
// their bends (bendTurns) stand in for them.
export function routeJunctions(steps, junctions, bendTurns = []) {
  const turnsAt = steps
    .filter((s) => !NOT_TURNS.has(s.type) && s.before != null && deflection(s.before, s.after) >= SLIGHT_TURN_DEG)
    .map((s) => s.along);
  const list = junctions
    .filter((j) => j.legs >= INTERSECTION_LEGS)
    .map((j) => ({ along: j.along, turns: turnsAt.some((a) => Math.abs(a - j.along) < 15) }));
  for (const t of bendTurns) list.push({ along: t.along, turns: true });
  return list.sort((a, b) => a.along - b.along);
}

// The first intersection past a point on the route, or null. The 3 m gap
// skips one that sits right on the crossing itself.
export function nextJunction(junctions, along) {
  return junctions.find((j) => j.along > along + 3) || null;
}
