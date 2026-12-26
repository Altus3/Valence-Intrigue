import L from "leaflet";
import "leaflet/dist/leaflet.css";
import "./style.css";
import {
  ALERT_LABEL, METERS_PER_MILE, alertsFor, cumulative, effectiveScore, tileKey, tilesForRoute,
} from "./geo.js";
import { KINDS, ROUTE_BUFFER_M, analyzeRoute, crossingLevel, hazardOrder, structureLevel } from "./hazards.js";
import { parseRouteFile } from "./routefile.js";
import { CONFIG, crossingData, geocode, route, structureData } from "./services.js";
import { DEFAULT_VEHICLE_FT, assessStorage } from "./storage.js";
import { assessStructure, describe, feetInches } from "./structures.js";

const ALL_POINTS_ZOOM = 11;
const LEVEL_LABEL = { high: "High", medium: "Medium", low: "Low", none: "No flags" };
const KIND_LABEL = { crossing: "Rail crossing", structure: "Low bridge", turn: "Tight turn" };
const SETTINGS_KEY = "railxing.settings";

const $ = (id) => document.getElementById(id);
const esc = (s) =>
  String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);

const state = {
  profile: "low",
  heightIn: 13 * 12 + 6,
  vehicleFt: DEFAULT_VEHICLE_FT,
  show: { crossing: true, structure: true, turn: true },
  routes: [],      // [{ coords, distance, duration, steps, junctions, analysis }]
  selected: 0,
  picking: null,   // "from" | "to" | null
  points: {},      // from/to picked on the map: { lat, lon, label }
};
const opts = () => ({ profile: state.profile, heightIn: state.heightIn, vehicleFt: state.vehicleFt });

// ---------------------------------------------------------------- settings
function loadSettings() {
  try {
    Object.assign(state, JSON.parse(localStorage.getItem(SETTINGS_KEY) || "{}"));
  } catch { /* ignore */ }
  document.querySelector(`input[name="profile"][value="${state.profile}"]`).checked = true;
  $("height-ft").value = Math.floor(state.heightIn / 12);
  $("height-in").value = Math.round(state.heightIn % 12);
  $("length-ft").value = state.vehicleFt;
}

function readSettings() {
  state.profile = document.querySelector('input[name="profile"]:checked').value;
  const ft = parseFloat($("height-ft").value) || 0;
  const inch = parseFloat($("height-in").value) || 0;
  state.heightIn = Math.max(60, ft * 12 + inch);
  state.vehicleFt = Math.max(20, parseFloat($("length-ft").value) || DEFAULT_VEHICLE_FT);
  localStorage.setItem(SETTINGS_KEY, JSON.stringify({
    profile: state.profile, heightIn: state.heightIn, vehicleFt: state.vehicleFt,
  }));
}

// ---------------------------------------------------------------- map
const map = L.map("map", { preferCanvas: true, zoomControl: true }).setView([39.5, -98.35], 5);
L.tileLayer(CONFIG.tileUrl, { maxZoom: 19, attribution: CONFIG.tileAttribution }).addTo(map);
const renderer = L.canvas({ padding: 0.3 });

const crossingTileLayer = L.layerGroup().addTo(map);  // every crossing, zoom >= 11
const crossingIndexLayer = L.layerGroup().addTo(map); // medium/high crossings, always
const structureTileLayer = L.layerGroup().addTo(map);
const structureIndexLayer = L.layerGroup().addTo(map);
const routeLayer = L.layerGroup().addTo(map);
const routeHitLayer = L.layerGroup().addTo(map);      // hazards on the selected route
const pinLayer = L.layerGroup().addTo(map);

const crossings = crossingData();
const structures = structureData();
let structuresReady = false;

// Canvas markers cannot read CSS variables, so resolve the palette once.
const css = getComputedStyle(document.documentElement);
const COLORS = Object.fromEntries(
  ["high", "medium", "low", "none"].map((k) => [k, css.getPropertyValue(`--${k}`).trim() || "#888"]),
);

function crossingStyle(lv, emphasis = false) {
  const base = { high: 7, medium: 6, low: 4, none: 3 }[lv];
  return {
    renderer,
    radius: emphasis ? base + 3 : base,
    color: emphasis ? "#111" : "#fff",
    weight: emphasis ? 2 : 1,
    fillColor: COLORS[lv],
    fillOpacity: lv === "none" ? 0.7 : 0.95,
  };
}

