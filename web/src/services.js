// Everything the app fetches over the network: our own data files, address
// lookup, and routing.
//
// The addresses can be changed without touching the code, by setting a
// VITE_* environment variable when building. For example:
//
//   VITE_OSRM_URL=https://my-router.example npm run build

import { normalizeSteps } from "./turns.js";

const env = import.meta.env || {}; // Vite fills this in; it is missing under Node

export const CONFIG = {
  dataUrl: withSlash(env.VITE_DATA_URL || "data/"),
  // The public OSRM demo plans routes for CARS and has a strict usage policy.
  // It doesn't know about truck restrictions. For real use, run your own
  // router with a truck profile (OSRM, Valhalla or GraphHopper).
  osrmUrl: env.VITE_OSRM_URL || "https://router.project-osrm.org",
  geocoderUrl: env.VITE_GEOCODER_URL || "https://nominatim.openstreetmap.org",
  tileUrl: env.VITE_TILE_URL || "https://tile.openstreetmap.org/{z}/{x}/{y}.png",
  tileAttribution:
    env.VITE_TILE_ATTRIBUTION ||
    '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors',
};

function withSlash(url) {
  return url.endsWith("/") ? url : url + "/";
}

async function getJSON(url) {
  const res = await fetch(url);
  // fetch() doesn't treat "404 not found" as an error, so check for it.
  if (!res.ok) throw new Error(`${res.status} ${res.statusText} for ${url}`);
  return res.json();
}

// ---------------------------------------------------------------- our own data

// One dataset written by the pipeline: either crossings or structures.
//
//   meta.json           counts, and which tiles exist
//   an index file       the worst records nationwide, loaded at the start
//   tiles/LAT_LON.json  every record in a 1-degree square, loaded when needed
export class TiledData {
  constructor(base, indexFile) {
    this.base = withSlash(base);
    this.indexFile = indexFile;
    this.meta = null;
    this.index = [];
    this.available = new Set(); // names of the tiles that exist
    this.tiles = new Map();     // tile name -> a promise for its records
  }

  // Load meta.json and the index. Call this once, before anything else.
  async init() {
    this.meta = await getJSON(this.base + "meta.json");
    this.available = new Set(this.meta.tiles);
    this.index = await getJSON(this.base + this.indexFile);
    return this.meta;
  }

  get tileDeg() {
    return this.meta?.tile_deg || 1;
  }

  // The records in one tile. We remember the promise rather than the result,
  // so two requests for a tile made at the same time share one download. A
  // failed download is forgotten so that it can be tried again.
  tile(key) {
    if (!this.available.has(key)) return Promise.resolve([]);
    if (!this.tiles.has(key)) {
      const download = getJSON(`${this.base}tiles/${key}.json`).catch((e) => {
        this.tiles.delete(key);
        throw e;
      });
      this.tiles.set(key, download);
    }
    return this.tiles.get(key);
  }

  // The records of several tiles in one list.
  async loadTiles(keys) {
    const lists = await Promise.all(keys.map((k) => this.tile(k)));
    return lists.flat();
  }
}

export const crossingData = () => new TiledData(CONFIG.dataUrl, "hazards.json");
export const structureData = () => new TiledData(CONFIG.dataUrl + "structures/", "index.json");

// ---------------------------------------------------------------- address lookup

const LATLON = /^\s*(-?\d+(?:\.\d+)?)\s*,\s*(-?\d+(?:\.\d+)?)\s*$/;

// Turn what the driver typed into { lat, lon, label }. This is "geocoding".
// Coordinates such as "37.69, -97.33" are used as they are.
export async function geocode(query) {
  const m = LATLON.exec(query);
  if (m) return { lat: +m[1], lon: +m[2], label: query.trim() };
  const hits = await getJSON(
    `${CONFIG.geocoderUrl}/search?format=json&limit=1&countrycodes=us,ca,mx&q=${encodeURIComponent(query)}`,
  );
  if (!hits.length) throw new Error(`Could not find "${query}"`);
  return { lat: +hits[0].lat, lon: +hits[0].lon, label: hits[0].display_name };
}

// ---------------------------------------------------------------- routing

// Ask the router for up to three ways of getting there:
// [{ coords, distance (m), duration (s), steps, junctions }]
export async function route(from, to) {
  const data = await getJSON(
    // OSRM wants lon,lat. steps=true asks for the directions turns.js needs.
    `${CONFIG.osrmUrl}/route/v1/driving/${from.lon},${from.lat};${to.lon},${to.lat}` +
    `?overview=full&geometries=geojson&alternatives=3&steps=true`,
  );
  if (data.code !== "Ok" || !data.routes?.length) throw new Error(data.message || "No route found");
  return data.routes.map((r) => ({
    coords: r.geometry.coordinates.map(([lon, lat]) => [lat, lon]),
    distance: r.distance,
    duration: r.duration,
    ...normalizeSteps((r.legs || []).flatMap((leg) => leg.steps || [])),
  }));
}
