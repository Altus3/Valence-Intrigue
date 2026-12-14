import L from "leaflet";
import "leaflet/dist/leaflet.css";
import "./style.css";
import {
  ALERT_LABEL, METERS_PER_MILE, alertsFor, cumulative, effectiveLevel, effectiveScore, matchCrossings,
  tileKey, tilesForRoute,
} from "./geo.js";
import { parseRouteFile } from "./routefile.js";
import { CONFIG, CrossingData, geocode, route } from "./services.js";

const ALL_CROSSINGS_ZOOM = 11;
const ROUTE_BUFFER_M = 30;
const LEVEL_RANK = { high: 3, medium: 2, low: 1, none: 0 };
const LEVEL_LABEL = { high: "High", medium: "Medium", low: "Low", none: "No flags" };

const $ = (id) => document.getElementById(id);
const esc = (s) =>
  String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);

const state = {
  profile: "low",
  routes: [],      // [{ coords, distance, duration, matches, counts }]
  selected: 0,
  picking: null,   // "from" | "to" | null
  points: {},      // from/to picked on the map: { lat, lon }
};

// ---------------------------------------------------------------- map
const map = L.map("map", { preferCanvas: true, zoomControl: true }).setView([39.5, -98.35], 5);
L.tileLayer(CONFIG.tileUrl, { maxZoom: 19, attribution: CONFIG.tileAttribution }).addTo(map);
const renderer = L.canvas({ padding: 0.3 });

const allLayer = L.layerGroup().addTo(map);       // every crossing, zoom >= 11
const hazardLayer = L.layerGroup().addTo(map);    // medium/high, always
const routeLayer = L.layerGroup().addTo(map);
const routeHitLayer = L.layerGroup().addTo(map);  // crossings on the selected route
const pinLayer = L.layerGroup().addTo(map);

const data = new CrossingData();
const tileLayers = new Map(); // tile key -> layer of its crossings
const markerById = new Map();

// Canvas markers cannot read CSS variables, so resolve the palette once.
const css = getComputedStyle(document.documentElement);
const COLORS = Object.fromEntries(
  ["high", "medium", "low", "none"].map((k) => [k, css.getPropertyValue(`--${k}`).trim() || "#888"]),
);

