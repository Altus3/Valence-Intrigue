// The information boxes that open when you click a marker.
//
// Each function returns HTML text. A marker on the selected route passes its
// `item` from analyzeRoute(), which was worked out for that route. Any other
// marker has no item, so we assess it here without knowing the direction of
// travel.
//
// A pattern used throughout this file and panel.js: `condition && "text"`
// gives the text if the condition holds and something false-like if not.
// Building a list that way and then calling .filter(Boolean) drops the lines
// that don't apply.

import { esc, levelBadge, placeOf } from "./format.js";
import { crossingLevel } from "./hazards.js";
import { ALERT_LABEL, alertsFor } from "./scoring.js";
import { state, truck } from "./state.js";
import { assessStorage } from "./storage.js";
import { assessStructure, describe, feetInches } from "./structures.js";

const heading = (level, title) => `<div class="pop-head">${levelBadge(level)}<b>${title}</b></div>`;
const bullets = (reasons) => `<ul>${reasons.map((r) => `<li>${esc(r)}</li>`).join("")}</ul>`;

export function crossingPopup(c, item = null) {
  const level = item ? item.level : crossingLevel(c, truck());
  const storage = item ? item.storage : assessStorage(c, state.vehicleFt);
  const reasons = item ? item.reasons : [...(c.r || []), ...storage.reasons];
  const alerts = alertsFor({ ...c, sg: storage.points }, state.profile);
  const place = placeOf(c);

  const scores = [
    `Hang-up risk ${c.cl || 0}/100`,
    `Strike history ${c.sk || 0}/100`,
    c.tu && `Turn at crossing ${c.tu}/100`,
    storage.points && `Stop past tracks ${storage.points}/100`,
  ].filter(Boolean);

  // `!= null` is true for 0 but not for a missing value. "0 trains a day" is
  // worth showing, while an unknown number of trains is not.
  const facts = [
    c.rr && `Railroad: ${esc(c.rr)}`,
    c.wd && `Warning: ${esc(c.wd)}${c.ac === 0 ? " (passive)" : ""}`,
    c.tr != null && `Trains/day: ${esc(c.tr)}`,
    c.sp != null && `Max train speed: ${esc(c.sp)} mph`,
    c.tk != null && `Tracks: ${esc(c.tk)}`,
    c.pt != null && `Trucks: ${esc(c.pt)}% of traffic`,
    c.ix != null && `Nearest intersection: ${c.ix ? `${esc(c.ix)} ft` : "at the crossing"}` +
      (c.ia != null ? `, ${esc(c.ia)}° turn` : ""),
    c.sd != null && `Room past the tracks before a stop: ${esc(c.sd)} ft`,
    c.pv && "Private crossing",
  ].filter(Boolean);

  const alertPills = alerts.map((key) => `<span class="alert ${key}">${ALERT_LABEL[key]}</span>`).join("");
  return `
    <div class="pop">
      ${heading(level, `Rail crossing ${esc(c.id)}`)}
      ${place && `<div>${place}</div>`}
      ${alertPills && `<div class="alerts">${alertPills}</div>`}
      <div class="scores">${scores.join(" · ")}</div>
      ${reasons.length ? bullets(reasons) : `<p class="muted">No hazard flags in FRA records.</p>`}
      ${facts.length ? `<div class="facts">${facts.join("<br>")}</div>` : ""}
    </div>`;
}

export function structurePopup(s, item = null) {
  const { level, reasons } = item || assessStructure(s, state.heightIn, "unknown");
  const facts = [
    s.u != null && `Under clearance: ${feetInches(s.u)}`,
    s.o != null && `Over-deck clearance: ${feetInches(s.o)}`,
    s.l && `Location: ${esc(s.l)}`,
    s.ur && `Routes underneath: ${esc(s.ur.join(", "))}`,
    `NBI structure ${esc(s.id)}`,
  ].filter(Boolean);
  return `
    <div class="pop">
      ${heading(level, esc(describe(s)))}
      ${reasons.length ? bullets(reasons)
        : `<p class="muted">Clears a ${feetInches(state.heightIn)} load by more than a foot.</p>`}
      <div class="facts">${facts.join("<br>")}</div>
      <div class="muted">NBI clearances are measured, not posted. Posted signs are often a few inches lower: obey them.</div>
    </div>`;
}

export function turnPopup(item) {
  return `
    <div class="pop">
      ${heading(item.level, "Tight turn")}
      ${bullets(item.reasons)}
      <div class="muted">Estimated from the route's turn angle and street layout, not measured curb radii.</div>
    </div>`;
}
