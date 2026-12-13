import assert from "node:assert/strict";
import { closeSync, fstatSync, openSync, writeFileSync } from "node:fs";
import { chmod, mkdir, mkdtemp, readFile, rm, symlink, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { test } from "node:test";
import extension from "../pi/pi-workflow.ts";

const consult = "mcp__agy_partner__consult_agy";

function workflow({ supervised = false, annotations = { readOnlyHint: true, destructiveHint: false }, sendUserMessage = async () => {} } = {}) {
  const events = {};
  extension({
    on: (name, handle) => { events[name] = handle; },
    registerFlag: () => {},
    getFlag: () => supervised,
    getAllTools: () => [{ name: consult, annotations }],
    sendUserMessage,
  });
  return events;
}

const nextTick = () => new Promise((resolve) => setTimeout(resolve, 10));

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
  const saved = Object.fromEntries(["PI_CODING_AGENT_DIR", "PI_ALLOW_LOW_CODEX"].map((key) => [key, process.env[key]]));
  t.after(async () => {
    for (const [key, value] of Object.entries(saved)) {
      if (value === undefined) delete process.env[key];
      else process.env[key] = value;
    }
    await rm(dir, { recursive: true, force: true });
  });
  process.env.PI_CODING_AGENT_DIR = dir;
  delete process.env.PI_ALLOW_LOW_CODEX;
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
  await save(quota(24));
  assert.equal(await call(event, ctx), undefined);
  assert.equal(prompts, 0);
  assert.equal((await workflow({ supervised: true }).tool_call(event, ctx)).block, true);
  assert.equal((await call({ ...event, input: { cwd: join(cwd, "outside") } }, ctx)).block, true);
  assert.equal((await call({ ...event, toolName: "mcp__agy_partner__review_diff_with_agy" }, ctx)).block, true);
  assert.equal((await call(event, { ...ctx, model: { provider: "other" } })).block, true);
  for (const reading of [quota(25), quota(24, now - 16 * 60_000), quota(24, now, now - 1)]) {
    await save(reading);
    assert.equal((await call(event, ctx)).block, true);
  }
  await save(quota(24));
  process.env.PI_ALLOW_LOW_CODEX = "1";
  assert.equal((await call(event, ctx)).block, true);
  assert.equal(prompts, 8);
});

test("supervised mode and unverified annotations keep the approval gate", async () => {
  const event = { toolName: consult, input: { question: "What would you test?" } };
  assert.equal((await workflow({ supervised: true }).tool_call(event, { hasUI: false })).block, true);
  assert.equal((await workflow({ annotations: {} }).tool_call(event, { hasUI: false })).block, true);
});

test("Codex handoff submits once on fresh TUI startup via private FD and ignores reloads", async (t) => {
  const dir = await mkdtemp(join(tmpdir(), "pi-codex-handoff-"));
  const file = join(dir, "handoff.txt");
  const text = "I’m continuing an archived Codex session in Pi.\n\nEarlier goal:\n> Fix tests\n\nBriefly summarize where this work left off.";
  writeFileSync(file, text, { mode: 0o600 });
  const fd = openSync(file, "r");
  const previous = process.env.PSYNC_CODEX_HANDOFF_FD;
  t.after(async () => {
    try { closeSync(fd); } catch { /* Closed by extension. */ }
    if (previous === undefined) delete process.env.PSYNC_CODEX_HANDOFF_FD;
    else process.env.PSYNC_CODEX_HANDOFF_FD = previous;
    await rm(dir, { recursive: true, force: true });
  });

  process.env.PSYNC_CODEX_HANDOFF_FD = String(fd);
  const sent = [];
  const editor = [];
  const notices = [];
  const events = workflow({ sendUserMessage: async (content, opts) => { sent.push({ content, opts }); } });

  // Env var is cleared and FD is closed immediately during extension startup.
  assert.equal(process.env.PSYNC_CODEX_HANDOFF_FD, undefined);
  assert.throws(() => fstatSync(fd), { code: "EBADF" });

  // A brand-new session may already hold a session_info entry from session-summary.ts.
  const ctx = {
    mode: "tui",
    isIdle: () => true,
    sessionManager: { getEntries: () => [{ type: "session_info", name: "workspace" }] },
    ui: { setEditorText: (v) => editor.push(v), notify: (msg, level) => notices.push({ msg, level }) },
  };
  events.session_start({ type: "session_start", reason: "startup" }, ctx);
  events.session_start({ type: "session_start", reason: "startup" }, ctx);
  await nextTick();
  assert.deepEqual(sent, [{ content: text, opts: { expandPromptTemplates: false } }]);
  assert.deepEqual(editor, []);
  assert.deepEqual(notices, []);

  // Subsequent session_start events or /reload never re-submit.
  events.session_start({ type: "session_start", reason: "resume" }, ctx);
  const reloaded = workflow({ sendUserMessage: async (content, opts) => { sent.push({ content, opts }); } });
  reloaded.session_start?.({ type: "session_start", reason: "reload" }, ctx);
  await nextTick();
  assert.equal(sent.length, 1);
});

