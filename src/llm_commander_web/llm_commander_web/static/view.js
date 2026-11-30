// Pure helpers for the panel: no DOM, so they run under `node --test` too.

/** Scale and offset that fit the known part of the map into a width x height box. */
export function fitMap(map, width, height, padding = 16) {
  const [cx, cy, cw, ch] = map.crop ?? [0, 0, map.width, map.height];
  const scale = Math.max(0.01, Math.min((width - 2 * padding) / cw, (height - 2 * padding) / ch));
  return {
    scale, // screen pixels per map cell
    offsetX: (width - cw * scale) / 2 - cx * scale,
    offsetY: (height - ch * scale) / 2 - cy * scale,
  };
}

/** Map coordinates (metres) to screen pixels. Image row 0 is the top; map y grows upwards. */
export function worldToScreen(map, fit, x, y) {
  const col = (x - map.origin[0]) / map.resolution;
  const row = map.height - (y - map.origin[1]) / map.resolution;
  return [fit.offsetX + col * fit.scale, fit.offsetY + row * fit.scale];
}

/** The place drawn closest to a screen point, if it is within `radius` pixels. */
export function placeAt(places, map, fit, sx, sy, radius = 18) {
  let best = null;
  let bestDistance = radius;
  for (const place of places) {
    const [px, py] = worldToScreen(map, fit, place.x, place.y);
    const distance = Math.hypot(px - sx, py - sy);
    if (distance <= bestDistance) {
      best = place;
      bestDistance = distance;
    }
  }
  return best;
}

/** One log line for a feedback event, like the `ask` tool prints, or null for ones it skips. */
export function formatFeedback({ index, count, step, status }) {
  if (index === 0) return "planning...";
  if (status === "running") return `[${index}/${count}] ${step}`;
  if (status === "failed") return `[${index}/${count}] ${step}: FAILED`;
  if (status === "canceled") return `[${index}/${count}] ${step}: canceled`;
  return null;
}

/** The final line for a result event, and how to colour it. */
export function formatResult({ success, outcome, message }) {
  if (outcome === "clarify") return { text: `Question: ${message}`, tone: "ask" };
  if (success) return { text: `ok: ${message}`, tone: "ok" };
  const tone = outcome === "refused" || outcome === "busy" || outcome === "canceled" ? "warn" : "bad";
  return { text: `${outcome}: ${message}`, tone };
}

/** The suggestion put in the command box when a place is clicked. */
export function goToPlace(name) {
  return `go to the ${name}`;
}
