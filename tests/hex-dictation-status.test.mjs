import assert from "node:assert/strict";
import { test } from "node:test";
import extension, { placeBadgeOnLeft } from "../pi/hex-dictation-status.ts";

const tick = () => new Promise((resolve) => setImmediate(resolve));
const result = (state, recording = null) => ({ code: 0, stdout: JSON.stringify({ capture: { state, recording } }) });

function setup(exec, mode = "tui") {
  const events = {};
  const statuses = [];
  const context = { mode, ui: {
    theme: { fg: (_color, value) => value },
    getEditorComponent: () => () => {},
    setEditorComponent: () => assert.fail("must not replace another extension's editor"),
    setStatus: (key, value) => {
      assert.equal(key, "hex-dictation");
      statuses.push(value);
    },
  } };
  extension({ exec, on: (event, callback) => { events[event] = callback; } });
  return { statuses, start: () => events.session_start({}, context), stop: () => events.session_shutdown() };
}

test("puts the badge near the left edge or just after the working indicator without changing width", () => {
  const label = "● Recording";
  const color = (text) => `\x1b[90m${text}\x1b[39m`;
  const strip = (text) => text.replace(/\x1b\[[\d;]*m/g, "");
  const place = (border) => placeBadgeOnLeft(border, () => `\x1b[31m${label}\x1b[39m`, (text) => strip(text).length, color);

  const idle = place(color("─".repeat(50)));
  assert.match(strip(idle), /^── ● Recording ─/u);
  assert.equal(strip(idle).length, 50);

  const working = color("── ") + "⠹ Working " + color("─".repeat(30));
  const active = strip(place(working));
  assert.match(active, /^── ⠹ Working ── ● Recording ─/u);
  assert.equal(active.length, strip(working).length);

  const scroll = color("── ⠹ ─── ↑ 3 more " + "─".repeat(21));
  assert.equal(place(scroll), scroll);
  const narrow = color("─".repeat(12));
  assert.equal(place(narrow), narrow);
});

test("fits a responsive meter before the scroll indicator without disturbing it or the spinner", () => {
  const color = (text) => text;
  const badge = (width) => width < 3 ? "●" : "● " + "▃".repeat(Math.min(width - 2, 24));
  for (const run of [6, 22, 50]) {
    const prefix = "── ⠹ Working ";
    const suffix = " ↑ 3 more ───────────────────";
    const border = prefix + "─".repeat(run) + suffix;
    const result = placeBadgeOnLeft(border, badge, (text) => text.length, color);
    assert.equal(result.length, border.length);
    assert.ok(result.startsWith(prefix + "── ●"));
    assert.ok(result.endsWith(suffix));
    assert.equal(result.includes("● ▃"), run >= 8);
  }
});

test("the compact meter has exactly one space on either side", () => {
  const border = "─".repeat(100);
  const meter = "● ▃▅▂·";
  const result = placeBadgeOnLeft(border, () => meter, (text) => text.length, (text) => text);
  assert.equal(result, `── ${meter} ` + "─".repeat(100 - meter.length - 4));
});

test("renders Hex recording and transcription once, and clears when status is unavailable", async (t) => {
  t.mock.timers.enable({ apis: ["setTimeout"] });
  const responses = [result("idle"), result("recording", "service"), result("recording", "dictation"),
    result("recording", "dictation"), result("transcribing"), { code: 0, stdout: "not JSON" }, result("idle")];
  const { statuses, start, stop } = setup(async (command, args, options) => {
    assert.equal(command, "hex");
    assert.deepEqual(args, ["status", "--json"]);
    assert.ok(options.timeout > 0 && options.maxBuffer > 0 && !options.signal.aborted);
    return responses.shift();
  });
  t.after(stop);
  start();
  await tick();
  for (const delay of [500, 500, 200, 200, 200]) {
    t.mock.timers.tick(delay);
    await tick();
  }
  assert.deepEqual(statuses, ["● Recording", "Transcribing…", undefined]);
  assert.equal(responses.length, 1);
  t.mock.timers.tick(4_000);
  await tick();
  assert.equal(responses.length, 0);
  assert.deepEqual(statuses, ["● Recording", "Transcribing…", undefined]);
});

test("shutdown aborts the one in-flight poll and ignores a late result", async (t) => {
  t.mock.timers.enable({ apis: ["setTimeout"] });
  let signal;
  let complete;
  let calls = 0;
  const { statuses, start, stop } = setup((_command, _args, options) => {
    signal = options.signal;
    calls++;
    return new Promise((resolve) => { complete = resolve; });
  });
  start();
  t.mock.timers.tick(10_000);
  assert.equal(calls, 1);
  stop();
  assert.equal(signal.aborted, true);
  complete(result("recording", "dictation"));
  await tick();
  t.mock.timers.tick(10_000);
  assert.equal(calls, 1);
  assert.deepEqual(statuses, []);
});

test("non-interactive Pi does not query Hex", () => {
  let polled = false;
  const { start, stop } = setup(() => { polled = true; }, "rpc");
  start();
  stop();
  assert.equal(polled, false);
});