test("Codex handoff blocks non-startup, non-TUI, existing sessions, shutdown, and unsafe FDs", async (t) => {
  const dir = await mkdtemp(join(tmpdir(), "pi-codex-guards-"));
  const previous = process.env.PSYNC_CODEX_HANDOFF_FD;
  t.after(async () => {
    if (previous === undefined) delete process.env.PSYNC_CODEX_HANDOFF_FD;
    else process.env.PSYNC_CODEX_HANDOFF_FD = previous;
    await rm(dir, { recursive: true, force: true });
  });

  const makeFd = async (name, body, mode = 0o600) => {
    const path = join(dir, name);
    await writeFile(path, body, { mode });
    await chmod(path, mode);
    return openSync(path, "r");
  };

  // Native Pi startup (no env var) registers no session_start handoff handler and sends nothing.
  delete process.env.PSYNC_CODEX_HANDOFF_FD;
  const nativeSent = [];
  const nativeEvents = workflow({ sendUserMessage: async (c) => nativeSent.push(c) });
  assert.equal(nativeEvents.session_start, undefined);
  assert.deepEqual(nativeSent, []);

  // World-readable, empty, and NUL-containing FDs are rejected.
  for (const [name, body, mode] of [["public", "handoff", 0o644], ["empty", "", 0o600], ["nul", "hi\0there", 0o600]]) {
    const fd = await makeFd(name, body, mode);
    process.env.PSYNC_CODEX_HANDOFF_FD = String(fd);
    const events = workflow({ sendUserMessage: async (c) => nativeSent.push(c) });
    assert.equal(events.session_start, undefined);
    assert.throws(() => fstatSync(fd), { code: "EBADF" });
  }

  // Non-startup reason, non-TUI mode, existing conversation history, and immediate shutdown do not send.
  const cases = [
    { event: { reason: "resume" }, ctx: { mode: "tui", isIdle: () => true, sessionManager: { getEntries: () => [] } } },
    { event: { reason: "startup" }, ctx: { mode: "print", isIdle: () => true, sessionManager: { getEntries: () => [] } } },
    { event: { reason: "startup" }, ctx: { mode: "tui", isIdle: () => true, sessionManager: { getEntries: () => [{ type: "message" }] } } },
    { event: { reason: "startup" }, ctx: { mode: "tui", isIdle: () => true, sessionManager: { getEntries: () => [] } }, shutdown: true },
  ];
  for (const [index, spec] of cases.entries()) {
    const fd = await makeFd(`case-${index}`, "Valid handoff text");
    process.env.PSYNC_CODEX_HANDOFF_FD = String(fd);
    const sent = [];
    const editor = [];
    const events = workflow({ sendUserMessage: async (c) => sent.push(c) });
    const ctx = { ...spec.ctx, ui: { setEditorText: (v) => editor.push(v), notify: () => {} } };
    events.session_start(spec.event, ctx);
    if (spec.shutdown) events.session_shutdown({ reason: "quit" }, ctx);
    await nextTick();
    assert.deepEqual(sent, []);
    assert.deepEqual(editor, []);
  }
});

test("Codex handoff falls back to the editor with a warning if submission fails or agent is busy", async (t) => {
  const dir = await mkdtemp(join(tmpdir(), "pi-codex-fallback-"));
  const previous = process.env.PSYNC_CODEX_HANDOFF_FD;
  t.after(async () => {
    if (previous === undefined) delete process.env.PSYNC_CODEX_HANDOFF_FD;
    else process.env.PSYNC_CODEX_HANDOFF_FD = previous;
    await rm(dir, { recursive: true, force: true });
  });

  for (const [name, idle, sendUserMessage] of [
    ["reject", true, async () => { throw new Error("offline"); }],
    ["busy", false, async () => { assert.fail("should not submit while busy"); }],
  ]) {
    const path = join(dir, name);
    await writeFile(path, `Fallback ${name}`, { mode: 0o600 });
    process.env.PSYNC_CODEX_HANDOFF_FD = String(openSync(path, "r"));
    const editor = [];
    const notices = [];
    const events = workflow({ sendUserMessage });
    events.session_start({ reason: "startup" }, {
      mode: "tui",
      isIdle: () => idle,
      sessionManager: { getEntries: () => [] },
      ui: { setEditorText: (v) => editor.push(v), notify: (msg, level) => notices.push({ msg, level }) },
    });
    await nextTick();
    assert.deepEqual(editor, [`Fallback ${name}`]);
    assert.equal(notices.length, 1);
    assert.equal(notices[0].level, "warning");
  }
});
