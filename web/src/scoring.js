// Risk levels, and scoring a crossing for the driver's trailer.
//
// The pipeline already gave each crossing four scores from 0 to 100, stored
// under short keys (docs/DEVELOPER_GUIDE.md lists them all):
//
//   cl  clearance  a low trailer could hang up on the tracks
//   sk  strike     vehicles have been hit by trains here
//   tu  turn       a turning trailer could swing into the signals
//   sg  storage    a stop just past the tracks could strand the trailer
//
// The pipeline can't know what the driver is hauling, so the app combines
// them again here, using the driver's own settings.
//
// The numbers in this file repeat pipeline/railxing/scoring.py. Change both
// together, or the map and the data will disagree.

const HIGH_SCORE = 50;
export const MEDIUM_SCORE = 25;
const MULTI_BONUS = 10;

export function levelFor(score) {
  if (score >= HIGH_SCORE) return "high";
  if (score >= MEDIUM_SCORE) return "medium";
  if (score >= 1) return "low";
  return "none";
}

// The four kinds of alert a crossing can raise. An alert is shown once its
// own score reaches medium.
//
// profile is the trailer type picked in the form:
//   "low"       lowboy, drop deck, car hauler, moving van
//   "standard"  dry van, reefer, flatbed. It sits higher, so evidence of
//               hang-ups counts for half.
// The other three hazards are the same for every semi.
//
// Note that "clearance" here is the gap between the trailer and the road.
// Height under bridges is separate: see structures.js.
export const ALERTS = [
  { key: "clearance", label: "Hang-up risk", score: (c, profile) => (profile === "low" ? c.cl || 0 : (c.cl || 0) / 2) },
  { key: "strike", label: "Strike history", score: (c) => c.sk || 0 },
  { key: "turn", label: "Turn at crossing", score: (c) => c.tu || 0 },
  { key: "storage", label: "Stop past tracks", score: (c) => c.sg || 0 },
];

export const ALERT_LABEL = Object.fromEntries(ALERTS.map((a) => [a.key, a.label]));

// Which alerts to show for a crossing, as keys.
export function alertsFor(c, profile = "low") {
  return ALERTS.filter((a) => a.score(c, profile) >= MEDIUM_SCORE).map((a) => a.key);
}

// Overall score: the highest of the four, plus a bonus when two or more are
// at least medium. This mirrors combine() in scoring.py.
export function effectiveScore(c, profile = "low") {
  const scores = ALERTS.map((a) => a.score(c, profile));
  let score = Math.max(...scores);
  if (scores.filter((s) => s >= MEDIUM_SCORE).length >= 2) score = Math.min(100, score + MULTI_BONUS);
  return Math.round(score);
}

export function effectiveLevel(c, profile = "low") {
  return levelFor(effectiveScore(c, profile));
}
