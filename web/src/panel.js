// The side panel: messages, data status, route cards and the hazard list.
//
// render() rebuilds it all from `state` every time. That is simpler than
// updating individual parts, and quick enough for lists of this size. The old
// buttons are thrown away with the old HTML, so their click handlers have to
// be attached again each time.

import { duration, esc, levelBadge, placeOf, plural, routeLetter } from "./format.js";
import { METERS_PER_MILE } from "./geo.js";
import { KINDS, hazardOrder } from "./hazards.js";
import { drawRouteHazards, drawRoutes, focusMarker } from "./map.js";
import { $, state } from "./state.js";

const KIND_LABEL = { crossing: "Rail crossing", structure: "Low bridge", turn: "Tight turn" };
const KIND_SHAPE = { crossing: "circle", structure: "square", turn: "diamond" };

const miles = (meters) => (meters / METERS_PER_MILE).toFixed(1);

// Call fn(element) when any element matching the selector gets the event.
function onEach(selector, event, fn) {
  document.querySelectorAll(selector).forEach((el) => el.addEventListener(event, () => fn(el)));
}

// The line under the form. kind is "error" or empty.
export function setMessage(text, kind = "") {
  $("message").textContent = text;
  $("message").className = kind;
}

// ---------------------------------------------------------------- drawing the routes

// Show the current routes on both the map and the panel.
export function render() {
  const { routes, selected } = state;
  drawRoutes(routes, selected, select);
  renderRouteCards(routes, selected);
  renderHazards(routes[selected], selected);
}

function select(i) {
  state.selected = i;
  render();
}

function renderRouteCards(routes, selected) {
  // An imported route comes alone, with nothing to compare, so needs no card.
  const imported = routes.length === 1 && routes[0].duration == null;
  const best = [...routes].sort(hazardOrder)[0];
  $("routes").innerHTML = imported ? "" : routes.map((r, i) => {
    const { counts, byKind } = r.analysis;
    return `
      <button class="route-card ${i === selected ? "selected" : ""}" data-i="${i}">
        <div class="route-title">Route ${routeLetter(i)}
          ${r === best && routes.length > 1 ? '<span class="best">Fewest hazards</span>' : ""}</div>
        <div class="muted">${miles(r.distance)} mi${r.duration != null ? " · " + duration(r.duration) : ""}</div>
        <div class="counts">
          <span class="badge high">${counts.high} high</span>
          <span class="badge medium">${counts.medium} medium</span>
          <span class="badge low">${counts.low} low</span>
        </div>
        <div class="muted kinds">${kindSummary(byKind)}</div>
      </button>`;
  }).join("");
  onEach(".route-card", "click", (el) => select(+el.dataset.i));
}

// Such as "3 crossings · 1 stop past tracks · 2 tight turns".
function kindSummary(byKind) {
  return [
    byKind.crossing && plural(byKind.crossing, "crossing"),
    byKind.storage && `${byKind.storage} stop past tracks`,
    byKind.structure && plural(byKind.structure, "low structure"),
    byKind.turn && plural(byKind.turn, "tight turn"),
  ].filter(Boolean).join(" · ") || "No flagged hazards";
}

// ---------------------------------------------------------------- the hazard list

function renderHazards(route, selected) {
  if (!route) {
    drawRouteHazards([]);
    $("hazards").innerHTML = "";
    return;
  }
  const { items, crossingsOnRoute } = route.analysis;
  const markers = drawRouteHazards(items);

  const flagged = items.filter((item) => item.level !== "none");
  const countOf = (kind) => flagged.filter((item) => item.kind === kind).length;
  const isShown = (item) => item.level !== "none" && state.show[item.kind];
  const clean = crossingsOnRoute - countOf("crossing");

  const filters = KINDS.map((kind) => `
      <label><input type="checkbox" data-kind="${kind}" ${state.show[kind] ? "checked" : ""}/>
        <span class="sym ${KIND_SHAPE[kind]} none"></span>
        ${KIND_LABEL[kind]} (${countOf(kind)})</label>`).join("");
  // data-i is the position in the full list, which matches `markers`.
  const rows = items.map((item, i) => (isShown(item) ? hazardRow(item, i) : "")).join("");

  $("hazards").innerHTML = `
    <h2>Hazards on route ${routeLetter(selected)}</h2>
    <div class="filters">${filters}</div>
    ${rows ? "" : `<p class="ok">No flagged hazards ${flagged.length ? "of the kinds shown" : "on this route"}.</p>`}
    <ol class="xings">${rows}</ol>
    ${clean > 0 ? `<p class="muted">${plural(clean, "other rail crossing")} on this route ${clean === 1 ? "has" : "have"} no flags.</p>` : ""}`;

  onEach(".filters input", "change", (el) => {
    state.show[el.dataset.kind] = el.checked;
    render();
  });
  onEach(".xings li", "click", (el) => focusMarker(markers[+el.dataset.i]));
}

function hazardRow(item, i) {
  const tags = item.tags.map((t) => `<span>${esc(t)}</span>`).join("");
  return `<li data-i="${i}">
        <div class="mile">mi ${miles(item.along)}</div>
        <div>${levelBadge(item.level)}
          <span class="kind">${KIND_LABEL[item.kind]}</span> ${itemTitle(item)}
          ${tags && `<div class="tags">${tags}</div>`}
          <div class="reasons">${item.reasons.map(esc).join(" · ")}</div></div></li>`;
}

function itemTitle(item) {
  if (item.kind === "crossing") return placeOf(item.ref) || `Crossing ${esc(item.ref.id)}`;
  if (item.kind === "structure") return esc(item.title);
  return `${item.dir === "right" ? "Right" : "Left"} turn, about ${item.defl}°`;
}

// ---------------------------------------------------------------- the data status box

// Say what data is loaded. Each argument is a result from
// Promise.allSettled(): { status, value } on success, { status, reason } if not.
export function showDataStatus(crossingResult, structureResult) {
  const lines = [];
  const meta = crossingResult.value;
  if (meta) {
    const levels = meta.levels || {}, alerts = meta.alerts || {};
    const count = (n) => (n || 0).toLocaleString();
    lines.push(
      `${meta.sample ? '<b class="warn">SYNTHETIC SAMPLE DATA, not real crossings or bridges.</b> ' : ""}` +
      `${count(meta.crossings)} open at-grade crossings · ` +
      `<span class="badge high">${count(levels.high)} high</span> ` +
      `<span class="badge medium">${count(levels.medium)} medium</span>`);
    if (alerts.turn || alerts.storage) {
      lines.push(`${count(alerts.storage)} with a stop past the tracks · ` +
        `${count(alerts.turn)} with a turn at the crossing`);
    }
  } else {
    lines.push(`<b class="warn">No crossing data found.</b> Build it with the pipeline (see README). ` +
      `<span class="muted">${esc(crossingResult.reason.message)}</span>`);
  }

  const bridges = structureResult.value;
  lines.push(bridges
    ? `${bridges.structures.toLocaleString()} bridges and overpasses under ${bridges.max_ft} ft`
    : '<span class="muted">No bridge clearance data (run railxing.structures).</span>');
  if (meta) lines.push(`<span class="muted">Data built ${esc(meta.generated.slice(0, 10))}</span>`);
  $("data-status").innerHTML = lines.join("<br>");
}
