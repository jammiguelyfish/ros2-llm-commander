// The panel: draws the map, robot, places and planned path, and sends commands to the robot.
import { fitMap, formatFeedback, formatResult, goToPlace, placeAt, worldToScreen } from "./view.js";

const TRAIL_LENGTH = 300;

const state = {
  map: null,       // metadata from the server
  mapLayer: null,  // the map image tinted with the theme's wall colour
  places: [],
  pose: null,
  path: [],
  trail: [],
};

const $ = (id) => document.getElementById(id);
const canvas = $("map");
const ctx = canvas.getContext("2d");
const log = $("log");
const input = $("command");

// ---- drawing --------------------------------------------------------------------------------

const css = (name) => getComputedStyle(document.documentElement).getPropertyValue(name).trim();
let drawQueued = false;

function requestDraw() {
  if (drawQueued) return;
  drawQueued = true;
  requestAnimationFrame(() => {
    drawQueued = false;
    draw();
  });
}

function currentFit() {
  const { width, height } = canvas.getBoundingClientRect();
  return { fit: fitMap(state.map, width, height), width, height };
}

function draw() {
  const ratio = window.devicePixelRatio || 1;
  const { width, height } = canvas.getBoundingClientRect();
  if (canvas.width !== Math.round(width * ratio) || canvas.height !== Math.round(height * ratio)) {
    canvas.width = Math.round(width * ratio);
    canvas.height = Math.round(height * ratio);
  }
  ctx.setTransform(ratio, 0, 0, ratio, 0, 0);
  ctx.clearRect(0, 0, width, height);
  if (!state.map || !state.mapLayer) return;

  const { fit } = currentFit();
  const map = state.map;
  const at = (x, y) => worldToScreen(map, fit, x, y);

  ctx.imageSmoothingEnabled = false;
  ctx.drawImage(state.mapLayer, fit.offsetX, fit.offsetY, map.width * fit.scale, map.height * fit.scale);

  // where the robot has been
  if (state.trail.length > 1) {
    ctx.beginPath();
    state.trail.forEach(([x, y], i) => (i ? ctx.lineTo(...at(x, y)) : ctx.moveTo(...at(x, y))));
    ctx.strokeStyle = css("--robot");
    ctx.globalAlpha = 0.25;
    ctx.lineWidth = 2;
    ctx.stroke();
    ctx.globalAlpha = 1;
  }

  // Nav2's planned path
  if (state.path.length > 1) {
    ctx.beginPath();
    state.path.forEach(([x, y], i) => (i ? ctx.lineTo(...at(x, y)) : ctx.moveTo(...at(x, y))));
    ctx.strokeStyle = css("--path");
    ctx.lineWidth = 2.5;
    ctx.setLineDash([7, 5]);
    ctx.stroke();
    ctx.setLineDash([]);
  }

  // named places
  ctx.font = "600 12.5px system-ui, sans-serif";
  ctx.textBaseline = "middle";
  for (const place of state.places) {
    const [px, py] = at(place.x, place.y);
    ctx.beginPath();
    ctx.arc(px, py, 6, 0, 2 * Math.PI);
    ctx.fillStyle = css("--place");
    ctx.fill();
    ctx.lineWidth = 2;
    ctx.strokeStyle = css("--card");
    ctx.stroke();
    const label = place.name;
    const tw = ctx.measureText(label).width;
    const lx = Math.min(Math.max(px + 10, 4), width - tw - 10);
    ctx.fillStyle = css("--card");
    ctx.globalAlpha = 0.85;
    ctx.fillRect(lx - 4, py - 10, tw + 8, 20);
    ctx.globalAlpha = 1;
    ctx.fillStyle = css("--ink");
    ctx.fillText(label, lx, py);
  }

  // the robot: a disc with a heading line (robot radius ~0.22 m, but at least 7 px)
  if (state.pose) {
    const [rx, ry] = at(state.pose.x, state.pose.y);
    const r = Math.max(7, (0.22 / map.resolution) * fit.scale);
    ctx.beginPath();
    ctx.arc(rx, ry, r, 0, 2 * Math.PI);
    ctx.fillStyle = css("--robot");
    ctx.fill();
    ctx.beginPath();
    ctx.moveTo(rx, ry);
    ctx.lineTo(rx + Math.cos(state.pose.yaw) * r * 1.6, ry - Math.sin(state.pose.yaw) * r * 1.6);
    ctx.strokeStyle = css("--card");
    ctx.lineWidth = 2.5;
    ctx.lineCap = "round";
    ctx.stroke();
  }
}