// Structures are squares and turns diamonds, so the shape says what it is
// and the colour says how bad.
function shapeIcon(shape, lv, emphasis = false) {
  const size = (emphasis ? 18 : { high: 13, medium: 12, low: 10, none: 8 }[lv]);
  return L.divIcon({
    className: "",
    html: `<span class="sym ${shape} ${lv}${emphasis ? " em" : ""}" style="width:${size}px;height:${size}px"></span>`,
    iconSize: [size, size],
    iconAnchor: [size / 2, size / 2],
  });
}

// Start/end pins. Leaflet's default image icons do not survive bundling.
const pinIcon = (label) => L.divIcon({ className: "", html: `<span class="pin"><b>${label}</b></span>`, iconSize: [26, 26], iconAnchor: [13, 26] });

function placeOf(c) {
  return [c.st || c.hw, c.ci, c.s].filter(Boolean).map(esc).join(", ");
}

function crossingPopup(c, item = null) {
  const lv = item ? item.level : crossingLevel(c, opts());
  const storage = item ? item.storage : assessStorage(c, state.vehicleFt);
  const reasons = item ? item.reasons : [...(c.r || []), ...storage.reasons];
  const alerts = alertsFor({ ...c, sg: storage.points }, state.profile);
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
  const place = placeOf(c);
  return `
    <div class="pop">
      <div class="pop-head"><span class="badge ${lv}">${LEVEL_LABEL[lv]}</span>
        <b>Rail crossing ${esc(c.id)}</b></div>
      ${place ? `<div>${place}</div>` : ""}
      ${alerts.length ? `<div class="alerts">${alerts.map((k) => `<span class="alert ${k}">${ALERT_LABEL[k]}</span>`).join("")}</div>` : ""}
      <div class="scores">Hang-up risk ${c.cl || 0}/100 · Strike history ${c.sk || 0}/100${
        c.tu ? ` · Turn at crossing ${c.tu}/100` : ""}${storage.points ? ` · Stop past tracks ${storage.points}/100` : ""}</div>
      ${reasons.length ? `<ul>${reasons.map((r) => `<li>${esc(r)}</li>`).join("")}</ul>`
        : `<p class="muted">No hazard flags in FRA records.</p>`}
      ${facts.length ? `<div class="facts">${facts.join("<br>")}</div>` : ""}
    </div>`;
}

function structurePopup(s, item = null) {
  const a = item ? { level: item.level, reasons: item.reasons } : assessStructure(s, state.heightIn, "unknown");
  const facts = [
    s.u != null && `Under clearance: ${feetInches(s.u)}`,
    s.o != null && `Over-deck clearance: ${feetInches(s.o)}`,
    s.l && `Location: ${esc(s.l)}`,
    s.ur && `Routes underneath: ${esc(s.ur.join(", "))}`,
    `NBI structure ${esc(s.id)}`,
  ].filter(Boolean);
  return `
    <div class="pop">
      <div class="pop-head"><span class="badge ${a.level}">${LEVEL_LABEL[a.level]}</span>
        <b>${esc(describe(s))}</b></div>
      ${a.reasons.length ? `<ul>${a.reasons.map((r) => `<li>${esc(r)}</li>`).join("")}</ul>`
        : `<p class="muted">Clears a ${feetInches(state.heightIn)} load by more than a foot.</p>`}
      <div class="facts">${facts.join("<br>")}</div>
      <div class="muted">NBI clearances are measured, not posted. Posted signs are often a few inches lower: obey them.</div>
    </div>`;
}

function turnPopup(t) {
  return `
    <div class="pop">
      <div class="pop-head"><span class="badge ${t.level}">${LEVEL_LABEL[t.level]}</span><b>Tight turn</b></div>
      <ul>${t.reasons.map((r) => `<li>${esc(r)}</li>`).join("")}</ul>
      <div class="muted">Estimated from the route's turn angle and street layout, not measured curb radii.</div>
    </div>`;
}

function crossingMarker(c, emphasis = false, item = null) {
  const lv = item ? item.level : crossingLevel(c, opts());
  return L.circleMarker([c.la, c.lo], crossingStyle(lv, emphasis)).bindPopup(() => crossingPopup(c, item));
}

