import assert from "node:assert/strict";
import { test } from "node:test";
import { renderPlan } from "../pi/work-plan.ts";

const theme = { fg: (_token, text) => text, bold: (text) => text };
const clip = (text, width) => text.slice(0, width);
const plan = [
  { step: "Inspect the current flow", status: "completed" },
  { step: "Update the implementation", status: "in_progress" },
  { step: "Run the tests", status: "pending" },
];

test("plan presents an ordered checklist or a single-line progress row", () => {
  assert.deepEqual(renderPlan(plan, 80, false, false, theme, clip), [
    " Plan 1/3", " ✓ Inspect the current flow", " › Update the implementation", " ○ Run the tests",
  ]);
  assert.deepEqual(renderPlan(plan, 80, true, false, theme, clip), [" Plan 1/3 · › Update the implementation"]);
  assert.equal(renderPlan(plan, 16, true, false, theme, clip)[0].length, 16);
});

test("reviewing a steer labels the existing checklist without promoting or losing steps", () => {
  assert.deepEqual(renderPlan(plan, 80, true, false, theme, clip, true), [" Plan 1/3 · Reviewing scope"]);
  assert.match(renderPlan(plan, 80, false, false, theme, clip, true)[1], /✓ Inspect the current flow/);
});

test("settling a turn does not mark unfinished work complete", () => {
  assert.match(renderPlan(plan, 80, true, true, theme, clip)[0], /1\/3 · Paused/);
  const done = plan.map((s) => ({ ...s, status: "completed" }));
  assert.deepEqual(renderPlan(done, 80, true, true, theme, clip), [" Plan 3/3 · Complete"]);
  assert.deepEqual(renderPlan([], 80, true, false, theme, clip), []);
});