/** Load the map image and paint its opaque parts with the theme's wall colour. */
async function loadMap(map) {
  state.map = map;
  const image = new Image();
  image.src = `/api/map.png?v=${map.version}`;
  try {
    await image.decode();
  } catch {
    return; // the next map event or reconnect tries again
  }
  if (state.map !== map) return; // a newer map arrived meanwhile
  const layer = document.createElement("canvas");
  layer.width = map.width;
  layer.height = map.height;
  const lctx = layer.getContext("2d");
  lctx.drawImage(image, 0, 0);
  lctx.globalCompositeOperation = "source-in";
  lctx.fillStyle = css("--wall");
  lctx.fillRect(0, 0, map.width, map.height);
  state.mapLayer = layer;
  $("map-hint").hidden = true;
  requestDraw();
}

// ---- the log --------------------------------------------------------------------------------

function addLine(text, tone) {
  log.querySelector(".empty")?.remove();
  const li = document.createElement("li");
  li.textContent = text;
  li.className = tone;
  const atBottom = log.scrollHeight - log.scrollTop - log.clientHeight < 40;
  log.append(li);
  while (log.children.length > 400) log.firstElementChild.remove();
  if (atBottom) log.scrollTop = log.scrollHeight;
}

function logEvent(kind, data) {
  if (kind === "command") addLine(`> ${data.text}`, "command");
  else if (kind === "feedback") {
    const line = formatFeedback(data);
    if (line) addLine(line, data.status === "failed" ? "bad" : "step");
  } else if (kind === "result") {
    const { text, tone } = formatResult(data);
    addLine(text, tone);
  } else if (kind === "say") addLine(`robot says: "${data.text}"`, "say");
}

function showEmptyLog() {
  log.replaceChildren();
  const li = document.createElement("li");
  li.className = "empty";
  li.textContent = "Nothing yet. Type a command, pick an example, or click a place on the map.";
  log.append(li);
}

// ---- live updates ---------------------------------------------------------------------------

function setPill(id, on, textOn, textOff) {
  const pill = $(id);
  pill.dataset.state = on === null ? "connecting" : on ? "on" : "off";
  pill.textContent = on === null ? "reconnecting" : on ? textOn : textOff;
}

function setPose(pose) {
  state.pose = pose;
  const last = state.trail.at(-1);
  if (!last || Math.hypot(last[0] - pose.x, last[1] - pose.y) > 0.03) {
    state.trail.push([pose.x, pose.y]);
    if (state.trail.length > TRAIL_LENGTH) state.trail.shift();
  }
}

function connect() {
  const events = new EventSource("/api/events");
  events.onopen = () => setPill("link", true, "connected", "");
  events.onerror = () => setPill("link", null);  // EventSource retries by itself

  const on = (kind, handler) => events.addEventListener(kind, (e) => handler(JSON.parse(e.data)));
  on("snapshot", (s) => {
    state.places = s.places;
    state.path = s.path;
    state.trail = [];
    if (s.pose) setPose(s.pose);
    setPill("ready", s.ready, "commander ready", "commander not running");
    showEmptyLog();
    s.log.forEach(({ kind, ...data }) => logEvent(kind, data));
    if (s.map && (s.map.version !== state.map?.version || !state.mapLayer)) loadMap(s.map);
    requestDraw();
  });
  on("map", loadMap);
  on("pose", (p) => { setPose(p); requestDraw(); });
  on("path", (p) => { state.path = p.points; requestDraw(); });
  on("ready", (r) => setPill("ready", r.ready, "commander ready", "commander not running"));
  for (const kind of ["command", "feedback", "result", "say"]) on(kind, (d) => logEvent(kind, d));
}

// ---- sending commands -----------------------------------------------------------------------

async function send(command) {
  const text = command.trim();
  if (!text) return;
  try {
    const response = await fetch("/api/command", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ command: text }),
    });
    if (!response.ok) {
      const { error } = await response.json().catch(() => ({ error: response.statusText }));
      addLine(`couldn't send "${text}": ${error}`, "bad");
    }
  } catch {
    addLine(`couldn't send "${text}": the panel's server is not reachable`, "bad");
  }
}

$("command-form").addEventListener("submit", (e) => {
  e.preventDefault();
  send(input.value);
  input.value = "";
});
$("stop").addEventListener("click", () => send("stop"));
for (const chip of document.querySelectorAll(".chip")) {
  chip.addEventListener("click", () => {
    input.value = chip.textContent;
    input.focus();
  });
}

function placeUnder(event) {
  if (!state.map) return null;
  const rect = canvas.getBoundingClientRect();
  const { fit } = currentFit();
  return placeAt(state.places, state.map, fit, event.clientX - rect.left, event.clientY - rect.top);
}
canvas.addEventListener("click", (e) => {
  const place = placeUnder(e);
  if (place) {
    input.value = goToPlace(place.name);
    input.focus();
  }
});
canvas.addEventListener("mousemove", (e) => canvas.classList.toggle("over-place", Boolean(placeUnder(e))));

new ResizeObserver(requestDraw).observe(canvas);
matchMedia("(prefers-color-scheme: dark)").addEventListener("change", () => state.map && loadMap(state.map));

showEmptyLog();
connect();