function structureMarker(s, emphasis = false, item = null) {
  const lv = item ? item.level : structureLevel(s, opts());
  return L.marker([s.la, s.lo], { icon: shapeIcon("square", lv, emphasis), zIndexOffset: emphasis ? 1000 : 0 })
    .bindPopup(() => structurePopup(s, item));
}

function drawIndexes() {
  crossingIndexLayer.clearLayers();
  const sorted = [...crossings.index].sort((a, b) => effectiveScore(a, state.profile) - effectiveScore(b, state.profile));
  for (const c of sorted) crossingIndexLayer.addLayer(crossingMarker(c));
  structureIndexLayer.clearLayers();
  if (structuresReady) for (const s of structures.index) structureIndexLayer.addLayer(structureMarker(s));
}

// Draws every point of a tiled dataset in view, from zoom 11.
function tileDrawer(dataset, group, skip, make) {
  const layers = new Map();
  const draw = async () => {
    if (!dataset.meta) return;
    if (map.getZoom() < ALL_POINTS_ZOOM) { group.clearLayers(); layers.clear(); return; }
    const b = map.getBounds(), deg = dataset.tileDeg, wanted = new Set();
    for (let lat = Math.floor(b.getSouth() / deg) * deg; lat <= b.getNorth(); lat += deg)
      for (let lon = Math.floor(b.getWest() / deg) * deg; lon <= b.getEast(); lon += deg)
        wanted.add(tileKey(lat, lon, deg));
    for (const [k, layer] of layers) if (!wanted.has(k)) { group.removeLayer(layer); layers.delete(k); }
    for (const k of wanted) {
      if (layers.has(k) || !dataset.available.has(k)) continue;
      const layer = L.layerGroup();
      layers.set(k, layer);
      const recs = await dataset.tile(k);
      if (layers.get(k) !== layer) continue; // panned away meanwhile
      for (const r of recs) if (!skip(r)) layer.addLayer(make(r));
      group.addLayer(layer);
    }
  };
  draw.reset = () => { group.clearLayers(); layers.clear(); draw(); };
  return draw;
}

const indexedStructures = new Set();
const drawCrossingTiles = tileDrawer(crossings, crossingTileLayer, (c) => c.lv === "high" || c.lv === "medium",
  (c) => crossingMarker(c));
const drawStructureTiles = tileDrawer(structures, structureTileLayer, (s) => indexedStructures.has(s.id),
  (s) => structureMarker(s));
map.on("moveend", () => { drawCrossingTiles(); if (structuresReady) drawStructureTiles(); });

function redrawAll() {
  drawIndexes();
  drawCrossingTiles.reset();
  if (structuresReady) drawStructureTiles.reset();
  reanalyze();
}

// ---------------------------------------------------------------- routes
function setMessage(text, kind = "") {
  const el = $("message");
  el.textContent = text;
  el.className = kind;
}

async function analyze(routes) {
  setMessage("Checking crossings, bridges and turns along the route…");
  for (const r of routes) {
    const keys = tilesForRoute(r.coords, crossings.tileDeg, ROUTE_BUFFER_M * 5);
    r.data = {
      crossings: await crossings.loadTiles(keys),
      structures: structuresReady ? await structures.loadTiles(keys) : [],
    };
  }
  state.routes = routes;
  reanalyze(false);
  state.selected = routes.indexOf([...routes].sort(hazardOrder)[0]);
  render();
  map.fitBounds(L.latLngBounds(routes.flatMap((r) => r.coords)), { padding: [30, 30] });
  setMessage(structuresReady ? "" : "Bridge clearance data not loaded: low structures are not checked.");
}

function reanalyze(draw = true) {
  for (const r of state.routes) r.analysis = analyzeRoute(r, r.data, opts());
  if (draw) render();
}

function fmtDuration(s) {
  if (s == null) return "";
  const h = Math.floor(s / 3600), m = Math.round((s % 3600) / 60);
  return h ? `${h} h ${m} min` : `${m} min`;
}

const plural = (n, one, many = one + "s") => `${n} ${n === 1 ? one : many}`;

function kindSummary(a) {
  const k = a.byKind;
  return [
    k.crossing && plural(k.crossing, "crossing"),
    k.storage && `${k.storage} stop past tracks`,
    k.structure && plural(k.structure, "low structure"),
    k.turn && plural(k.turn, "tight turn"),
  ].filter(Boolean).join(" · ") || "No flagged hazards";
}

