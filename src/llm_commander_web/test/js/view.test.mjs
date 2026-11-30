// Run with:  node --test src/llm_commander_web/test/js/
import assert from "node:assert/strict";
import { test } from "node:test";

import { fitMap, formatFeedback, formatResult, goToPlace, placeAt, worldToScreen } from "../../llm_commander_web/static/view.js";

// 100 x 50 cells of 0.1 m, origin at (-5, -2): the map covers x -5..5 and y -2..3.
const MAP = { width: 100, height: 50, resolution: 0.1, origin: [-5, -2], crop: [0, 0, 100, 50] };

test("fitMap fits the map inside the box, centred", () => {
  const fit = fitMap(MAP, 432, 232, 16); // 400 x 200 inside the padding
  assert.equal(fit.scale, 4);
  assert.equal(fit.offsetX, 16);
  assert.equal(fit.offsetY, 16);
});

test("fitMap zooms to the crop", () => {
  const fit = fitMap({ ...MAP, crop: [50, 0, 50, 50] }, 200, 200, 0);
  assert.equal(fit.scale, 4);
  // the crop's left edge (cell 50) lands on the left of the box
  assert.equal(fit.offsetX + 50 * fit.scale, 0);
});

test("fitMap never returns a zero or negative scale", () => {
  assert.ok(fitMap(MAP, 0, 0).scale > 0);
});

test("worldToScreen: origin is bottom-left, y grows upwards", () => {
  const fit = { scale: 2, offsetX: 10, offsetY: 20 };
  assert.deepEqual(worldToScreen(MAP, fit, -5, -2), [10, 20 + 50 * 2]); // bottom-left corner
  assert.deepEqual(worldToScreen(MAP, fit, 5, 3), [10 + 100 * 2, 20]);   // top-right corner
  const [, lower] = worldToScreen(MAP, fit, 0, 0);
  const [, higher] = worldToScreen(MAP, fit, 0, 1);
  assert.ok(higher < lower);
});

test("placeAt finds the nearest place within the radius", () => {
  const fit = { scale: 1, offsetX: 0, offsetY: 0 };
  const places = [{ name: "a", x: 0, y: 0 }, { name: "b", x: 1, y: 0 }];
  const [ax, ay] = worldToScreen(MAP, fit, 0, 0);
  assert.equal(placeAt(places, MAP, fit, ax + 2, ay)?.name, "a");
  const [bx, by] = worldToScreen(MAP, fit, 1, 0);
  assert.equal(placeAt(places, MAP, fit, bx - 1, by)?.name, "b");
  assert.equal(placeAt(places, MAP, fit, ax, ay + 100), null);
});

test("formatFeedback matches the ask tool", () => {
  assert.equal(formatFeedback({ index: 0, count: 0, step: "", status: "planning" }), "planning...");
  assert.equal(formatFeedback({ index: 1, count: 3, step: "go to kitchen", status: "running" }), "[1/3] go to kitchen");
  assert.equal(formatFeedback({ index: 2, count: 3, step: "wait 3 s", status: "failed" }), "[2/3] wait 3 s: FAILED");
  assert.equal(formatFeedback({ index: 1, count: 4, step: "go to office", status: "canceled" }), "[1/4] go to office: canceled");
  assert.equal(formatFeedback({ index: 1, count: 3, step: "go to kitchen", status: "done" }), null);
});

test("formatResult matches the ask tool and picks a tone", () => {
  assert.deepEqual(formatResult({ success: true, outcome: "done", message: "Done." }), { text: "ok: Done.", tone: "ok" });
  assert.deepEqual(formatResult({ success: false, outcome: "clarify", message: "Which room?" }),
    { text: "Question: Which room?", tone: "ask" });
  assert.equal(formatResult({ success: false, outcome: "refused", message: "No." }).tone, "warn");
  assert.equal(formatResult({ success: false, outcome: "busy", message: "Busy." }).tone, "warn");
  assert.equal(formatResult({ success: false, outcome: "canceled", message: "Stopped." }).text, "canceled: Stopped.");
  assert.equal(formatResult({ success: false, outcome: "failed", message: "Blocked." }).tone, "bad");
});

test("goToPlace builds the command for a clicked place", () => {
  assert.equal(goToPlace("living room"), "go to the living room");
});
