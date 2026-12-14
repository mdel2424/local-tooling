import assert from "node:assert/strict";
import { mkdtemp, mkdir, rm } from "node:fs/promises";
import { join } from "node:path";
import { tmpdir } from "node:os";
import { test } from "node:test";
import setup, { singleNewCommit } from "../pi/project-push.ts";

const base = "a".repeat(40), next = "b".repeat(40), other = "c".repeat(40);
const ref = "refs/heads/main", tracking = "refs/remotes/origin/main";
const url = "https://github.com/example/demo.git";
const toolName = "queue_project_push";

test("one new commit must descend directly from the published base", () => {
  assert.ok(singleNewCommit(`${next} ${base}`, next, base));
  assert.ok(!singleNewCommit(`${next} ${other}`, next, base));
  assert.ok(!singleNewCommit(`${next} ${base} ${other}`, next, base));
});

test("project opt-in is remembered; only a queued clean commit can be pushed on a completed run", async (t) => {
  const dir = await mkdtemp(join(tmpdir(), "pi-project-push-"));
  const common = join(dir, ".git");
  await mkdir(common);
  const previousRoot = process.env.PI_CODING_AGENT_DIR;
  const previousOffline = process.env.PI_OFFLINE;
  process.env.PI_CODING_AGENT_DIR = dir;
  delete process.env.PI_OFFLINE;
  t.after(async () => {
    if (previousRoot === undefined) delete process.env.PI_CODING_AGENT_DIR;
    else process.env.PI_CODING_AGENT_DIR = previousRoot;
    if (previousOffline === undefined) delete process.env.PI_OFFLINE;
    else process.env.PI_OFFLINE = previousOffline;
    await rm(dir, { recursive: true, force: true });
  });
  let head = base, published = base, upstream = base, branch = "main", dirty = false;
  let prompts = 0, network = [];
  let answer = "Yes — push this branch (may be public)";
  const commands = {}, events = {};
  let tool;
  const result = (stdout = "", code = 0) => ({ stdout, stderr: "", code });
  const git = async (cmd, argv) => {
    assert.equal(cmd, "env");
    assert.deepEqual(argv.slice(0, 2), ["GIT_TERMINAL_PROMPT=0", "git"]);
    const args = argv.slice(2), [verb, flag, name] = args;
    if (verb === "rev-parse") {
      const values = { "--show-toplevel": dir, "--git-common-dir": common, HEAD: head, "@{upstream}": upstream,
        "--symbolic-full-name": tracking };
      return result(values[flag]);
    }
    if (verb === "symbolic-ref") return result(branch);
    if (verb === "config") return result(name.endsWith(".remote") ? "origin" : ref);
    if (verb === "check-ref-format") return result(ref);
    if (verb === "remote") return result(url);
    if (verb === "status") return result(dirty ? " M existing.txt\n" : "");
    if (verb === "rev-list") return result(`${head} ${base}`);
    if (verb === "ls-remote") { network.push(args); return result(`${published}\t${ref}\n`); }
    if (verb === "push") { network.push(args); return result(); }
    if (verb === "update-ref") { assert.deepEqual(args, ["update-ref", tracking, next, base]); return result(); }
    assert.fail(`Unexpected Git command: ${args.join(" ")}`);
  };
  await setup({ exec: git, getFlag: () => false, on: (name, fn) => { events[name] = fn; },
    registerTool: (value) => { tool = value; }, registerCommand: (name, command) => { commands[name] = command; } },
  async () => ({ Type: { Object: (x) => x, String: (x) => x } }));
  const ctx = { mode: "tui", hasUI: true, cwd: dir, isProjectTrusted: () => true,
    ui: { select: async (title) => { assert.match(title, /github\.com\/example\/demo\.git \(main\)/); prompts++; return answer; }, notify() {} } };
  const start = async () => {
    const options = { selectedTools: ["read"] };
    await events.before_agent_start({ systemPromptOptions: options }, ctx);
    return options.selectedTools.includes(toolName);
  };
  const finish = async (completed, aborted = false) => {
    events.agent_before_settle({ outcome: completed ? "completed" : "error" });
    await events.agent_settled({ aborted }, ctx);
  };
  const queue = (milestone = "Finish the fixture migration", verification = "Migration and rollback checks passed") =>
    tool.execute("fixture", { commit: next, milestone, verification }, undefined, undefined, ctx);
  await events.session_start({}, ctx);
  await events.session_start({}, ctx);
  assert.equal(prompts, 1);
  dirty = true;
  assert.equal(await start(), false);
  dirty = false; upstream = other;
  assert.equal(await start(), false);
  upstream = base;
  assert.ok(await start());
  head = next;
  await assert.rejects(queue(" "), /completed milestone/);
  await assert.rejects(queue("Finish the migration", " "), /verified/);
  await finish(true);
  assert.deepEqual(network, []); // A finished turn and a new commit alone are not enough.
  head = base;
  assert.ok(await start());
  head = next;
  await queue();
  await finish(true, true);
  assert.deepEqual(network, []);
  head = base;
  assert.ok(await start());
  head = next;
  await queue();
  await finish(false);
  assert.deepEqual(network, []);
  head = base;
  assert.ok(await start());
  head = next;
  await queue();
  published = other;
  await finish(true);
  assert.deepEqual(network.map((a) => a[0]), ["ls-remote"]);
  head = base; published = base; network = [];
  assert.ok(await start());
  head = next;
  await queue();
  branch = "different";
  await finish(true);
  assert.deepEqual(network, []);
  branch = "main"; head = base;
  assert.ok(await start());
  head = next;
  await queue();
  await finish(true);
  assert.deepEqual(network, [["ls-remote", "--exit-code", url, ref],
    ["push", "--no-follow-tags", "--recurse-submodules=no", url, `${next}:${ref}`]]);
  answer = "No — keep pushes manual";
  await commands.autopush.handler("", ctx);
  head = base;
  assert.equal(await start(), false);
  await events.session_start({}, ctx);
  assert.equal(prompts, 2);
});
