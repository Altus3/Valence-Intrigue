// "Stop past tracks": will this truck fit between the tracks and the place it
// has to stop?
//
//                  |<-- clear storage -->|
//     ====[ tracks ]=====================|  stop line, then intersection
//
// Traffic engineers call that space the *clear storage distance* (CSD). If it
// is shorter than the truck, a truck waiting at the intersection still has its
// trailer on the rails. The definitions come from MUTCD Part 8 (the federal
// manual on signs and signals) and TTI report 1439-9:
//
//   * Clear storage distance (CSD): from 6 ft past the rail nearest the
//     intersection to the intersection's stop line.
//   * Minimum track clearance distance (MTCD): from 12 ft before the near
//     track's centerline to 6 ft past the far rail. In plain terms, the
//     stretch that must be empty when a train comes.
//   * Queue clearance time: how long a truck stopped just inside the MTCD
//     needs to get moving and clear it.
//
// We estimate the danger in two ways and believe the worse one:
//
//   1. inventoryStoragePoints: the pipeline's score, from FRA records and
//      OpenStreetMap. It assumed a 74 ft semi, so we redo it for the driver's
//      own length.
//   2. assessRoute: the next intersection on the planned route. Only the app
//      can do this, because the pipeline doesn't know which way you'll cross.

import { MEDIUM_SCORE, levelFor } from "./scoring.js";

export const DEFAULT_VEHICLE_FT = 74;   // tractor with a 53 ft trailer
const ENVELOPE_FT = 6;                  // room to leave past the far rail: trains overhang
const APPROACH_FT = 12;                 // room to leave before the first track's centerline
const QUEUED_CAR_FT = 25;               // one waiting car plus the gap behind it
const TRACK_SPACING_FT = 15;            // between the centers of neighboring tracks
const GAUGE_FT = 4.71;                  // between the two rails of a track
const STOP_SETBACK_FT = 20;             // from the middle of an intersection back to its stop line
const MARGIN_FT = 25;                   // with less than this to spare, it's still a tight fit
const TRUCK_ACCEL_FTPS2 = 1.6;          // how fast a loaded truck picks up speed, ft/s²
const START_UP_S = 4;                   // time to react and get rolling
const MIN_WARNING_S = 20;               // least warning the MUTCD requires before a train
const LOOKAHEAD_FT = 500;               // ignore intersections farther past the tracks than this

// From pipeline/railxing/scoring.py. Change them together.
const POINTS = { fouls: 70, queue: 40, tight: 15 };
const SIDE_UNKNOWN = 0.6;

// A level found from the route, turned into points so that it can be compared
// with the pipeline's score.
const POINTS_FOR_LEVEL = { high: POINTS.fouls, medium: POINTS.queue, low: POINTS.tight, none: 0 };
const ONE_LEVEL_DOWN = { high: "medium", medium: "low", low: "low", none: "none" };

const ft = (x) => `${Math.round(x)} ft`;

// ---------------------------------------------------------------- track geometry
// tracks is how many tracks the road crosses. If unknown, we assume one.

const trackCount = (tracks) => Math.max(1, tracks || 1);

// Length of road that must be empty for a train to pass (see MTCD above).
export function mtcdFt(tracks) {
  return APPROACH_FT + (trackCount(tracks) - 1) * TRACK_SPACING_FT + GAUGE_FT / 2 + ENVELOPE_FT;
}

// Clear storage, given the distance from the crossing to an intersection.
// Both of those are mapped at their center points, so we take off the half of
// the tracks we've yet to cross and the half of the intersection we stop before.
export function csdFromDistance(distanceFt, tracks) {
  const outerRailToRail = (trackCount(tracks) - 1) * TRACK_SPACING_FT + GAUGE_FT;
  return distanceFt - (outerRailToRail / 2 + ENVELOPE_FT) - STOP_SETBACK_FT;
}

// Seconds for a truck to start from a stop and get fully clear of the tracks.
// It has to travel its own length as well as the crossing's. From rest,
// distance = ½ × acceleration × time², solved here for time.
export function queueClearanceS(vehicleFt, tracks) {
  const distance = vehicleFt + mtcdFt(tracks);
  return START_UP_S + Math.sqrt((2 * distance) / TRUCK_ACCEL_FTPS2);
}

// ---------------------------------------------------------------- 1. the pipeline's score

