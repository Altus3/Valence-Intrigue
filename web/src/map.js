// The map: its layers, its markers, and loading data as the driver moves it.
//
// We use Leaflet (https://leafletjs.com). In Leaflet a "layer group" is a
// set of things on the map that can be added or cleared together.
//
// Markers appear in two ways, because there are far too many to draw at once:
//   * index layers show the worst records nationwide, at any zoom
//   * tile layers show every record in view, once zoomed in far enough
//
// Shape says what a marker is (circle for a crossing, square for a bridge,
// diamond for a turn) and color says how bad it is.

import L from "leaflet";
import { tileKey } from "./geo.js";
import { crossingLevel, structureLevel } from "./hazards.js";
import { crossingPopup, structurePopup, turnPopup } from "./popups.js";
import { effectiveScore } from "./scoring.js";
import { CONFIG, crossingData, structureData } from "./services.js";
import { state, truck } from "./state.js";

// From this zoom level (about the size of a city) every record is drawn.
// index.html mentions the number in the legend.
const ALL_POINTS_ZOOM = 11;
const ROUTE_COLOR = "#1d4ed8";
const OTHER_ROUTE_COLOR = "#6b7280";

export const crossings = crossingData();
export const structures = structureData();

export const map = L.map("map", { preferCanvas: true, zoomControl: true }).setView([39.5, -98.35], 5);
L.tileLayer(CONFIG.tileUrl, { maxZoom: 19, attribution: CONFIG.tileAttribution }).addTo(map);

// Later groups are created above earlier ones.
const addGroup = () => L.layerGroup().addTo(map);
const crossingTileLayer = addGroup();
const crossingIndexLayer = addGroup();
const structureTileLayer = addGroup();
const structureIndexLayer = addGroup();
const routeLayer = addGroup();
const routeHazardLayer = addGroup();
const pinLayer = addGroup();

// ---------------------------------------------------------------- markers

// Crossings are drawn on one shared canvas (a single picture) rather than as
// separate page elements, which keeps the map quick with thousands of them.
const renderer = L.canvas({ padding: 0.3 });

// A canvas can't read colors from the stylesheet, so look them up once here.
// This is why main.js must import style.css before this file.
const css = getComputedStyle(document.documentElement);
const COLORS = Object.fromEntries(
  ["high", "medium", "low", "none"].map((level) => [level, css.getPropertyValue(`--${level}`).trim() || "#888"]),
);
const CIRCLE_RADIUS = { high: 7, medium: 6, low: 4, none: 3 };
const SHAPE_SIZE = { high: 13, medium: 12, low: 10, none: 8 };

// Each function below takes an optional `item` from analyzeRoute(). Markers
// with one are on the selected route, so they are drawn larger with a dark
// edge. Popups are passed as functions so that their HTML is only built when
// one is opened, using the truck settings at that moment.

function crossingMarker(c, item = null) {
  const level = item ? item.level : crossingLevel(c, truck());
  return L.circleMarker([c.la, c.lo], {
    renderer,
    radius: CIRCLE_RADIUS[level] + (item ? 3 : 0),
    color: item ? "#111" : "#fff",
    weight: item ? 2 : 1,
    fillColor: COLORS[level],
    fillOpacity: level === "none" ? 0.7 : 0.95,
  }).bindPopup(() => crossingPopup(c, item));
}

function structureMarker(s, item = null) {
  const level = item ? item.level : structureLevel(s, truck());
  return shapeMarker("square", [s.la, s.lo], level, Boolean(item))
    .bindPopup(() => structurePopup(s, item));
}

function turnMarker(item) {
  return shapeMarker("diamond", item.location, item.level, true).bindPopup(() => turnPopup(item));
}

function shapeMarker(shape, location, level, onRoute) {
  const size = onRoute ? 18 : SHAPE_SIZE[level];
  const icon = L.divIcon({
    className: "",
    html: `<span class="sym ${shape} ${level}${onRoute ? " em" : ""}" style="width:${size}px;height:${size}px"></span>`,
    iconSize: [size, size],
    iconAnchor: [size / 2, size / 2],
  });
  return L.marker(location, { icon, zIndexOffset: onRoute ? 1000 : 0 });
}

// ---------------------------------------------------------------- index layers

function drawIndexes() {
  crossingIndexLayer.clearLayers();
  // Draw the worst last so that they end up on top.
  const mildestFirst = [...crossings.index].sort(
    (a, b) => effectiveScore(a, state.profile) - effectiveScore(b, state.profile));
  for (const c of mildestFirst) crossingIndexLayer.addLayer(crossingMarker(c));

  structureIndexLayer.clearLayers();
  if (state.structuresReady) for (const s of structures.index) structureIndexLayer.addLayer(structureMarker(s));
}

// ---------------------------------------------------------------- tile layers

