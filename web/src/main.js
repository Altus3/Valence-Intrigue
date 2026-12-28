// Start here. This file connects the page's buttons to the rest of the app.
//
// What happens when a driver presses "Check route":
//
//   1. geocode()        services.js  turns the two places into coordinates
//   2. route()          services.js  asks the router for up to three routes
//   3. tilesForRoute()  geo.js       works out which data tiles they touch
//   4. analyzeRoute()   hazards.js   finds every hazard on each route
//   5. render()         panel.js     draws the map lines, cards and list
//
// The calculations (geo, scoring, storage, structures, turns, hazards) know
// nothing about the page, so Node can test them. Only main, map, panel,
// popups and state touch the browser.

// Styles must come first: map.js reads its colors from style.css.
import "leaflet/dist/leaflet.css";
import "./style.css";
import { cumulative, tilesForRoute } from "./geo.js";
import { ROUTE_BUFFER_M, analyzeRoute, hazardOrder } from "./hazards.js";
import { addPin, clearPins, crossings, drawData, fitTo, map, redrawData, structures } from "./map.js";
import { render, setMessage, showDataStatus } from "./panel.js";
import { parseRouteFile } from "./routefile.js";
import { geocode, route } from "./services.js";
import { $, loadSettings, readSettings, state, truck } from "./state.js";

// ---------------------------------------------------------------- checking routes

// Load the data along each route, find the hazards, and show the best route.
async function checkRoutes(routes) {
  setMessage("Checking crossings, bridges and turns along the route…");
  for (const r of routes) {
    // Look a little wider than we match, to be sure of having every tile.
    const keys = tilesForRoute(r.coords, crossings.tileDeg, ROUTE_BUFFER_M * 5);
    r.data = {
      crossings: await crossings.loadTiles(keys),
      structures: state.structuresReady ? await structures.loadTiles(keys) : [],
    };
  }
  state.routes = routes;
  analyzeAll();
  state.selected = routes.indexOf([...routes].sort(hazardOrder)[0]);
  render();
  fitTo(routes.flatMap((r) => r.coords), { padding: [30, 30] }); // pixels
  setMessage(state.structuresReady ? "" : "Bridge clearance data not loaded: low structures are not checked.");
}

// Work out the hazards on every route for the current truck. Each route keeps
// its data, so changing the truck doesn't mean downloading anything again.
function analyzeAll() {
  for (const r of state.routes) r.analysis = analyzeRoute(r, r.data, truck());
}

// ---------------------------------------------------------------- the route form

// Coordinates for the "from" or "to" box. If its text is still what a click
// on the map put there, use that exact spot instead of looking the text up.
async function resolvePoint(which) {
  const text = $(which).value.trim();
  const picked = state.points[which];
  if (picked && text === picked.label) return picked;
  if (!text) throw new Error(`Enter a "${which}" location`);
  return geocode(text);
}

$("route-form").addEventListener("submit", async (e) => {
  e.preventDefault(); // stop the browser from reloading the page
  readSettings();
  $("plan").disabled = true;
  try {
    setMessage("Finding route…");
    // One at a time, because the public address service limits how often we ask.
    const from = await resolvePoint("from");
    const to = await resolvePoint("to");
    clearPins();
    addPin(from, "A", "From");
    addPin(to, "B", "To");
    await checkRoutes(await route(from, to));
  } catch (err) {
    setMessage(err.message, "error");
  } finally {
    $("plan").disabled = false;
  }
});

$("route-file").addEventListener("change", async (e) => {
  const file = e.target.files[0];
  if (!file) return;
  readSettings();
  try {
    const coords = parseRouteFile(await file.text(), file.name);
    clearPins();
    // A file has only a line: no travel time, directions or intersections.
    const distance = cumulative(coords).at(-1);
    await checkRoutes([{ coords, distance, duration: null, steps: [], junctions: [] }]);
  } catch (err) {
    setMessage(`${file.name}: ${err.message}`, "error");
  }
  e.target.value = ""; // so that choosing the same file again still counts as a change
});

// Changing the truck changes every rating, both on the map and on the routes.
document.querySelectorAll('input[name="profile"], #height-ft, #height-in, #length-ft').forEach((el) =>
  el.addEventListener("change", () => {
    readSettings();
    redrawData();
    analyzeAll();
    render();
  }));

// ---------------------------------------------------------------- picking a place on the map

document.querySelectorAll(".pick").forEach((button) =>
  button.addEventListener("click", () => {
    state.picking = button.dataset.target;
    map.getContainer().classList.add("picking");
    setMessage(`Click the map to set "${state.picking}".`);
  }));

map.on("click", (e) => {
  if (!state.picking) return;
  const { lat, lng: lon } = e.latlng;
  const label = `${lat.toFixed(5)}, ${lon.toFixed(5)}`;
  state.points[state.picking] = { lat, lon, label };
  $(state.picking).value = label;
  state.picking = null;
  map.getContainer().classList.remove("picking");
  setMessage("");
});

// ---------------------------------------------------------------- starting up

async function start() {
  loadSettings();
  // allSettled() waits for both and never fails, so if one dataset is
  // missing the app still runs with the other.
  const [crossingResult, structureResult] = await Promise.allSettled([crossings.init(), structures.init()]);
  state.structuresReady = structureResult.status === "fulfilled";
  showDataStatus(crossingResult, structureResult);

  drawData();
  // The sample covers one city, so zoom to it. Real data covers the country.
  if (crossingResult.value?.sample && crossings.index.length) {
    fitTo(crossings.index.map((c) => [c.la, c.lo]), { pad: 1.5 });
  }
}

start();
