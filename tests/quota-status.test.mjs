import assert from "node:assert/strict";
import { lstat, mkdtemp, readdir, readFile, rm, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { test } from "node:test";
import extension, { agyGemini, chatgptEvent, chatgptHeaders, countdown, lowCodexWindows, promptUsage, promptUsageLine, quotaText, weeklyHandoffDue } from "../pi/quota-status.ts";

const now = Date.parse("2026-12-05T04:00:00Z");
const hour = 3_600_000;
const headers = (at) => ({
  "x-codex-primary-window-minutes": "300",
  "x-codex-primary-used-percent": "12.5",
  "x-codex-primary-reset-at": String((at + 2 * hour) / 1000),
  "x-codex-secondary-window-minutes": "10080",
  "x-codex-secondary-used-percent": "42",
  "x-codex-secondary-reset-at": String((at + 49 * hour) / 1000),
});
const agyOutput = (at) => JSON.stringify({ command: { data: { groups: [
  { buckets: [
    { id: "gemini-5h", remaining_fraction: 0.88, reset_time: new Date(at + 4 * hour).toISOString() },
    { id: "gemini-weekly", remaining_fraction: 0.29, reset_time: "1970-01-01T00:00:00Z" },
  ] },
  { buckets: [{ id: "3p-weekly", remaining_fraction: 0.9 }] },
] } } });

test("ChatGPT quotas use actual window sizes, not slot order", () => {
  const short = { window_minutes: 300, used_percent: 12.5, reset_at: (now + 2 * hour) / 1000 };
  const week = { window_minutes: 10080, used_percent: 42, reset_at: (now + 49 * hour) / 1000 };
  const fromEvent = chatgptEvent({ type: "codex.rate_limits", rate_limits: { primary: week, secondary: short } }, now);
  const fromHeaders = chatgptHeaders(headers(now), now);
  assert.deepEqual(fromEvent, fromHeaders);
  assert.equal(quotaText("5h", fromEvent["5h"], now), "5h 87%/2h");
  assert.equal(quotaText("wk", fromEvent.wk, now), "wk 58%/2d1h");
  assert.deepEqual(chatgptEvent({ type: "codex.rate_limits", metered_limit_name: "other", rate_limits: { primary: short } }, now), {});
  assert.deepEqual(chatgptHeaders({ "x-codex-primary-window-minutes": "300", "x-codex-primary-used-percent": " " }, now), {});
});

test("AGY reads Gemini only and omits unavailable reset time", () => {
  const data = agyGemini(agyOutput(now), now);
  assert.equal(quotaText("5h", data["5h"], now), "5h 88%/4h");
  assert.equal(quotaText("wk", data.wk, now), "wk 29%");
  assert.deepEqual(agyGemini('{"command":{"data":{"groups":{}}}}', now), {});
  assert.equal(quotaText("5h", data["5h"], now + 4 * hour), "5h due");
  assert.equal(countdown(30_000), "<1m");
  assert.equal(countdown(4.5 * hour), "4h30m");
});

test("Codex warns below 25% in either window and ignores stale readings", () => {
  const entry = (remaining, resetAt = now + hour, observedAt = now) => ({ remaining, resetAt, observedAt });
  assert.deepEqual(lowCodexWindows({ "5h": entry(25), wk: entry(24.9) }, now), ["wk 24%"]);
  assert.deepEqual(lowCodexWindows({ "5h": entry(24.9), wk: entry(80) }, now), ["5h 24%"]);
  assert.deepEqual(lowCodexWindows({ "5h": entry(25), wk: entry(25) }, now), []);
  assert.deepEqual(lowCodexWindows({ "5h": entry(0), wk: entry(0.5) }, now), ["5h 0%", "wk 0%"]);
  assert.deepEqual(lowCodexWindows({ "5h": entry(2, now), wk: entry(1, now + hour, now - 169 * hour) }, now), []);
  assert.deepEqual(lowCodexWindows({ "5h": { remaining: 3, observedAt: now - 10 * 60_000 } }, now), []);
});

test("prompt usage excludes cached input while preserving recorded cost and account quota", () => {
  const first = { input: 200, cacheRead: 1000, cacheWrite: 0, output: 81, cost: { total: 0.003, totalFromProvider: true } };
  const other = { input: 31, cacheRead: 0, cacheWrite: 9, output: 11, cost: { total: 0.002 } };
  const entries = [{ type: "message", message: { role: "assistant", usage: first } }, { type: "usage", usage: other }];
  const before = { remaining: 74.2, resetAt: now + hour, observedAt: now };
  const after = { remaining: 73.8, resetAt: now + hour, observedAt: now + 1000 };
  const usage = promptUsage(entries, before, after);
  assert.equal(usage.input, 231);
  assert.equal(usage.output, 92);
  assert.equal(promptUsageLine(usage), "In 231 · Out 92 · ~$0.0050 · 5h 0.4%");
  assert.match(promptUsageLine({ ...usage, elapsedMs: 8700 }), / · 9s$/);
  assert.match(promptUsageLine({ ...usage, elapsedMs: 125000 }), / · 2m 5s$/);
  assert.match(promptUsageLine(promptUsage(entries, before, { ...after, resetAt: now + 2 * hour })), /5h —$/);
  assert.match(promptUsageLine(promptUsage(entries, before, { ...after, remaining: 75 })), /5h —$/);
  assert.match(promptUsageLine(promptUsage(entries, before, { ...after, remaining: before.remaining })), /5h 0%$/);
  assert.match(promptUsageLine(promptUsage(entries, before)), /5h —$/);
  assert.equal(promptUsage([]), undefined);
});

test("handoff starts at 1% weekly, not five-hour quota, and ignores expired readings", () => {
  const entry = (remaining, resetAt = now + hour) => ({ remaining, resetAt, observedAt: now });
  assert.equal(weeklyHandoffDue({ wk: entry(1) }, now), true);
  assert.equal(weeklyHandoffDue({ wk: entry(1.1), "5h": entry(0) }, now), false);
  assert.equal(weeklyHandoffDue({ wk: entry(1, now) }, now), false);
  assert.equal(weeklyHandoffDue({ "5h": entry(2) }, now), false);
});

test("critical weekly Codex quota saves private checkpoints without blocking input", async (t) => {
  const dir = await mkdtemp(join(tmpdir(), "pi-codex-cutoff-"));
  const saved = Object.fromEntries(["PI_CODING_AGENT_DIR", "PI_ALLOW_LOW_CODEX"].map((name) => [name, process.env[name]]));
  t.after(async () => {
    for (const [name, value] of Object.entries(saved)) {
      if (value === undefined) delete process.env[name];
      else process.env[name] = value;
    }
    await rm(dir, { recursive: true, force: true });
  });
  process.env.PI_CODING_AGENT_DIR = dir;
  delete process.env.PI_ALLOW_LOW_CODEX;
  const at = Date.now();
  await writeFile(join(dir, "quota-chatgpt.json"), JSON.stringify({ wk: { remaining: 50, observedAt: at, resetAt: at + hour } }));
  const events = {};
  const commands = {};
  const tools = {};
  let notification = "";
  extension({ on: (name, callback) => { events[name] = callback; },
    registerCommand: (name, command) => { commands[name] = command; },
    registerTool: (tool) => { tools[tool.name] = tool; },
    exec: () => assert.fail("the guard must not send the draft or launch a command"),
  }, undefined, async () => ({}));
  const ctx = { mode: "tui", model: { provider: "openai-codex" }, cwd: "/work/project",
    sessionManager: { getSessionId: () => "session/fixture" }, ui: {
    notify: (message) => { notification = message; },
  } };
  const makeTurn = (selectedTools = ["mcp__agy_partner__delegate_to_agy"]) => ({ systemPromptOptions: { selectedTools } });
  assert.equal(events.input, undefined);
  const turn = makeTurn();
  await events.before_agent_start(turn, ctx);
  await events.before_agent_start(turn, ctx);
  assert.equal(turn.systemPromptOptions.promptGuidelines, undefined);
  const noTool = makeTurn([]);
  await events.before_agent_start(noTool, ctx);
  assert.equal(noTool.systemPromptOptions.promptGuidelines, undefined);
  const otherProvider = { ...ctx, model: { provider: "anthropic" } };
  const otherTurn = makeTurn();
  await events.before_agent_start(otherTurn, otherProvider);
  assert.equal(otherTurn.systemPromptOptions.promptGuidelines, undefined);

  await writeFile(join(dir, "quota-chatgpt.json"), JSON.stringify({ wk: { remaining: 50.1, observedAt: at + 1, resetAt: at + hour } }));
  const normal = makeTurn();
  await events.before_agent_start(normal, ctx);
  assert.equal(normal.systemPromptOptions.promptGuidelines, undefined);

  await commands["agy-handoff"].handler("", ctx);
  assert.match(notification, /No private AGY checkpoint/);
  const quotaFile = join(dir, "quota-chatgpt.json");
  await writeFile(quotaFile, JSON.stringify({ wk: { remaining: 1, observedAt: at + 2, resetAt: at + hour } }));
  const critical = makeTurn([]);
  await events.before_agent_start(critical, ctx);
  assert.deepEqual(critical.systemPromptOptions.selectedTools, ["agy_checkpoint"]);
  assert.match(critical.systemPromptOptions.promptGuidelines[0], /call agy_checkpoint early/);
  const save = (summary) => tools.agy_checkpoint.execute("call", { summary }, undefined, undefined, ctx);
  await assert.rejects(save("é".repeat(2001)), /4000 bytes/);
  await save("Initial implementation.");
  await save("Next: run the targeted test.");
  const checkpointDir = join(dir, "agy-handoffs");
  const [name, ...others] = await readdir(checkpointDir);
  assert.deepEqual(others, []);
  assert.match(name, /^[0-9a-f]{24}\.md$/);
  const file = join(checkpointDir, name);
  assert.equal((await lstat(checkpointDir)).mode & 0o777, 0o700);
  assert.equal((await lstat(file)).mode & 0o777, 0o600);
  const note = await readFile(file, "utf8");
  assert.match(note, /Workspace: \/work\/project[\s\S]*Next: run the targeted test\./);
  assert.doesNotMatch(note, /Initial implementation/);
  await commands["agy-handoff"].handler("", ctx);
  assert.ok(notification.includes(file));

  process.env.PI_ALLOW_LOW_CODEX = "1";
  const bypassed = makeTurn();
  await events.before_agent_start(bypassed, ctx);
  assert.equal(bypassed.systemPromptOptions.promptGuidelines, undefined);
});

test("the five-hour guard checks before the first request and again mid-run", async (t) => {
  const dir = await mkdtemp(join(tmpdir(), "pi-agy-midrun-"));
  const saved = Object.fromEntries(["PI_CODING_AGENT_DIR", "PI_ALLOW_LOW_CODEX"].map((key) => [key, process.env[key]]));
  process.env.PI_CODING_AGENT_DIR = dir;
  delete process.env.PI_ALLOW_LOW_CODEX;
  const events = {};
  const delegate = "mcp__agy_partner__delegate_to_agy";
  let active = ["bash", delegate];
  let supervised = false;
  let approved = false;
  let confirmations = 0;
  const warnings = [];
  extension({ on: (name, fn) => { events[name] = fn; }, registerCommand() {},
    getActiveTools: () => active, getFlag: () => supervised });
  t.after(async () => {
    await events.session_shutdown();
    for (const [name, value] of Object.entries(saved)) {
      if (value === undefined) delete process.env[name];
      else process.env[name] = value;
    }
    await rm(dir, { recursive: true, force: true });
  });
  const ctx = { mode: "tui", hasUI: true, model: { provider: "openai-codex", id: "gpt-6.2-astra" },
    ui: {
      confirm: async (title) => { assert.match(title, /Spend Codex quota/); confirmations++; return approved; },
      notify: (message, level) => { assert.equal(level, "warning"); warnings.push(message); },
    } };
  const start = () => events.before_agent_start({ systemPromptOptions: { selectedTools: [...active] } }, ctx);
  const messages = [{ role: "system", content: "Existing instructions" }, { role: "user", content: "Fixture" }];
  const context = (c = ctx) => events.context_with_system({ messages }, c);
  const call = (toolName, c = ctx) => events.tool_call({ toolName }, c);
  const prior = Date.now() - 1000;
  await writeFile(join(dir, "quota-chatgpt.json"), JSON.stringify({
    "5h": { remaining: 20, observedAt: prior, resetAt: prior + hour },
    wk: { remaining: 90, observedAt: prior, resetAt: prior + 24 * hour },
  }));
  await start();
  // No provider response for this prompt has arrived yet. Leading system prompt must stay untouched to preserve prefix caching.
  const initialLow = await context();
  assert.equal(initialLow.messages[0], messages[0]);
  assert.equal(initialLow.messages.at(-1).role, "system");
  assert.match(initialLow.messages.at(-1).content, /5h 20% remaining.*delegate_to_agy/);
  const report5h = (used, weeklyUsed = 20) => events.after_provider_response({ headers: { ...headers(Date.now()),
    "x-codex-primary-used-percent": String(used), "x-codex-secondary-used-percent": String(weeklyUsed) } }, ctx);
  report5h(75);
  assert.equal(await context(), undefined);
  assert.equal(await call("bash"), undefined);
  report5h(93);
  assert.doesNotMatch((await context()).messages.at(-1).content, /AGY-first mode/);
  report5h(93.5);
  assert.match((await context()).messages.at(-1).content, /AGY-first mode.*delegate_to_agy.*even if it looks small/);
  assert.equal(await call("bash"), undefined); // 80% weekly, even with under 7% of the short window.
  assert.equal(confirmations, 0);
  report5h(76);
  assert.match((await context()).messages.at(-1).content, /5h 24% remaining.*delegate_to_agy/);
  assert.equal(messages[0].content, "Existing instructions");
  active = ["bash"];
  assert.match((await context()).messages.at(-1).content, /delegation is unavailable/);
  active = ["bash", delegate];
  assert.equal(await context({ ...ctx, model: { provider: "another-provider" } }), undefined);
  assert.equal(await call(delegate), undefined);
  assert.equal(await call("agy_checkpoint"), undefined);
  const warned = warnings.length;
  await context();
  assert.equal(warnings.length, warned);
  assert.match(warnings.at(-1), /5h 24%.*won’t prompt/);
  report5h(20, 80);
  assert.match((await context()).messages.at(-1).content, /wk 20% remaining.*delegate_to_agy/);
  assert.equal(await call("bash"), undefined);
  report5h(20, 85);
  assert.equal(await call("bash"), undefined); // Exactly 15% is still warning-only.
  assert.equal(confirmations, 0);
  report5h(20, 86);
  assert.match((await context()).messages.at(-1).content, /wk 14% remaining.*delegate_to_agy/);
  assert.match(warnings.at(-1), /may require confirmation/);
  const blocked = await Promise.all([call("bash"), call("edit")]);
  assert.ok(blocked.every((r) => r.block));
  assert.equal(confirmations, 1);
  events.tool_execution_end({ toolName: delegate, isError: true, durationMs: 42 });
  assert.equal((await call("bash")).block, true);
  events.tool_execution_end({ toolName: delegate, isError: false, durationMs: 42 });
  assert.equal(await call("read"), undefined);
  assert.equal(await context(), undefined);
  await start();
  approved = true;
  assert.equal(await call("bash"), undefined);
  assert.equal(await call("edit"), undefined);
  assert.equal(confirmations, 2);
  await start();
  supervised = true;
  assert.equal(await call("bash"), undefined); // pi-workflow still asks the supervised approval.
  assert.equal(confirmations, 2);
  process.env.PI_ALLOW_LOW_CODEX = "1";
  assert.equal(await context(), undefined);
});

test("footer caches only quotas, reloads locally, and respects offline", async () => {
  const home = await mkdtemp(join(tmpdir(), "pi-quota-test-"));
  const saved = Object.fromEntries(["PI_CODING_AGENT_DIR", "PI_OFFLINE", "PI_NO_AGY_USAGE"].map((name) => [name, process.env[name]]));
  process.env.PI_CODING_AGENT_DIR = home;
  delete process.env.PI_OFFLINE;
  delete process.env.PI_NO_AGY_USAGE;
  let calls = 0;
  let redraws = 0;
  let clock = 0;
  let footer;
  const setTitle = (title) => { terminal.title = title; };
  const terminal = { setTitle, title: "" };
  const theme = { fg: (_color, text) => text };
  const widthTools = {
    visibleWidth: (text) => text.length,
    truncateToWidth: (text, width) => text.slice(0, width),
    wrapTextWithAnsi: (text, width) => text.match(new RegExp(`.{1,${width}}(?:\\s|$)|.{1,${width}}`, "g")).map((row) => row.trim()),
  };
  const digits = { input: 1200, output: 90, cacheRead: 4_000_000, cacheWrite: 700, cost: { total: 0.005 } };
  const context = {
    mode: "tui", cwd: "/work/project", model: { provider: "openai-codex", id: "gpt-test", reasoning: true }, thinkingLevel: "high",
    getContextUsage: () => ({ percent: 7.5, contextWindow: 200_000 }),
    sessionManager: { getLeafId: () => "entry", getSessionName: () => "Review",
      getEntries: () => [{ type: "message", message: { role: "assistant", usage: digits } }] },
    ui: { setFooter: (make) => { footer = make({ terminal, requestRender: () => { redraws++; } }, theme, {
      getGitBranch: () => "main", onBranchChange: () => () => {}, getExtensionStatuses: () => new Map([["other", "Other status"]]),
    }); }, notify: () => {} },
  };
  const runners = [];
  function start() {
    const events = {};
    runners.push(events);
    const commands = {};
    extension({ on: (name, callback) => { events[name] = callback; }, registerCommand: (name, cmd) => { commands[name] = cmd; },
      exec: async (cmd, args) => {
        assert.equal(cmd, "agy");
        assert.deepEqual(args, ["usage", "--json"]);
        calls++;
        return { code: 0, stdout: agyOutput(Date.now()), stderr: "do not persist" };
      },
    }, async () => widthTools, undefined, () => clock);
    return { events, commands };
  }
  try {
    const { events, commands } = start();
    await events.session_start({}, context);
    assert.equal(terminal.title, "π(project)");
    events.agent_start({}, context);
    assert.equal(terminal.title, "Π(project)");
    terminal.setTitle("pi - Renamed session - project");
    assert.equal(terminal.title, "Π(project)");
    events.agent_settled({ aborted: true }, context);
    assert.equal(terminal.title, "π(project)");
    await commands.quota.handler("", context);
    events.after_provider_response({ headers: headers(Date.now()) }, context);
    const wide = footer.render(120);
    assert.match(wide[0], /^\/work\/project \(main\) • Review +gpt-test • high$/);
    const usageLine = "Ctx 7.5% of 200k · In 1.2k · Out 90 · $0.005";
    assert.ok(wide[1].startsWith(usageLine));
    assert.match(wide[1].slice(usageLine.length), /^ +ChatGPT 5h 87%.* · AGY 5h 88%/);
    assert.equal(wide[0].length, 120);
    assert.equal(wide[1].length, 120);
    assert.equal(wide[2], "Other status");
    assert.doesNotMatch(wide.join("\n"), /4\.0M|W700/);
    const narrow = footer.render(44);
    assert.match(narrow[1], /^ +gpt-test • high$/);
    assert.equal(narrow[2], usageLine);
    assert.match(narrow[3], /^ +ChatGPT 5h 87%.* wk 58%/);
    assert.match(narrow[4], /^ +AGY 5h 88%.* wk 29%$/);
    assert.ok(footer.render(16).every((line) => line.length <= 16));
    context.thinkingLevel = "low";
    events.thinking_level_select({}, context);
    assert.match(footer.render(120)[0], /gpt-test • low/);
    assert.ok(redraws >= 3);
    assert.ok(!footer.render(120).join().includes("TPS"));
    const sample = (start, end, output, stopReason) => {
      const message = { role: "assistant", usage: { output }, stopReason };
      const update = (type, delta) => events.message_update({ assistantMessageEvent: { type, delta } }, context);
      events.message_start({ message }, context);
      clock = start - 3000;
      update("thinking_start");
      clock = start;
      update("thinking_delta", "thinking");
      clock = end;
      update("toolcall_delta", "{}");
      clock = end + 4000;
      events.message_end({ message }, context);
    };
    sample(10_000, 11_000, 40, "toolUse");
    sample(50_000, 54_000, 80, "stop");
    sample(60_000, 62_000, 100, "aborted");
    sample(70_000, 70_050, 500, "stop");
    sample(80_000, 81_000, 0, "stop");
    for (const width of [120, 44, 32]) {
      const lines = footer.render(width);
      assert.match(lines.join("\n"), /gpt-test • low · 24\.0 TPS avg/);
      assert.match(lines.join("\n"), /In 1\.2k · Out 90/);
      assert.ok(lines.every((line) => line.length <= width));
    }
    await events.session_shutdown();
    for (const provider of ["chatgpt", "agy"]) {
      const data = JSON.parse(await readFile(join(home, `quota-${provider}.json`), "utf8"));
      assert.deepEqual(Object.keys(data).sort(), ["5h", "wk"]);
      assert.ok(Object.values(data).every((entry) => Object.keys(entry).every((key) => ["remaining", "observedAt", "resetAt"].includes(key))));
    }
    footer.dispose();
    assert.equal(terminal.setTitle, setTitle);
    process.env.PI_OFFLINE = "1";
    const before = calls;
    const offline = start();
    await offline.events.session_start({}, context);
    await offline.commands.quota.handler("", context);
    assert.match(footer.render(120)[1], /ChatGPT 5h 87%.*AGY 5h 88%/);
    assert.ok(!footer.render(120).join().includes("TPS"));
    assert.equal(calls, before);
    offline.events.after_provider_response({ headers: { ...headers(Date.now()),
      "x-codex-primary-used-percent": "80", "x-codex-secondary-used-percent": "20" } }, context);
    assert.ok(footer.render(120).includes("Low Codex: 5h 20% · AGY for larger tasks"));
    await offline.events.session_shutdown();
    footer.dispose();
  } finally {
    await Promise.all(runners.map((events) => events.session_shutdown()));
    for (const [name, value] of Object.entries(saved)) {
      if (value === undefined) delete process.env[name];
      else process.env[name] = value;
    }
    await rm(home, { recursive: true, force: true });
  }
});