function markerStyle(c, emphasis = false) {
  const lv = effectiveLevel(c, state.profile);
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

function popupHtml(c) {
  const lv = effectiveLevel(c, state.profile);
  const place = [c.st || c.hw, c.ci, c.s].filter(Boolean).map(esc).join(", ");
  const facts = [
    c.rr && `Railroad: ${esc(c.rr)}`,
    c.wd && `Warning: ${esc(c.wd)}${c.ac === 0 ? " (passive)" : ""}`,
    c.tr != null && `Trains/day: ${esc(c.tr)}`,
    c.sp != null && `Max train speed: ${esc(c.sp)} mph`,
    c.tk != null && `Main tracks: ${esc(c.tk)}`,
    c.pt != null && `Trucks: ${esc(c.pt)}% of traffic`,
    c.ix != null && `Nearest intersection: ${c.ix ? `${esc(c.ix)} ft` : "at the crossing"}` +
      (c.ia != null ? `, ${esc(c.ia)}° turn` : ""),
    c.sd != null && `Room past the tracks before a stop: ${esc(c.sd)} ft`,
    c.pv && "Private crossing",
  ].filter(Boolean);
  const reasons = (c.r || []).map((r) => `<li>${esc(r)}</li>`).join("");
  return `
    <div class="pop">
      <div class="pop-head"><span class="badge ${lv}">${LEVEL_LABEL[lv]}</span>
        <b>Crossing ${esc(c.id)}</b></div>
      ${place ? `<div>${place}</div>` : ""}
      ${alertChips(c)}
      <div class="scores">Clearance risk ${c.cl || 0}/100 · Strike history ${c.sk || 0}/100${
        c.tu ? ` · Tight turn ${c.tu}/100` : ""}${c.sg ? ` · Stop past tracks ${c.sg}/100` : ""}</div>
      ${reasons ? `<ul>${reasons}</ul>` : `<p class="muted">No hazard flags in FRA records.</p>`}
      ${facts.length ? `<div class="facts">${facts.join("<br>")}</div>` : ""}
    </div>`;
}

function alertChips(c) {
  const keys = alertsFor(c, state.profile);
  return keys.length
    ? `<div class="alerts">${keys.map((k) => `<span class="alert ${k}">${ALERT_LABEL[k]}</span>`).join("")}</div>`
    : "";
}

function addMarker(layer, c, emphasis = false) {
  const m = L.circleMarker([c.la, c.lo], markerStyle(c, emphasis)).bindPopup(() => popupHtml(c));
  m.crossing = c;
  layer.addLayer(m);
  return m;
}

function drawHazards() {
  hazardLayer.clearLayers();
  // low first so high-risk markers draw on top
  const sorted = [...data.hazards].sort((a, b) => effectiveScore(a, state.profile) - effectiveScore(b, state.profile));
  for (const c of sorted) markerById.set(c.id, addMarker(hazardLayer, c));
}

async function drawVisibleTiles() {
  if (!data.meta) return;
  if (map.getZoom() < ALL_CROSSINGS_ZOOM) {
    allLayer.clearLayers();
    tileLayers.clear();
    return;
  }
  const b = map.getBounds();
  const deg = data.tileDeg;
  const wanted = new Set();
  for (let lat = Math.floor(b.getSouth() / deg) * deg; lat <= b.getNorth(); lat += deg)
    for (let lon = Math.floor(b.getWest() / deg) * deg; lon <= b.getEast(); lon += deg)
      wanted.add(tileKey(lat, lon, deg));
  for (const [k, layer] of tileLayers) {
    if (!wanted.has(k)) {
      allLayer.removeLayer(layer);
      tileLayers.delete(k);
    }
  }
  for (const k of wanted) {
    if (tileLayers.has(k) || !data.available.has(k)) continue;
    const layer = L.layerGroup();
    tileLayers.set(k, layer);
    const recs = await data.tile(k);
    if (tileLayers.get(k) !== layer) continue; // panned away meanwhile
    // hazards are already drawn by hazardLayer
    for (const c of recs) if (c.lv === "none" || c.lv === "low") addMarker(layer, c);
    allLayer.addLayer(layer);
  }
}
map.on("moveend", drawVisibleTiles);

// ---------------------------------------------------------------- routes
function setMessage(text, kind = "") {
  const el = $("message");
  el.textContent = text;
  el.className = kind;
}

function summarize(matches) {
  const counts = { high: 0, medium: 0, low: 0, none: 0, turn: 0, storage: 0 };
  for (const m of matches) {
    counts[effectiveLevel(m.crossing, state.profile)]++;
    for (const k of alertsFor(m.crossing, state.profile)) if (k in counts) counts[k]++;
  }
  return counts;
}

function hazardOrder(a, b) {
  return b.counts.high - a.counts.high || b.counts.medium - a.counts.medium ||
    (a.duration ?? a.distance) - (b.duration ?? b.distance);
}

async function analyze(routes) {
  setMessage("Checking crossings along the route…");
  for (const r of routes) {
    const keys = tilesForRoute(r.coords, data.tileDeg, ROUTE_BUFFER_M * 3);
    const crossings = await data.loadTiles(keys);
    r.matches = matchCrossings(r.coords, crossings, ROUTE_BUFFER_M);
  }
  state.routes = routes;
  recount();
  // Start on the alternative with the fewest serious hazards.
  state.selected = routes.indexOf([...routes].sort((a, b) => -hazardOrder(a, b))[0]);
  render();
  map.fitBounds(L.latLngBounds(routes.flatMap((r) => r.coords)), { padding: [30, 30] });
  setMessage("");
}

function recount() {
  for (const r of state.routes) r.counts = summarize(r.matches);
}

function fmtDuration(s) {
  if (s == null) return "";
  const h = Math.floor(s / 3600), m = Math.round((s % 3600) / 60);
  return h ? `${h} h ${m} min` : `${m} min`;
}

function render() {
  routeLayer.clearLayers();
  routeHitLayer.clearLayers();
  const routes = state.routes;
  const best = [...routes].sort((a, b) => -hazardOrder(a, b))[0];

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
          <span class="badge high">${r.counts.high} high</span>
          <span class="badge medium">${r.counts.medium} medium</span>
          <span class="badge low">${r.counts.low} low</span>
          <span class="muted">${r.matches.length} crossings</span>
        </div>
        ${r.counts.turn || r.counts.storage ? `<div class="counts">
          ${r.counts.turn ? `<span class="alert turn">${r.counts.turn} tight turn</span>` : ""}
          ${r.counts.storage ? `<span class="alert storage">${r.counts.storage} stop past tracks</span>` : ""}
        </div>` : ""}
      </button>`).join("")
    : "";
  document.querySelectorAll(".route-card").forEach((el) =>
    el.addEventListener("click", () => { state.selected = +el.dataset.i; render(); }));

  if (!sel) { $("crossings").innerHTML = ""; return; }
  const list = sel.matches.filter((m) => effectiveLevel(m.crossing, state.profile) !== "none");
  const hits = new Map();
  for (const m of sel.matches) hits.set(m.crossing.id, addMarker(routeHitLayer, m.crossing, true));

  const clean = sel.matches.length - list.length;
  $("crossings").innerHTML = `
    <h2>Crossings on route ${String.fromCharCode(65 + state.selected)}</h2>
    ${list.length ? "" : `<p class="ok">No flagged crossings among the ${sel.matches.length} on this route.</p>`}
    <ol class="xings">${list.map((m) => {
      const c = m.crossing, lv = effectiveLevel(c, state.profile);
      const place = [c.st || c.hw, c.ci, c.s].filter(Boolean).map(esc).join(", ");
      return `<li data-id="${esc(c.id)}">
        <div class="mile">mi ${(m.along / METERS_PER_MILE).toFixed(1)}</div>
        <div><span class="badge ${lv}">${LEVEL_LABEL[lv]}</span> ${place || "Crossing " + esc(c.id)}
          ${alertChips(c)}
          <div class="reasons">${(c.r || []).map(esc).join(" · ")}</div></div></li>`;
    }).join("")}</ol>
    ${list.length && clean ? `<p class="muted">${clean} other crossing${clean > 1 ? "s on this route have" : " on this route has"} no flags.</p>` : ""}`;
  document.querySelectorAll(".xings li").forEach((el) =>
    el.addEventListener("click", () => {
      const m = hits.get(el.dataset.id);
      map.setView(m.getLatLng(), Math.max(map.getZoom(), 15));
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
  $("plan").disabled = true;
  try {
    setMessage("Finding route…");
    const [from, to] = [await resolvePoint("from"), await resolvePoint("to")];
    pinLayer.clearLayers();
    L.marker([from.lat, from.lon], { title: "From" }).addTo(pinLayer);
    L.marker([to.lat, to.lon], { title: "To" }).addTo(pinLayer);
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
  try {
    const coords = parseRouteFile(await file.text(), file.name);
    const cum = cumulative(coords);
    pinLayer.clearLayers();
    await analyze([{ coords, distance: cum[cum.length - 1], duration: null }]);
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

document.querySelectorAll('input[name="profile"]').forEach((el) =>
  el.addEventListener("change", () => {
    state.profile = el.value;
    drawHazards();
    allLayer.clearLayers();
    tileLayers.clear();
    drawVisibleTiles();
    recount();
    render();
  }));

// ---------------------------------------------------------------- start
(async () => {
  try {
    const meta = await data.init();
    const lv = meta.levels || {};
    $("data-status").innerHTML =
      `${meta.sample ? '<b class="warn">SYNTHETIC SAMPLE DATA, not real crossings.</b> ' : ""}` +
      `${meta.crossings.toLocaleString()} open at-grade crossings · ` +
      `<span class="badge high">${(lv.high || 0).toLocaleString()} high</span> ` +
      `<span class="badge medium">${(lv.medium || 0).toLocaleString()} medium</span>` +
      `<div class="muted">Data built ${esc(meta.generated.slice(0, 10))}</div>`;
    drawHazards();
    if (meta.sample && data.hazards.length) {
      map.fitBounds(L.latLngBounds(data.hazards.map((c) => [c.la, c.lo])).pad(1.5));
    }
    drawVisibleTiles();
  } catch (err) {
    $("data-status").innerHTML =
      `<b class="warn">No crossing data found.</b> Build it with the pipeline (see README). <span class="muted">${esc(err.message)}</span>`;
  }
})();
