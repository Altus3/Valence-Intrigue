// External services: crossing and bridge data, geocoding, routing.
// Every URL can be overridden at build time with a VITE_* variable.

import { normalizeSteps } from "./turns.js";

const env = import.meta.env || {};
export const CONFIG = {
  dataUrl: env.VITE_DATA_URL || "data/",
  // The public OSRM demo routes for cars and has a strict usage policy. For
  // production, run OSRM/Valhalla/GraphHopper with a truck profile and point
  // this at it.
  osrmUrl: env.VITE_OSRM_URL || "https://router.project-osrm.org",
  geocoderUrl: env.VITE_GEOCODER_URL || "https://nominatim.openstreetmap.org",
  tileUrl: env.VITE_TILE_URL || "https://tile.openstreetmap.org/{z}/{x}/{y}.png",
  tileAttribution:
    env.VITE_TILE_ATTRIBUTION ||
    '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors',
};

async function getJSON(url) {
  const res = await fetch(url);
  if (!res.ok) throw new Error(`${res.status} ${res.statusText} for ${url}`);
  return res.json();
}

// A tiled point dataset: meta.json (with a tile list), an index of the
// worst points drawn at all zooms, and tiles/LAT_LON.json loaded on demand.
export class TiledData {
  constructor(base, indexFile) {
    this.base = base.endsWith("/") ? base : base + "/";
    this.indexFile = indexFile;
    this.tiles = new Map(); // key -> Promise<records>
    this.meta = null;
    this.index = [];
    this.available = new Set();
  }

  async init() {
    this.meta = await getJSON(this.base + "meta.json");
    this.available = new Set(this.meta.tiles);
    this.index = await getJSON(this.base + this.indexFile);
    return this.meta;
  }

  get tileDeg() {
    return this.meta?.tile_deg || 1;
  }

  tile(key) {
    if (!this.available.has(key)) return Promise.resolve([]);
    if (!this.tiles.has(key)) {
      const p = getJSON(`${this.base}tiles/${key}.json`).catch((e) => {
        this.tiles.delete(key);
        throw e;
      });
      this.tiles.set(key, p);
    }
    return this.tiles.get(key);
  }

  async loadTiles(keys) {
    const lists = await Promise.all(keys.map((k) => this.tile(k)));
    return lists.flat();
  }
}

const LATLON = /^\s*(-?\d+(?:\.\d+)?)\s*,\s*(-?\d+(?:\.\d+)?)\s*$/;

export async function geocode(query) {
  const m = LATLON.exec(query);
  if (m) return { lat: +m[1], lon: +m[2], label: query.trim() };
  const url =
    `${CONFIG.geocoderUrl}/search?format=json&limit=1&countrycodes=us,ca,mx&q=` +
    encodeURIComponent(query);
  const hits = await getJSON(url);
  if (!hits.length) throw new Error(`Could not find "${query}"`);
  return { lat: +hits[0].lat, lon: +hits[0].lon, label: hits[0].display_name };
}

export const crossingData = () => new TiledData(CONFIG.dataUrl, "hazards.json");
export const structureData = () =>
  new TiledData((CONFIG.dataUrl.endsWith("/") ? CONFIG.dataUrl : CONFIG.dataUrl + "/") + "structures/", "index.json");

// Returns up to 3 alternatives:
// [{ coords: [[lat,lon]...], distance, duration, steps, junctions }]
export async function route(from, to) {
  const url =
    `${CONFIG.osrmUrl}/route/v1/driving/${from.lon},${from.lat};${to.lon},${to.lat}` +
    `?overview=full&geometries=geojson&alternatives=3&steps=true`;
  const data = await getJSON(url);
  if (data.code !== "Ok" || !data.routes?.length) throw new Error(data.message || "No route found");
  return data.routes.map((r) => ({
    coords: r.geometry.coordinates.map(([lon, lat]) => [lat, lon]),
    distance: r.distance,
    duration: r.duration,
    ...normalizeSteps((r.legs || []).flatMap((leg) => leg.steps || [])),
  }));
}