function itemTitle(it) {
  if (it.kind === "crossing") return placeOf(it.ref) || `Crossing ${esc(it.ref.id)}`;
  if (it.kind === "structure") return esc(it.title);
  return `${it.dir === "right" ? "Right" : "Left"} turn, about ${it.defl}°`;
}

function render() {
  routeLayer.clearLayers();
  routeHitLayer.clearLayers();
  const routes = state.routes;
  const best = [...routes].sort(hazardOrder)[0];

  routes.forEach((r, i) => {
    if (i === state.selected) return;
    L.polyline(r.coords, { color: "#6b7280", weight: 5, opacity: 0.6 })
      .on("click", () => { state.selected = i; render(); })
      .addTo(routeLayer);
  });
  const sel = routes[state.selected];
  if (sel) L.polyline(sel.coords, { color: "#1d4ed8", weight: 6, opacity: 0.85 }).addTo(routeLayer);

  $("routes").innerHTML = routes.length > 1 || routes[0]?.duration != null
    ? routes.map((r, i) => `
      <button class="route-card ${i === state.selected ? "selected" : ""}" data-i="${i}">
        <div class="route-title">Route ${String.fromCharCode(65 + i)}
          ${r === best && routes.length > 1 ? '<span class="best">Fewest hazards</span>' : ""}</div>
        <div class="muted">${(r.distance / METERS_PER_MILE).toFixed(1)} mi${r.duration != null ? " · " + fmtDuration(r.duration) : ""}</div>
        <div class="counts">
          <span class="badge high">${r.analysis.counts.high} high</span>
          <span class="badge medium">${r.analysis.counts.medium} medium</span>
          <span class="badge low">${r.analysis.counts.low} low</span>
        </div>
        <div class="muted kinds">${kindSummary(r.analysis)}</div>
      </button>`).join("")
    : "";
  document.querySelectorAll(".route-card").forEach((el) =>
    el.addEventListener("click", () => { state.selected = +el.dataset.i; render(); }));

  if (!sel) { $("hazards").innerHTML = ""; return; }
  const a = sel.analysis;
  const flagged = a.items.filter((it) => it.level !== "none");
  const shown = flagged.filter((it) => state.show[it.kind]);

  const markers = new Map();
  a.items.forEach((it, i) => {
    let m;
    if (it.kind === "crossing") m = crossingMarker(it.ref, true, it);
    else if (it.kind === "structure") m = structureMarker(it.ref, true, it);
    else m = L.marker(it.location, { icon: shapeIcon("diamond", it.level, true), zIndexOffset: 1000 })
      .bindPopup(() => turnPopup(it));
    if (it.level === "none" || state.show[it.kind]) routeHitLayer.addLayer(m);
    markers.set(i, m);
  });

  const count = (k) => flagged.filter((it) => it.kind === k).length;
  const clean = a.crossingsOnRoute - flagged.filter((it) => it.kind === "crossing").length;
  $("hazards").innerHTML = `
    <h2>Hazards on route ${String.fromCharCode(65 + state.selected)}</h2>
    <div class="filters">${KINDS.map((k) => `
      <label><input type="checkbox" data-kind="${k}" ${state.show[k] ? "checked" : ""}/>
        <span class="sym ${k === "crossing" ? "circle" : k === "structure" ? "square" : "diamond"} none"></span>
        ${KIND_LABEL[k]} (${count(k)})</label>`).join("")}</div>
    ${shown.length ? "" : `<p class="ok">No flagged hazards ${flagged.length ? "of the kinds shown" : "on this route"}.</p>`}
    <ol class="xings">${a.items.map((it, i) => {
      if (it.level === "none" || !state.show[it.kind]) return "";
      return `<li data-i="${i}">
        <div class="mile">mi ${(it.along / METERS_PER_MILE).toFixed(1)}</div>
        <div><span class="badge ${it.level}">${LEVEL_LABEL[it.level]}</span>
          <span class="kind">${KIND_LABEL[it.kind]}</span> ${itemTitle(it)}
          ${it.tags?.length ? `<div class="tags">${it.tags.map((t) => `<span>${esc(t)}</span>`).join("")}</div>` : ""}
          <div class="reasons">${it.reasons.map(esc).join(" · ")}</div></div></li>`;
    }).join("")}</ol>
    ${clean > 0 ? `<p class="muted">${plural(clean, "other rail crossing")} on this route ${clean === 1 ? "has" : "have"} no flags.</p>` : ""}`;

  document.querySelectorAll(".filters input").forEach((el) =>
    el.addEventListener("change", () => { state.show[el.dataset.kind] = el.checked; render(); }));
  document.querySelectorAll(".xings li").forEach((el) =>
    el.addEventListener("click", () => {
      const m = markers.get(+el.dataset.i);
      map.setView(m.getLatLng(), Math.max(map.getZoom(), 16));
      m.openPopup();
    }));
}

