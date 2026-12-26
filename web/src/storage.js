// Clear storage distance (CSD) and queue clearance time.
// Mirrors pipeline/railxing/storage.py; see that file for the definitions.
// Here the same formulas run with the driver's own rig length, and also
// along the planned route, using the next intersection in the direction of
// travel (which the inventory, having no direction, cannot know).

export const DEFAULT_VEHICLE_FT = 75;
const TRACK_SPACING_FT = 15;
const GAUGE_FT = 4.71;
const STOP_SETBACK_FT = 20;
const MARGIN_FT = 25;
const TRUCK_ACCEL_FTPS2 = 1.6;
const START_UP_S = 4;
export const MIN_WARNING_S = 20;
export const STORAGE_POINTS = { high: 60, medium: 35, low: 10, none: 0 };
export const LOOKAHEAD_FT = 500;

const DOWNGRADE = { high: "medium", medium: "low", low: "low", none: "none" };
const RANK = { none: 0, low: 1, medium: 2, high: 3 };

export const worse = (a, b) => (RANK[a] >= RANK[b] ? a : b);
export const downgrade = (lv) => DOWNGRADE[lv];

export function trackSpreadFt(tracks) {
  const n = Math.max(1, tracks || 1);
  return (n - 1) * TRACK_SPACING_FT + GAUGE_FT;
}

export function farSideOffsetFt(tracks) {
  return trackSpreadFt(tracks) / 2 + 6;
}

export function mtcdFt(tracks) {
  const n = Math.max(1, tracks || 1);
  return 12 + (n - 1) * TRACK_SPACING_FT + GAUGE_FT / 2 + 6;
}

export function csdFromDistance(distanceFt, tracks) {
  return distanceFt - farSideOffsetFt(tracks) - STOP_SETBACK_FT;
}

export function queueClearanceS(vehicleFt, tracks) {
  return START_UP_S + Math.sqrt((2 * (vehicleFt + mtcdFt(tracks))) / TRUCK_ACCEL_FTPS2);
}

export function levelForCsd(csd, vehicleFt) {
  if (csd < vehicleFt) return "high";
  if (csd < vehicleFt + MARGIN_FT) return "medium";
  return "none";
}

const ft = (x) => `${Math.round(x)} ft`;

// From the crossing record's inventory fields (nd, nb, ps, nr, ic, pe, tk).
export function assessInventory(c, vehicleFt = DEFAULT_VEHICLE_FT) {
  const reasons = [];
  let level = "none";
  let csd = null;
  if (c.ps) {
    csd = c.ps;
    level = levelForCsd(csd, vehicleFt);
    if (level !== "none")
      reasons.push(`Pre-signal storage distance ${ft(csd)}, ${level === "high" ? "less room than" : "tight for"} a ${ft(vehicleFt)} rig`);
  } else if (c.nd != null) {
    csd = csdFromDistance(c.nd, c.tk);
    level = levelForCsd(csd, vehicleFt);
    if (level !== "none")
      reasons.push(`Intersecting road ${ft(c.nd)} from the crossing: about ${ft(Math.max(0, csd))} of clear storage for a ${ft(vehicleFt)} rig`);
  } else if (c.nb) {
    const [lo, hi] = c.nb;
    if (csdFromDistance(hi, c.tk) < vehicleFt) level = "high";
    else if (csdFromDistance(lo, c.tk) < vehicleFt + MARGIN_FT) level = "medium";
    if (level !== "none") {
      csd = Math.max(0, csdFromDistance(lo, c.tk));
      reasons.push(`Intersecting road ${lo}-${hi} ft from the crossing: storage may be shorter than a ${ft(vehicleFt)} rig`);
    }
  } else if (c.nr) {
    level = "low";
    reasons.push("Intersecting road within 500 ft of the crossing (distance not recorded)");
  }
  if ((level === "high" || level === "medium") && c.ic && c.pe) {
    level = downgrade(level);
    reasons.push("Nearby traffic signal is interconnected and preempted for trains");
  }
  return { level, csd, reasons };
}

// Along the route: junction is { distanceFt, turns } for the first
// intersection past the crossing in the direction of travel. When the route
// turns there the rig will stop; when it goes straight through it only
// stops for a signal or a queue, so the level drops one step.
export function assessRoute(c, junction, vehicleFt = DEFAULT_VEHICLE_FT) {
  if (!junction || junction.distanceFt > LOOKAHEAD_FT) return { level: "none", csd: null, reasons: [] };
  const csd = csdFromDistance(junction.distanceFt, c.tk);
  let level = levelForCsd(csd, vehicleFt);
  if (level === "none") return { level, csd, reasons: [] };
  const room = `about ${ft(Math.max(0, csd))} of storage for a ${ft(vehicleFt)} rig`;
  let reason;
  if (junction.turns) {
    reason = `Route turns at an intersection ${ft(junction.distanceFt)} past the tracks: ${room}`;
  } else {
    level = downgrade(level);
    reason = `Intersection ${ft(junction.distanceFt)} past the tracks: ${room} if traffic stops there`;
  }
  return { level, csd, reasons: [reason] };
}

// Inventory and route evidence together; the worse level wins.
export function assessStorage(c, vehicleFt, junction = null) {
  const inv = assessInventory(c, vehicleFt);
  const rt = assessRoute(c, junction, vehicleFt);
  const level = worse(inv.level, rt.level);
  const reasons = [...inv.reasons, ...rt.reasons];
  const csds = [inv.csd, rt.level !== "none" ? rt.csd : null].filter((x) => x != null);
  const out = { level, reasons, csd: csds.length ? Math.min(...csds) : null };
  if (level !== "none") {
    out.clearS = queueClearanceS(vehicleFt, c.tk);
    let line = `A ${ft(vehicleFt)} rig stopped on the tracks needs about ${Math.round(out.clearS)} s to clear them`;
    if (out.clearS > MIN_WARNING_S) line += `, longer than the ${MIN_WARNING_S} s minimum warning time`;
    reasons.push(line);
  }
  return out;
}
