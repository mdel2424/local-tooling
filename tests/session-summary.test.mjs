import assert from "node:assert/strict";
import { test } from "node:test";
import extension from "../pi/session-summary.ts";

function fixture({ name, cleared = false, persistent = true } = {}) {
  const handlers = {};
  const calls = [];
  const usages = [];
  const entries = cleared ? [{ type: "session_info" }] : [];
  const response = Promise.withResolvers();
  let leaf = "reply";
  const context = {
    mode: "tui",
    cwd: "/elsewhere",
    isIdle: () => true,
    model: { provider: "fixture", id: "mock" },
    modelRegistry: { streamSimple(model, input, options) {
      calls.push({ model, input, options });
      return { result: () => response.promise };
    } },
    sessionManager: {
      getSessionFile: () => persistent ? "/project/session.jsonl" : undefined,
      getHeader: () => ({ cwd: "/work/local-tooling" }),
      getEntries: () => entries,
      getBranch: () => entries,
      getLeafId: () => leaf,
      buildSessionProjection: () => ({ entries: [
        { sourceEntry: { id: "ask" }, messages: [{ role: "user", content: [
          { type: "text", text: "Consolidate Pi session tooling. Retain both repository histories." },
          { type: "image", data: "private attachment" },
        ] }] },
        { sourceEntry: { id: "tool" }, messages: [{ role: "toolResult", content: "private tool log" }] },
        { sourceEntry: { id: "reply" }, messages: [{ role: "assistant", stopReason: "stop", content: [
          { type: "thinking", thinking: "private reasoning" },
          { type: "text", text: "I merged the workflow and verified terminal-close sync." },
        ] }] },
      ] }),
    },
  };
  const pi = {
    on(event, handler) { handlers[event] = handler; },
    getSessionName() { return name; },
    setSessionName(value) { name = value; },
    appendEntry(customType, data) { entries.push({ type: "custom", customType, data, timestamp: new Date().toISOString() }); },
    appendUsage(usage) { usages.push(usage); },
  };
  extension(pi);
  return { emit: (event, data = {}) => handlers[event](data, context), pi, entries, calls, usages, response,
    changeBranch: () => { leaf = "other"; } };
}

const modelSummary = {
  provider: "fixture", model: "mock", stopReason: "stop", usage: { input: 20, output: 12 },
  content: [{ type: "text", text: "Consolidated Pi tooling and verified terminal-close sync. Omit this second sentence." }],
};
const tick = () => new Promise(setImmediate);

function enableModelSummaries(t) {
  for (const key of ["PI_OFFLINE", "PI_NO_SESSION_SUMMARY"]) {
    const value = process.env[key];
    delete process.env[key];
    t.after(() => { if (value !== undefined) process.env[key] = value; });
  }
}

test("defaults to the recorded working folder and respects explicit names and clearing", () => {
  for (const [opts, expected] of [[{}, "local-tooling"], [{ name: "My session" }, "My session"],
    [{ cleared: true }, undefined], [{ persistent: false }, undefined]]) {
    const f = fixture(opts);
    f.emit("session_start");
    assert.equal(f.pi.getSessionName(), expected);
  }
});

test("saves an immediate excerpt, then a bounded one-sentence summary from the session model", async (t) => {
  enableModelSummaries(t);
  const f = fixture();
  assert.equal(f.emit("agent_settled"), undefined, "do not block Pi waiting for a summary");
  assert.deepEqual(f.entries[0].data, { text: "Consolidate Pi session tooling.", source: "excerpt", turnId: "ask" });
  assert.equal(f.calls.length, 1);
  const { model, input, options } = f.calls[0];
  assert.equal(model.id, "mock");
  assert.equal(options.maxTokens, 96);
  assert.equal(options.maxRetries, 0);
  assert.equal(input.tools, undefined);
  const inputText = input.messages[0].content;
  assert.match(inputText, /verified terminal-close sync/);
  assert.doesNotMatch(inputText, /private/);
  f.response.resolve(modelSummary);
  await tick();
  assert.equal(f.entries[1].customType, "workspace-summary");
  assert.deepEqual(f.entries[1].data, {
    text: "Consolidated Pi tooling and verified terminal-close sync.", source: "model", turnId: "ask",
  });
  assert.equal(f.usages[0].kind, "workspace-summary");
  f.emit("agent_settled");
  assert.equal(f.calls.length, 1);
});

test("quit cancels a background model request and a changed branch rejects stale results", async (t) => {
  enableModelSummaries(t);
  for (const action of ["quit", "switch"]) {
    const f = fixture();
    f.emit("agent_settled");
    if (action === "quit") {
      assert.equal(f.emit("session_shutdown"), undefined);
      assert.equal(f.calls[0].options.signal.aborted, true);
    } else {
      f.changeBranch();
    }
    f.response.resolve(modelSummary);
    await tick();
    assert.equal(f.entries.length, 1);
    assert.equal(f.usages.length, 0);
  }
});

test("offline mode persists the excerpt without spending model quota", () => {
  const saved = process.env.PI_OFFLINE;
  process.env.PI_OFFLINE = "1";
  try {
    const f = fixture();
    f.emit("agent_settled");
    assert.equal(f.calls.length, 0);
    assert.equal(f.entries[0].data.source, "excerpt");
  } finally {
    if (saved === undefined) delete process.env.PI_OFFLINE;
    else process.env.PI_OFFLINE = saved;
  }
});
