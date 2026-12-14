import assert from "node:assert/strict";
import { test } from "node:test";
import setup, { donePing } from "../pi/turn-finished-ping.ts";

test("Kitty owns focus detection and plays a named sound without using the terminal bell", () => {
  assert.ok(donePing.startsWith("\x1b]99;"));
  assert.ok(donePing.includes(":o=unfocused:"));
  assert.ok(donePing.includes(`s=${Buffer.from("message-new-instant").toString("base64")};`));
  assert.ok(donePing.endsWith("\x1b\\"));
});

test("one notification for a completed settled TUI turn, never for an abort or failure", () => {
  const events = {};
  let emitted = 0, enabled = true;
  setup({ on: (name, handler) => { events[name] = handler; } }, () => { emitted++; }, () => enabled);
  const finish = (outcome, { mode = "tui", aborted = false } = {}) => {
    events.agent_start({});
    events.agent_before_settle({ outcome });
    events.agent_settled({ aborted }, { mode });
  };
  finish("error");
  finish("completed", { aborted: true });
  finish("completed", { mode: "rpc" });
  assert.equal(emitted, 0);
  finish("completed");
  events.agent_settled({ aborted: false }, { mode: "tui" });
  enabled = false;
  finish("completed");
  assert.equal(emitted, 1);
});
