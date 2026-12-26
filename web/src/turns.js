// Turns that are hard for a tractor-trailer, and the intersections along a
// route (used for clear storage distance).
//
// No national dataset records curb radii, so this works from the route
// itself. With OSRM turn-by-turn steps it knows each maneuver's angle, the
// road names and refs on both sides, and every intersection passed. A
// right turn between two local streets in a tight grid is where trailers
// run over curbs, signs and cars; U-turns and sharp hairpins are worse.
// Imported GPX routes only have the line, so only the angle is known.

import { alongLine, bearing, cumulative, deflection, pointAt, signedDeflection } from "./geo.js";

const NOT_TURNS = new Set(["depart", "arrive", "new name", "notification", "merge", "exit roundabout", "exit rotary"]);
const RAMPS = new Set(["on ramp", "off ramp", "fork"]);
const ROUNDABOUTS = new Set(["roundabout", "rotary", "roundabout turn"]);
const DENSE_RADIUS_M = 120;

const ll = ([lon, lat]) => [lat, lon];

// OSRM steps -> { steps: [{ along, location, type, modifier, before, after, name, ref }],
//                  junctions: [{ along, location, legs }] }
export function normalizeSteps(osrmSteps = []) {
  const steps = [];
  const junctions = [];
  let start = 0;
  for (const st of osrmSteps) {
    const m = st.maneuver || {};
    const geom = (st.geometry?.coordinates || []).map(ll);
    steps.push({
      along: start,
      location: m.location ? ll(m.location) : geom[0],
      type: m.type,
      modifier: m.modifier || "",
      before: m.bearing_before,
      after: m.bearing_after,
      name: st.name || "",
      ref: st.ref || "",
      length: st.distance || 0,
    });
    for (const x of st.intersections || []) {
      const loc = ll(x.location);
      const along = start + (geom.length > 1 ? alongLine(geom, loc) : 0);
      junctions.push({ along, location: loc, legs: (x.bearings || []).length });
    }
    start += st.distance || 0;
  }
  return { steps, junctions };
}

// Road names and refs in use at a distance along the route.
export function namesAt(steps, along, windowM = 60) {
  const out = new Set();
  for (let i = 0; i < steps.length; i++) {
    const s = steps[i];
    const end = s.along + s.length;
    if (end + windowM < along || s.along - windowM > along) continue;
    if (s.name) out.add(s.name);
    if (s.ref) s.ref.split(";").forEach((r) => out.add(r.trim()));
  }
  return [...out];
}

function side(signed) {
  return signed > 0 ? "right" : "left";
}

export function turnsFromSteps(steps, junctions, vehicleFt = 75) {
  const out = [];
  for (let i = 1; i < steps.length; i++) {
    const s = steps[i];
    if (NOT_TURNS.has(s.type) || s.before == null || s.after == null) continue;
    const prev = steps[i - 1];
    const defl = deflection(s.before, s.after);
    const dir = side(signedDeflection(s.before, s.after));
    const from = prev.name || prev.ref || "unnamed road";
    const onto = s.name || s.ref || "unnamed road";
    const where = `from ${from} onto ${onto}`;
    const reasons = [];
    let level = "none";

    if (ROUNDABOUTS.has(s.type)) {
      level = "medium";
      reasons.push(`Roundabout ${where}: long trailers may need the truck apron or both lanes`);
    } else if (s.modifier === "uturn" || defl >= 150) {
      level = "high";
      reasons.push(`U-turn ${where}: most intersections cannot fit a tractor-trailer U-turn`);
    } else if (defl >= 115) {
      level = "high";
      reasons.push(`Sharp ${dir} turn (about ${Math.round(defl)}°) ${where}`);
    } else if (defl >= 60 && !RAMPS.has(s.type)) {
      const local = !prev.ref && !s.ref;
      const dense = junctions.filter(
        (j) => j.legs >= 3 && Math.abs(j.along - s.along) <= DENSE_RADIUS_M && Math.abs(j.along - s.along) > 10,
      ).length >= 2;
      if (local) {
        if (dir === "right") level = dense ? "high" : "medium";
        else level = dense ? "medium" : "low";
        reasons.push(`${dir === "right" ? "Right" : "Left"} turn between local streets ${where}` +
          (dir === "right" ? ": the trailer will track inside the curb" : ""));
        if (dense) reasons.push("Tight street grid: closely spaced intersections leave little room to swing wide");
      } else if (dense) {
        level = "low";
        reasons.push(`${dir === "right" ? "Right" : "Left"} turn ${where} among closely spaced intersections`);
      }
      if (vehicleFt < 50 && level !== "high") level = level === "medium" ? "low" : level;
    }
    if (level !== "none") {
      out.push({ kind: "turn", along: s.along, location: s.location, level, reasons, defl: Math.round(defl), dir });
    }
  }
  return out;
}

// Imported routes: no maneuvers, so look for sharp bends in the line itself.
export function turnsFromGeometry(coords) {
  const cum = cumulative(coords);
  const total = cum[cum.length - 1];
  const found = [];
  for (let i = 1; i < coords.length - 1; i++) {
    const d = cum[i];
    if (d < 25 || d > total - 25) continue;
    const b1 = bearing(pointAt(coords, cum, d - 25), coords[i]);
    const b2 = bearing(coords[i], pointAt(coords, cum, d + 25));
    const defl = deflection(b1, b2);
    if (defl < 60) continue;
    const last = found[found.length - 1];
    if (last && d - last.along < 50) {
      if (defl > last.defl) Object.assign(last, { along: d, location: coords[i], defl, signed: signedDeflection(b1, b2) });
      continue;
    }
    found.push({ along: d, location: coords[i], defl, signed: signedDeflection(b1, b2) });
  }
  return found.map((t) => {
    const dir = side(t.signed);
    let level = "low";
    const reasons = [];
    if (t.defl >= 150) {
      level = "high";
      reasons.push("U-turn or hairpin in the imported route");
    } else if (t.defl >= 115) {
      level = "high";
      reasons.push(`Sharp ${dir} turn (about ${Math.round(t.defl)}°)`);
    } else {
      reasons.push(`${dir === "right" ? "Right" : "Left"} turn (about ${Math.round(t.defl)}°); ` +
        "street details are not available for imported routes");
    }
    return { kind: "turn", along: t.along, location: t.location, level, reasons, defl: Math.round(t.defl), dir };
  });
}

// Intersections in travel order, flagged where the route turns.
export function routeJunctions(steps, junctions, geometryTurns = []) {
  const turnAt = steps
    .filter((s) => !NOT_TURNS.has(s.type) && s.before != null && deflection(s.before, s.after) >= 30)
    .map((s) => s.along);
  const list = junctions
    .filter((j) => j.legs >= 3)
    .map((j) => ({ along: j.along, turns: turnAt.some((a) => Math.abs(a - j.along) < 15) }));
  for (const t of geometryTurns) list.push({ along: t.along, turns: true });
  return list.sort((a, b) => a.along - b.along);
}

export function nextJunction(junctions, along) {
  for (const j of junctions) if (j.along > along + 3) return j;
  return null;
}
