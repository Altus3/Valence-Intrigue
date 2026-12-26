// Clear storage distance (CSD) and queue clearance time.
//
// Definitions (MUTCD Part 8; TTI report 1439-9):
// * Clear storage distance: from 6 ft past the rail nearest the
//   intersection to the intersection's stop line. Shorter than the rig, and
//   a truck waiting at the intersection hangs back over the tracks.
// * Minimum track clearance distance (MTCD): from 12 ft before the near
//   track's centerline to 6 ft past the far rail.
// * Queue clearance time: time for a rig stopped just inside the MTCD to
//   start moving and clear the tracks.
//
// Two sources, the worse one wins:
// 1. The pipeline's "stop past tracks" score (pipeline/railxing/scoring.py,
//    storage_score), from FRA storage/intersection distances and
//    OpenStreetMap stop signs and signals. It assumes a 74 ft semi; here it
//    is re-rated for the driver's own rig length.
// 2. The planned route: the next intersection in the direction of travel,
//    which the inventory, having no direction, cannot know.

export const DEFAULT_VEHICLE_FT = 74;   // tractor + 53 ft trailer (WB-67 ~ 73.5 ft)
const ENVELOPE_FT = 6;                  // dynamic envelope past the far rail
const QUEUED_CAR_FT = 25;
const TRACK_SPACING_FT = 15;
const GAUGE_FT = 4.71;
const STOP_SETBACK_FT = 20;             // intersection node to the stop line
const MARGIN_FT = 25;
const TRUCK_ACCEL_FTPS2 = 1.6;
const START_UP_S = 4;
const SIDE_UNKNOWN = 0.6;               // scoring.py storage_side_unknown
export const MIN_WARNING_S = 20;
export const LOOKAHEAD_FT = 500;
// Route-derived levels as scores, on the same scale as scoring.py.
export const STORAGE_POINTS = { high: 70, medium: 40, low: 15, none: 0 };

const DOWNGRADE = { high: "medium", medium: "low", low: "low", none: "none" };
const RANK = { none: 0, low: 1, medium: 2, high: 3 };
export const worse = (a, b) => (RANK[a] >= RANK[b] ? a : b);
export const downgrade = (lv) => DOWNGRADE[lv];

export function trackSpreadFt(tracks) {
  const n = Math.max(1, tracks || 1);
  return (n - 1) * TRACK_SPACING_FT + GAUGE_FT;
}

export function farSideOffsetFt(tracks) {
  return trackSpreadFt(tracks) / 2 + ENVELOPE_FT;
}

export function mtcdFt(tracks) {
  const n = Math.max(1, tracks || 1);
  return 12 + (n - 1) * TRACK_SPACING_FT + GAUGE_FT / 2 + ENVELOPE_FT;
}

// From an intersection node measured along the route from the crossing.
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

// scoring.py _storage_points with the rig length as a parameter. ft is the
// room past the far rail (sd) or the intersection distance (ix).
function storagePoints(ft, vehicleFt) {
  const foul = vehicleFt + ENVELOPE_FT;
  if (ft < foul) return 70;
  if (ft < foul + QUEUED_CAR_FT) return 40;
  if (ft < foul + 2 * QUEUED_CAR_FT) return 15;
  return 0;
}

// The pipeline's stop-past-tracks score (c.sg), re-rated for this rig. Any
// credit the pipeline gave (signal preemption, pre-signals) is kept.
export function inventoryStoragePoints(c, vehicleFt = DEFAULT_VEHICLE_FT) {
  if (!c.sg) return 0;
  const base = c.sd ?? c.ix;
  if (base == null) return c.sg;
  const factor = c.sd != null ? 1 : SIDE_UNKNOWN;
  const atSemi = Math.round(storagePoints(base, DEFAULT_VEHICLE_FT) * factor);
  const credit = Math.max(0, atSemi - c.sg);
  return Math.max(0, Math.round(storagePoints(base, vehicleFt) * factor) - credit);
}

const levelOfPoints = (p) => (p >= 50 ? "high" : p >= 25 ? "medium" : p >= 1 ? "low" : "none");
const ft = (x) => `${Math.round(x)} ft`;

// Along the route: junction is { distanceFt, turns } for the first
// intersection past the crossing in the direction of travel. When the route
// turns there the rig will stop; when it goes straight through it only
// stops for a signal or a queue, so the level drops one step.
export function assessRoute(c, junction, vehicleFt = DEFAULT_VEHICLE_FT) {
  if (!junction || junction.distanceFt > LOOKAHEAD_FT) return { level: "none", reasons: [] };
  const csd = csdFromDistance(junction.distanceFt, c.tk);
  let level = levelForCsd(csd, vehicleFt);
  if (level === "none") return { level, reasons: [] };
  const room = `about ${ft(Math.max(0, csd))} of clear storage for a ${ft(vehicleFt)} rig`;
  let reason;
  if (junction.turns) {
    reason = `Route turns at an intersection ${ft(junction.distanceFt)} past the tracks: ${room}`;
  } else {
    level = downgrade(level);
    reason = `Intersection ${ft(junction.distanceFt)} past the tracks: ${room} if traffic stops there`;
  }
  return { level, reasons: [reason] };
}

// Both sources for one crossing. Returns { level, points, reasons, clearS }.
// The pipeline's own storage reasons are already in c.r; only what differs
// for this rig or this route is added here.
export function assessStorage(c, vehicleFt = DEFAULT_VEHICLE_FT, junction = null) {
  const invPoints = inventoryStoragePoints(c, vehicleFt);
  const reasons = [];
  if (c.sg && levelOfPoints(invPoints) !== levelOfPoints(c.sg)) {
    reasons.push(invPoints
      ? `Rated ${levelOfPoints(invPoints)} for your ${ft(vehicleFt)} rig (the note above assumes a 74 ft semi)`
      : `Your ${ft(vehicleFt)} rig fits past the tracks here (the note above assumes a 74 ft semi)`);
  }
  const rt = assessRoute(c, junction, vehicleFt);
  reasons.push(...rt.reasons);
  const points = Math.max(invPoints, STORAGE_POINTS[rt.level]);
  const level = levelOfPoints(points);
  const out = { level, points, reasons };
  if (level === "high" || level === "medium") {
    out.clearS = queueClearanceS(vehicleFt, c.tk);
    let line = `A ${ft(vehicleFt)} rig stopped on the tracks needs about ${Math.round(out.clearS)} s to clear them`;
    if (out.clearS > MIN_WARNING_S) line += `, longer than the ${MIN_WARNING_S} s minimum warning time`;
    reasons.push(line);
  }
  return out;
}
