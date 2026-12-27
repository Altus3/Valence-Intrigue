// What the app currently knows: the driver's settings and the routes on show.
//
// It all lives in one object. When something changes it, main.js calls a
// function that redraws from it. Nothing redraws by itself.

import { DEFAULT_VEHICLE_FT } from "./storage.js";

const SETTINGS_KEY = "railxing.settings";
const MIN_HEIGHT_IN = 60;
const MIN_LENGTH_FT = 20;

export const $ = (id) => document.getElementById(id);

export const state = {
  // The truck
  profile: "low",               // "low" or "standard": see ALERTS in scoring.js
  heightIn: 13 * 12 + 6,        // 13 ft 6 in
  vehicleFt: DEFAULT_VEHICLE_FT,
  // The routes
  routes: [],                   // [{ coords, distance, duration, steps, junctions, data, analysis }]
  selected: 0,                  // which of them is selected
  show: { crossing: true, structure: true, turn: true }, // hazard filters
  // Choosing places by clicking on the map
  picking: null,                // "from" or "to" while waiting for a click
  points: {},                   // places picked so far: { from: { lat, lon, label }, to: ... }
  // Bridge data is optional, so the app must work without it
  structuresReady: false,
};

// The truck, in the form that hazards.js expects.
export const truck = () => ({
  profile: state.profile, heightIn: state.heightIn, vehicleFt: state.vehicleFt,
});

// Restore the truck from the last visit and show it in the form.
export function loadSettings() {
  try {
    Object.assign(state, JSON.parse(localStorage.getItem(SETTINGS_KEY) || "{}"));
  } catch { /* storage is blocked or damaged: keep the defaults */ }
  document.querySelector(`input[name="profile"][value="${state.profile}"]`).checked = true;
  $("height-ft").value = Math.floor(state.heightIn / 12);
  $("height-in").value = Math.round(state.heightIn % 12);
  $("length-ft").value = state.vehicleFt;
}

// Read the truck from the form and remember it for next time.
export function readSettings() {
  state.profile = document.querySelector('input[name="profile"]:checked').value;
  const feet = parseFloat($("height-ft").value) || 0;
  const inches = parseFloat($("height-in").value) || 0;
  state.heightIn = Math.max(MIN_HEIGHT_IN, feet * 12 + inches);
  state.vehicleFt = Math.max(MIN_LENGTH_FT, parseFloat($("length-ft").value) || DEFAULT_VEHICLE_FT);
  localStorage.setItem(SETTINGS_KEY, JSON.stringify(truck()));
}