// Keeps a layer group filled with one dataset's records for the area in view.
//   inIndex(record)  true if the index layer already shows it
//   marker(record)   makes its marker
function tileDrawer(dataset, group, inIndex, marker) {
  const drawn = new Map(); // tile name -> its layer group

  const clear = () => {
    group.clearLayers();
    drawn.clear();
  };

  const tilesInView = () => {
    const bounds = map.getBounds(), deg = dataset.tileDeg, keys = new Set();
    for (let lat = Math.floor(bounds.getSouth() / deg) * deg; lat <= bounds.getNorth(); lat += deg)
      for (let lon = Math.floor(bounds.getWest() / deg) * deg; lon <= bounds.getEast(); lon += deg)
        keys.add(tileKey(lat, lon, deg));
    return keys;
  };

  const draw = async () => {
    if (!dataset.meta) return; // the data never loaded
    if (map.getZoom() < ALL_POINTS_ZOOM) return clear();

    const wanted = tilesInView();
    for (const [key, layer] of drawn) {
      if (wanted.has(key)) continue;
      group.removeLayer(layer);
      drawn.delete(key);
    }
    for (const key of wanted) {
      if (drawn.has(key) || !dataset.available.has(key)) continue;
      // Claim the tile before waiting for its download, so that another call
      // to draw() in the meantime doesn't add it twice.
      const layer = L.layerGroup();
      drawn.set(key, layer);
      const records = await dataset.tile(key);
      if (drawn.get(key) !== layer) continue; // the driver moved on while it loaded
      for (const r of records) if (!inIndex(r)) layer.addLayer(marker(r));
      group.addLayer(layer);
    }
  };

  // redraw() starts again, for when the truck changes and so do the colors.
  return { draw, redraw: () => { clear(); draw(); } };
}

const indexedStructures = new Set();
const crossingTiles = tileDrawer(
  crossings, crossingTileLayer, (c) => c.lv === "high" || c.lv === "medium", (c) => crossingMarker(c));
const structureTiles = tileDrawer(
  structures, structureTileLayer, (s) => indexedStructures.has(s.id), (s) => structureMarker(s));

function drawTiles() {
  crossingTiles.draw();
  if (state.structuresReady) structureTiles.draw();
}
map.on("moveend", drawTiles);

// Draw everything for the first time, once the data has loaded.
export function drawData() {
  for (const s of structures.index) indexedStructures.add(s.id);
  drawIndexes();
  drawTiles();
}

// Draw everything again after the truck changes.
export function redrawData() {
  drawIndexes();
  crossingTiles.redraw();
  if (state.structuresReady) structureTiles.redraw();
}

// ---------------------------------------------------------------- routes and pins

// Draw the routes, with the selected one on top. onSelect(i) is called when
// another route is clicked.
export function drawRoutes(routes, selected, onSelect) {
  routeLayer.clearLayers();
  routes.forEach((r, i) => {
    if (i === selected) return;
    L.polyline(r.coords, { color: OTHER_ROUTE_COLOR, weight: 5, opacity: 0.6 })
      .on("click", () => onSelect(i))
      .addTo(routeLayer);
  });
  if (routes[selected]) {
    L.polyline(routes[selected].coords, { color: ROUTE_COLOR, weight: 6, opacity: 0.85 }).addTo(routeLayer);
  }
}

// Draw the selected route's hazards. Returns a marker for every item, in the
// same order, so that clicking the list can open the matching one. That
// includes markers hidden by the filters, which are made but not drawn.
export function drawRouteHazards(items) {
  routeHazardLayer.clearLayers();
  const make = {
    crossing: (item) => crossingMarker(item.ref, item),
    structure: (item) => structureMarker(item.ref, item),
    turn: turnMarker,
  };
  return items.map((item) => {
    const marker = make[item.kind](item);
    if (item.level === "none" || state.show[item.kind]) routeHazardLayer.addLayer(marker);
    return marker;
  });
}

export function focusMarker(marker) {
  map.setView(marker.getLatLng(), Math.max(map.getZoom(), 16));
  marker.openPopup();
}

// Move the map to show all the points. pad widens the view by that fraction
// of its size, and any other options go to Leaflet's fitBounds().
export function fitTo(points, { pad = 0, ...options } = {}) {
  map.fitBounds(L.latLngBounds(points).pad(pad), options);
}

export function clearPins() {
  pinLayer.clearLayers();
}

// A start or end pin. We draw our own because Leaflet's image files go
// missing when Vite bundles the app.
export function addPin(point, letter, title) {
  const icon = L.divIcon({
    className: "", html: `<span class="pin"><b>${letter}</b></span>`, iconSize: [26, 26], iconAnchor: [13, 26],
  });
  L.marker([point.lat, point.lon], { title, icon }).addTo(pinLayer);
}