// Points for having this much room past the tracks. This is _storage_points()
// in scoring.py, for a truck of any length.
function storagePoints(roomFt, vehicleFt) {
  const needed = vehicleFt + ENVELOPE_FT;
  if (roomFt < needed) return POINTS.fouls;                     // doesn't fit
  if (roomFt < needed + QUEUED_CAR_FT) return POINTS.queue;     // fits only if nothing is ahead
  if (roomFt < needed + 2 * QUEUED_CAR_FT) return POINTS.tight; // fits behind one car
  return 0;
}

// Redo the pipeline's storage score (c.sg) for this truck's length.
//
// The pipeline may have taken points off because the traffic signal is tied
// to the crossing. That isn't stored separately, so we recover it: work out
// what a 74 ft semi would score, see how much lower the pipeline's figure is,
// and give this truck the same credit.
export function inventoryStoragePoints(c, vehicleFt = DEFAULT_VEHICLE_FT) {
  if (!c.sg) return 0;
  const room = c.sd ?? c.ix; // measured room, or else distance to the intersection
  if (room == null) return c.sg;
  // With only the intersection distance, the signal may be on the other side
  // of the tracks. The pipeline discounts that, so we do too.
  const factor = c.sd != null ? 1 : SIDE_UNKNOWN;
  const forSemi = Math.round(storagePoints(room, DEFAULT_VEHICLE_FT) * factor);
  const forThisTruck = Math.round(storagePoints(room, vehicleFt) * factor);
  const credit = Math.max(0, forSemi - c.sg);
  return Math.max(0, forThisTruck - credit);
}

// ---------------------------------------------------------------- 2. the planned route

export function levelForCsd(csd, vehicleFt) {
  if (csd < vehicleFt) return "high";
  if (csd < vehicleFt + MARGIN_FT) return "medium";
  return "none";
}

// Is the next intersection on the route too close to the tracks?
//
// junction is { distanceFt, turns } for the first intersection past the
// crossing, or null. turns says whether the route turns there. If it does, the
// truck will surely slow or stop. If it goes straight through, it stops only
// for a signal or a queue, so the level drops by one.
export function assessRoute(c, junction, vehicleFt = DEFAULT_VEHICLE_FT) {
  if (!junction || junction.distanceFt > LOOKAHEAD_FT) return { level: "none", reasons: [] };
  const csd = csdFromDistance(junction.distanceFt, c.tk);
  const level = levelForCsd(csd, vehicleFt);
  if (level === "none") return { level, reasons: [] };

  const room = `about ${ft(Math.max(0, csd))} of clear storage for a ${ft(vehicleFt)} rig`;
  if (junction.turns) {
    return {
      level,
      reasons: [`Route turns at an intersection ${ft(junction.distanceFt)} past the tracks: ${room}`],
    };
  }
  return {
    level: ONE_LEVEL_DOWN[level],
    reasons: [`Intersection ${ft(junction.distanceFt)} past the tracks: ${room} if traffic stops there`],
  };
}

// ---------------------------------------------------------------- both together

// The final word on storage for one crossing: { level, points, reasons, clearS }.
// Leave out junction when there is no route, such as for a marker on the map.
//
// The pipeline's own explanation is already in c.r, so reasons holds only
// what this truck or this route adds to it.
export function assessStorage(c, vehicleFt = DEFAULT_VEHICLE_FT, junction = null) {
  const reasons = [];

  const inventoryPoints = inventoryStoragePoints(c, vehicleFt);
  if (c.sg && levelFor(inventoryPoints) !== levelFor(c.sg)) {
    reasons.push(inventoryPoints
      ? `Rated ${levelFor(inventoryPoints)} for your ${ft(vehicleFt)} rig (the note above assumes a 74 ft semi)`
      : `Your ${ft(vehicleFt)} rig fits past the tracks here (the note above assumes a 74 ft semi)`);
  }

  const onRoute = assessRoute(c, junction, vehicleFt);
  reasons.push(...onRoute.reasons);

  const points = Math.max(inventoryPoints, POINTS_FOR_LEVEL[onRoute.level]);
  const result = { level: levelFor(points), points, reasons };
  if (points >= MEDIUM_SCORE) {
    result.clearS = queueClearanceS(vehicleFt, c.tk);
    let line = `A ${ft(vehicleFt)} rig stopped on the tracks needs about ${Math.round(result.clearS)} s to clear them`;
    if (result.clearS > MIN_WARNING_S) line += `, longer than the ${MIN_WARNING_S} s minimum warning time`;
    reasons.push(line);
  }
  return result;
}
