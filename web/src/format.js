// Small helpers that turn values into text and HTML.
//
// IMPORTANT: esc() must wrap every piece of outside text that goes into HTML.
// Street and railroad names come from data files we don't control. Without
// esc(), a name containing "<script>" would run as code in the driver's
// browser. Numbers we worked out ourselves are safe without it.

const HTML_CODES = { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" };
export const esc = (text) => String(text ?? "").replace(/[&<>"']/g, (c) => HTML_CODES[c]);

const LEVEL_LABEL = { high: "High", medium: "Medium", low: "Low", none: "No flags" };

export const levelBadge = (level) => `<span class="badge ${level}">${LEVEL_LABEL[level]}</span>`;

// plural(1, "crossing") -> "1 crossing", plural(3, "crossing") -> "3 crossings"
export const plural = (n, one, many = one + "s") => `${n} ${n === 1 ? one : many}`;

// 0 -> "A", 1 -> "B". Used to name the route choices.
export const routeLetter = (i) => String.fromCharCode(65 + i);

export function duration(seconds) {
  if (seconds == null) return "";
  const h = Math.floor(seconds / 3600);
  const m = Math.round((seconds % 3600) / 60);
  return h ? `${h} h ${m} min` : `${m} min`;
}

// Where a crossing is, such as "Main St, Wichita, KS". Already escaped.
export function placeOf(c) {
  return [c.st || c.hw, c.ci, c.s].filter(Boolean).map(esc).join(", ");
}
