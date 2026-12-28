// Reads a route saved from a truck navigation or planning tool.
//
// Two common formats are supported, and both give an array of [lat, lon]:
//   GPX      XML, used by most GPS devices
//   GeoJSON  JSON, used by most mapping software

export function parseRouteFile(text, name = "") {
  const trimmed = text.trim();
  const isJson = /\.(geo)?json$/i.test(name) || trimmed.startsWith("{");
  return isJson ? parseGeoJSON(JSON.parse(trimmed)) : parseGPX(trimmed);
}

// We need only the lat and lon of each point, so two small patterns do the
// job. Unlike the browser's XML parser, they also work in the Node tests.
function parseGPX(text) {
  // A GPX file may hold a track (trkpt, the detailed line) and a route
  // (rtept, just the main waypoints). Use the track if there is one.
  for (const tag of ["trkpt", "rtept"]) {
    const points = [];
    for (const [, attributes] of text.matchAll(new RegExp(`<${tag}\\b([^>]*)>`, "g"))) {
      const lat = /lat\s*=\s*["']([-\d.eE+]+)["']/.exec(attributes);
      const lon = /lon\s*=\s*["']([-\d.eE+]+)["']/.exec(attributes);
      if (lat && lon) points.push([parseFloat(lat[1]), parseFloat(lon[1])]);
    }
    if (points.length >= 2) return points;
    if (points.length) break;
  }
  throw new Error("No track or route points found in GPX file");
}

function parseGeoJSON(geojson) {
  const points = findLines(geojson).flat().map(([lon, lat]) => [lat, lon]);
  if (points.length < 2) throw new Error("No LineString found in GeoJSON file");
  return points;
}

// GeoJSON can nest: a collection holds features, and each feature holds a
// geometry. This calls itself on each layer until it reaches the lines.
function findLines(node) {
  switch (node?.type) {
    case "FeatureCollection": return node.features.flatMap((f) => findLines(f.geometry));
    case "Feature": return findLines(node.geometry);
    case "GeometryCollection": return node.geometries.flatMap(findLines);
    case "LineString": return [node.coordinates];
    case "MultiLineString": return node.coordinates;
    default: return []; // points, polygons and anything else aren't routes
  }
}
