// Read a route exported from a truck navigation or planning tool.
// Supports GPX (tracks, routes) and GeoJSON (LineString / MultiLineString).
// Returns [[lat, lon], ...].

export function parseRouteFile(text, name = "") {
  const trimmed = text.trim();
  if (/\.(geo)?json$/i.test(name) || trimmed.startsWith("{")) return parseGeoJSON(JSON.parse(trimmed));
  return parseGPX(trimmed);
}

function parseGPX(text) {
  const pts = [];
  // trkpt (tracks) first; fall back to rtept (routes)
  for (const tag of ["trkpt", "rtept"]) {
    const re = new RegExp(`<${tag}\\b([^>]*)>`, "g");
    let m;
    while ((m = re.exec(text))) {
      const lat = /lat\s*=\s*["']([-\d.eE+]+)["']/.exec(m[1]);
      const lon = /lon\s*=\s*["']([-\d.eE+]+)["']/.exec(m[1]);
      if (lat && lon) pts.push([parseFloat(lat[1]), parseFloat(lon[1])]);
    }
    if (pts.length) break;
  }
  if (pts.length < 2) throw new Error("No track or route points found in GPX file");
  return pts;
}

function parseGeoJSON(gj) {
  const lines = [];
  const visit = (g) => {
    if (!g) return;
    if (g.type === "FeatureCollection") g.features.forEach((f) => visit(f.geometry));
    else if (g.type === "Feature") visit(g.geometry);
    else if (g.type === "GeometryCollection") g.geometries.forEach(visit);
    else if (g.type === "LineString") lines.push(g.coordinates);
    else if (g.type === "MultiLineString") lines.push(...g.coordinates);
  };
  visit(gj);
  const pts = lines.flat().map(([lon, lat]) => [lat, lon]);
  if (pts.length < 2) throw new Error("No LineString found in GeoJSON file");
  return pts;
}