async function resolvePoint(which) {
  const text = $(which).value.trim();
  const picked = state.points[which];
  if (picked && text === picked.label) return picked;
  if (!text) throw new Error(`Enter a "${which}" location`);
  return geocode(text);
}

$("route-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  readSettings();
  $("plan").disabled = true;
  try {
    setMessage("Finding route…");
    const [from, to] = [await resolvePoint("from"), await resolvePoint("to")];
    pinLayer.clearLayers();
    L.marker([from.lat, from.lon], { title: "From", icon: pinIcon("A") }).addTo(pinLayer);
    L.marker([to.lat, to.lon], { title: "To", icon: pinIcon("B") }).addTo(pinLayer);
    await analyze(await route(from, to));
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
    const cum = cumulative(coords);
    pinLayer.clearLayers();
    await analyze([{ coords, distance: cum[cum.length - 1], duration: null, steps: [], junctions: [] }]);
  } catch (err) {
    setMessage(`${file.name}: ${err.message}`, "error");
  }
  e.target.value = "";
});

document.querySelectorAll(".pick").forEach((btn) =>
  btn.addEventListener("click", () => {
    state.picking = btn.dataset.target;
    map.getContainer().classList.add("picking");
    setMessage(`Click the map to set "${state.picking}".`);
  }));

map.on("click", (e) => {
  if (!state.picking) return;
  const label = `${e.latlng.lat.toFixed(5)}, ${e.latlng.lng.toFixed(5)}`;
  state.points[state.picking] = { lat: e.latlng.lat, lon: e.latlng.lng, label };
  $(state.picking).value = label;
  state.picking = null;
  map.getContainer().classList.remove("picking");
  setMessage("");
});

document.querySelectorAll('input[name="profile"], #height-ft, #height-in, #length-ft').forEach((el) =>
  el.addEventListener("change", () => { readSettings(); redrawAll(); }));

// ---------------------------------------------------------------- start
(async () => {
  loadSettings();
  const [cRes, sRes] = await Promise.allSettled([crossings.init(), structures.init()]);
  const status = [];
  if (cRes.status === "fulfilled") {
    const meta = cRes.value, lv = meta.levels || {};
    status.push(
      `${meta.sample ? '<b class="warn">SYNTHETIC SAMPLE DATA, not real crossings or bridges.</b> ' : ""}` +
      `${meta.crossings.toLocaleString()} open at-grade crossings · ` +
      `<span class="badge high">${(lv.high || 0).toLocaleString()} high</span> ` +
      `<span class="badge medium">${(lv.medium || 0).toLocaleString()} medium</span>`);
    const al = meta.alerts || {};
    if (al.turn || al.storage)
      status.push(`${(al.storage || 0).toLocaleString()} with a stop past the tracks · ` +
        `${(al.turn || 0).toLocaleString()} with a turn at the crossing`);
  } else {
    status.push(`<b class="warn">No crossing data found.</b> Build it with the pipeline (see README). ` +
      `<span class="muted">${esc(cRes.reason.message)}</span>`);
  }
  if (sRes.status === "fulfilled") {
    structuresReady = true;
    for (const s of structures.index) indexedStructures.add(s.id);
    status.push(`${sRes.value.structures.toLocaleString()} bridges and overpasses under ${sRes.value.max_ft} ft`);
  } else {
    status.push('<span class="muted">No bridge clearance data (run railxing.structures).</span>');
  }
  if (cRes.status === "fulfilled") status.push(`<span class="muted">Data built ${esc(cRes.value.generated.slice(0, 10))}</span>`);
  $("data-status").innerHTML = status.join("<br>");

  drawIndexes();
  if (cRes.value?.sample && crossings.index.length) {
    map.fitBounds(L.latLngBounds(crossings.index.map((c) => [c.la, c.lo])).pad(1.5));
  }
  drawCrossingTiles();
  if (structuresReady) drawStructureTiles();
})();
