import assert from "node:assert/strict";
import { mkdir, mkdtemp, readFile, rm, symlink, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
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

test("the presume handoff follows the active workspace through reloads and switches", async (t) => {
  const dir = await mkdtemp(join(tmpdir(), "pi-cwd-test-"));
  const path = join(dir, "cwd");
  t.after(() => rm(dir, { recursive: true, force: true }));
  const previous = process.env.PSYNC_PRESUME_CWD_FILE;
  t.after(() => {
    if (previous !== undefined) process.env.PSYNC_PRESUME_CWD_FILE = previous;
    delete globalThis[Symbol.for("local-tooling.presume-cwd-file")];
  });
  process.env.PSYNC_PRESUME_CWD_FILE = path;
  const first = workflow();
  assert.equal(process.env.PSYNC_PRESUME_CWD_FILE, undefined);
  first.session_shutdown({ reason: "resume" }, { mode: "tui", cwd: "/original workspace" });
  await assert.rejects(readFile(path), { code: "ENOENT" });
  const reloaded = workflow();
  reloaded.session_shutdown({ reason: "quit" }, { mode: "tui", cwd: "/final workspace" });
  assert.equal(await readFile(path, "utf8"), "/final workspace\0");
});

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

test("without qualifying quota, only the read-only consultation skips AGY approval", async () => {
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

test("fresh low quota auto-approves only delegation in the active workspace", async (t) => {
  const dir = await mkdtemp(join(tmpdir(), "pi-agy-approval-"));
  const saved = Object.fromEntries(["PI_CODING_AGENT_DIR", "PI_ALLOW_LOW_CODEX", "PI_AUTO_AGY_DELEGATE"].map((key) => [key, process.env[key]]));
  t.after(async () => {
    for (const [key, value] of Object.entries(saved)) {
      if (value === undefined) delete process.env[key];
      else process.env[key] = value;
    }
    await rm(dir, { recursive: true, force: true });
  });
  process.env.PI_CODING_AGENT_DIR = dir;
  delete process.env.PI_ALLOW_LOW_CODEX;
  delete process.env.PI_AUTO_AGY_DELEGATE;
  const cwd = join(dir, "workspace");
  await mkdir(cwd);
  await symlink(dir, join(cwd, "outside"));
  const now = Date.now();
  const quota = (remaining, observedAt = now, resetAt = now + 3_600_000) => ({ remaining, observedAt, resetAt });
  const save = async (wk) => writeFile(join(dir, "quota-chatgpt.json"), JSON.stringify({ wk }));
  const { tool_call: call } = workflow();
  let prompts = 0;
  const ctx = { mode: "tui", cwd, hasUI: true, model: { provider: "openai-codex" },
    ui: { confirm: async () => { prompts++; return false; } } };
  const event = { toolName: "mcp__agy_partner__delegate_to_agy", input: { cwd } };
  await save(quota(50));
  assert.equal((await call(event, ctx)).block, true);
  process.env.PI_AUTO_AGY_DELEGATE = "1";
  assert.equal(await call(event, ctx), undefined);
  assert.equal(prompts, 1);
  assert.equal((await workflow({ supervised: true }).tool_call(event, ctx)).block, true);
  assert.equal((await call({ ...event, input: { cwd: join(cwd, "outside") } }, ctx)).block, true);
  assert.equal((await call({ ...event, toolName: "mcp__agy_partner__review_diff_with_agy" }, ctx)).block, true);
  assert.equal((await call(event, { ...ctx, model: { provider: "other" } })).block, true);
  for (const reading of [quota(50.1), quota(45, now - 16 * 60_000), quota(45, now, now - 1)]) {
    await save(reading);
    assert.equal((await call(event, ctx)).block, true);
  }
  await save(quota(50));
  process.env.PI_ALLOW_LOW_CODEX = "1";
  assert.equal((await call(event, ctx)).block, true);
  assert.equal(prompts, 9);
});

test("supervised mode and unverified annotations keep the approval gate", async () => {
  const event = { toolName: consult, input: { question: "What would you test?" } };
  assert.equal((await workflow({ supervised: true }).tool_call(event, { hasUI: false })).block, true);
  assert.equal((await workflow({ annotations: {} }).tool_call(event, { hasUI: false })).block, true);
});
