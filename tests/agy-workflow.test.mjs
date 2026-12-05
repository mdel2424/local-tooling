import assert from "node:assert/strict";
import { test } from "node:test";
import extension from "../pi/pi-workflow.ts";

const consult = "mcp__agy_partner__consult_agy";

function workflow({ supervised = false, annotations = { readOnlyHint: true, destructiveHint: false } } = {}) {
  const events = {};
  extension({
    on: (name, handle) => { events[name] = handle; },
    registerFlag: () => {},
    getFlag: () => supervised,
    getAllTools: () => [{ name: consult, annotations }],
  });
  return events;
}

test("Pi is told to consult AGY selectively by default", () => {
  const { before_agent_start } = workflow();
  const event = { systemPromptOptions: { promptGuidelines: ["Existing instruction"] } };
  before_agent_start(event);
  before_agent_start(event);
  const rules = event.systemPromptOptions.promptGuidelines;
  assert.equal(rules.length, 2);
  assert.match(rules[1], /consult_agy by default/);
  assert.match(rules[1], /collaborate.*challenge/);
  assert.match(rules[1], /Skip routine tasks/);
});

test("only the read-only consultation skips the AGY approval prompt", async () => {
  const { tool_call } = workflow();
  let confirmations = 0;
  const ctx = { hasUI: true, ui: { confirm: async () => { confirmations++; return false; } } };
  assert.equal(await tool_call({ toolName: consult, input: { question: "What assumption is missing?" } }, ctx), undefined);
  assert.equal(confirmations, 0);
  for (const name of ["ask_agy", "critique_with_agy", "review_diff_with_agy", "delegate_to_agy"]) {
    const outcome = await tool_call({ toolName: `mcp__agy_partner__${name}`, input: {} }, ctx);
    assert.equal(outcome.block, true);
  }
  assert.equal(confirmations, 4);
});

test("supervised mode and unverified annotations keep the approval gate", async () => {
  const event = { toolName: consult, input: { question: "What would you test?" } };
  assert.equal((await workflow({ supervised: true }).tool_call(event, { hasUI: false })).block, true);
  assert.equal((await workflow({ annotations: {} }).tool_call(event, { hasUI: false })).block, true);
});
