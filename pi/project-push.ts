import { createHash, randomUUID } from "node:crypto";
import { lstat, mkdir, readFile, realpath, rename, unlink, writeFile } from "node:fs/promises";
import { homedir } from "node:os";
import { isAbsolute, join, resolve } from "node:path";
import type { ExtensionAPI, ExtensionContext } from "@earendil-works/pi-coding-agent";

const tool = "queue_project_push";
const sha = /^(?:[0-9a-f]{40}|[0-9a-f]{64})$/;
const github = /^(?:https:\/\/github\.com\/|git@github\.com:|ssh:\/\/git@github\.com\/)[\w.-]+\/[\w.-]+$/i;
type Target = { branch: string; ref: string; url: string };
type Choice = { enabled: boolean; target?: Target };
type Repo = { root: string; common: string; target?: Target };
type Run = { repo: Repo; target: Target; base: string; tracking: string; queued?: string; completed: boolean };

export function sameTarget(a: Target | undefined, b: Target | undefined): boolean {
  return !!a && !!b && a.branch === b.branch && a.url === b.url && a.ref === b.ref;
}

export function singleNewCommit(parents: string, head: string, base: string): boolean {
  return sha.test(head) && sha.test(base) && head !== base && parents.trim() === `${head} ${base}`;
}

export default async function projectPush(pi: ExtensionAPI, loadSchema = () => import("typebox")) {
  const { Type } = await loadSchema();
  const dir = join(process.env.PI_CODING_AGENT_DIR || join(homedir(), ".pi", "agent"), "project-push");
  const file = (repo: Repo) => join(dir, createHash("sha256").update(repo.common).digest("hex") + ".json");
  let run: Run | undefined;
  const safe = (ctx: ExtensionContext) => ctx.mode === "tui" && ctx.hasUI && ctx.isProjectTrusted() &&
    !pi.getFlag("supervised") && !/^(1|yes|true)$/i.test(process.env.PI_OFFLINE || "");
  const git = (cwd: string, args: string[], timeout = 4_000, signal?: AbortSignal) =>
    pi.exec("env", ["GIT_TERMINAL_PROMPT=0", "git", ...args], { cwd, timeout, signal, maxBuffer: 512 * 1024 });
  const text = async (cwd: string, ...args: string[]) => {
    const result = await git(cwd, args);
    return result.code === 0 && !result.truncated ? result.stdout.trim() : "";
  };
  async function project(cwd: string): Promise<Repo | undefined> {
    const root = await text(cwd, "rev-parse", "--show-toplevel");
    if (!isAbsolute(root)) return;
    const [commonPath, branch] = await Promise.all([
      text(root, "rev-parse", "--git-common-dir"), text(root, "symbolic-ref", "--quiet", "--short", "HEAD"),
    ]);
    if (!commonPath) return;
    const repo: Repo = { root, common: await realpath(resolve(root, commonPath)) };
    if (!branch) return repo;
    const [remote, ref] = await Promise.all([
      text(root, "config", "--get", `branch.${branch}.remote`), text(root, "config", "--get", `branch.${branch}.merge`),
    ]);
    if (!remote || remote.startsWith("-") || !ref.startsWith("refs/heads/") || !(await text(root, "check-ref-format", "--normalize", ref))) return repo;
    const [url, fetchUrl] = await Promise.all([
      text(root, "remote", "get-url", "--push", "--all", remote), text(root, "remote", "get-url", remote),
    ]);
    if (github.test(url) && url === fetchUrl) repo.target = { branch, ref, url };
    return repo;
  }
  async function privateDir(create = false) {
    if (create) await mkdir(dir, { recursive: true, mode: 0o700 });
    const info = await lstat(dir);
    if (!info.isDirectory() || info.uid !== process.getuid?.() || (info.mode & 0o077)) throw new Error("Project push preferences are not private.");
  }
  async function load(repo: Repo): Promise<Choice | undefined> {
    try {
      await privateDir();
      const info = await lstat(file(repo));
      if (!info.isFile() || info.uid !== process.getuid?.() || (info.mode & 0o077) || info.size > 4096) return { enabled: false };
      const value = JSON.parse(await readFile(file(repo), "utf8"));
      return { enabled: value?.enabled === true, target: value?.target };
    } catch (error) {
      return (error as NodeJS.ErrnoException).code === "ENOENT" ? undefined : { enabled: false };
    }
  }
  async function save(repo: Repo, choice: Choice) {
    await privateDir(true);
    const pending = join(dir, `${randomUUID()}.tmp`);
    try {
      await writeFile(pending, JSON.stringify(choice), { mode: 0o600, flag: "wx" });
      await rename(pending, file(repo));
    } finally { await unlink(pending).catch(() => {}); }
  }
  async function ask(repo: Repo, ctx: ExtensionContext) {
    if (!repo.target) return;
    const { url, ref } = repo.target;
    const answer = await ctx.ui.select(`Auto-push finished Pi work to ${url} (${ref.slice(11)})?`, [
      "No — keep pushes manual", "Yes — push this branch (may be public)", "Ask me next time",
    ]);
    if (answer?.startsWith("No")) await save(repo, { enabled: false });
    else if (answer?.startsWith("Yes")) await save(repo, { enabled: true, target: repo.target });
  }
  async function clean(root: string) {
    const status = await git(root, ["status", "--porcelain", "--untracked-files=normal"]);
    return status.code === 0 && !status.truncated && !status.stdout.trim();
  }
  async function validCommit(current: Run, head: string) {
    const repo = await project(current.repo.root);
    return repo?.common === current.repo.common && sameTarget(repo.target, current.target) &&
      await text(current.repo.root, "rev-parse", "HEAD") === head && await clean(current.repo.root) &&
      singleNewCommit(await text(current.repo.root, "rev-list", "--parents", "-n", "1", head), head, current.base);
  }
  pi.on("session_start", async (_event, ctx) => {
    if (!safe(ctx)) return;
    try {
      const repo = await project(ctx.cwd);
      if (repo?.target && !(await load(repo))) await ask(repo, ctx);
    } catch { ctx.ui.notify("Could not load project auto-push settings. Pushes remain manual.", "warning"); }
  });
  pi.registerCommand("autopush", {
    description: "Change this project’s GitHub auto-push preference",
    async handler(_args, ctx) {
      if (!safe(ctx)) { ctx.ui.notify("Auto-push is unavailable in supervised or offline Pi.", "info"); return; }
      const repo = await project(ctx.cwd);
      if (repo?.target) await ask(repo, ctx);
      else ctx.ui.notify("Set a GitHub upstream for this branch first.", "info");
    },
  });
  pi.on("before_agent_start", async ({ systemPromptOptions }, ctx) => {
    run = undefined;
    if (!safe(ctx) || !systemPromptOptions.selectedTools.length) return;
    const repo = await project(ctx.cwd);
    if (!repo?.target) return;
    const choice = await load(repo);
    if (!choice?.enabled || !sameTarget(choice.target, repo.target) || !(await clean(repo.root))) return;
    const [base, upstream, tracking] = await Promise.all([
      text(repo.root, "rev-parse", "HEAD"), text(repo.root, "rev-parse", "@{upstream}"),
      text(repo.root, "rev-parse", "--symbolic-full-name", "@{upstream}"),
    ]);
    if (!sha.test(base) || base !== upstream || !tracking.startsWith("refs/remotes/")) return;
    run = { repo, target: repo.target, base, tracking, completed: false };
    if (!systemPromptOptions.selectedTools.includes(tool)) systemPromptOptions.selectedTools.push(tool);
  });
  pi.registerTool({
    name: tool,
    label: "Queue project push",
    defaultActive: false,
    description: "Queue the verified commit for a substantial, finished milestone on the opted-in GitHub branch. Does not stage, commit, or push now.",
    promptGuidelines: [
      "Auto-push is for finished, substantial milestones only: a feature, redesign, migration, or significant fix. A turn ending is not a milestone. Do not create a commit for auto-push or queue one during questions, planning, small edits, intermediate iterations, or while the user is still refining the same work. A context switch is a checkpoint only if the prior work is complete and verified; if it is unclear whether the milestone is finished, leave it local.",
      "At a verified milestone, stage only task files and create one scoped Git commit. Never amend, stage unrelated files, or commit secrets. Call queue_project_push with the exact SHA, the completed milestone, and what verified it. Respect requests not to commit or push. An explicit request to push can be handled separately with normal Git safety checks.",
    ],
    parameters: Type.Object({
      commit: Type.String({ pattern: sha.source }),
      milestone: Type.String({ minLength: 1, maxLength: 240, description: "The substantial, completed outcome (not an intermediate step)." }),
      verification: Type.String({ minLength: 1, maxLength: 240, description: "The checks that passed for this milestone." }),
    }),
    async execute(_id, { commit, milestone, verification }, _signal, _update, ctx) {
      if (!milestone?.trim() || !verification?.trim()) {
        throw new Error("Describe the completed milestone and the checks that verified it.");
      }
      if (!run || !safe(ctx) || !sha.test(commit) || !(await validCommit(run, commit))) {
        throw new Error("Auto-push requires a clean worktree and one new commit on the approved branch.");
      }
      run.queued = commit;
      return { content: [{ type: "text", text: "Queued for push after the turn settles. Not pushed yet." }], details: {} };
    },
  });
  pi.on("agent_before_settle", ({ outcome }) => { if (run) run.completed = outcome === "completed"; });
  pi.on("agent_settled", async ({ aborted }, ctx) => {
    const current = run;
    run = undefined;
    if (!current?.queued || aborted || !current.completed || !safe(ctx)) return;
    const { repo, target, base, queued } = current;
    try {
      const choice = await load(repo);
      if (!choice?.enabled || !sameTarget(choice.target, target) || !(await validCommit(current, queued))) {
        ctx.ui.notify("Auto-push skipped: checkout or preference changed.", "warning");
        return;
      }
      const remote = await git(repo.root, ["ls-remote", "--exit-code", target.url, target.ref], 20_000, ctx.signal);
      if (remote.code !== 0 || remote.stdout.trim() !== `${base}\t${target.ref}` || !(await validCommit(current, queued))) {
        ctx.ui.notify("Auto-push skipped: could not verify the remote base or the checkout changed.", "warning");
        return;
      }
      const pushed = await git(repo.root, ["push", "--no-follow-tags", "--recurse-submodules=no", target.url,
        `${queued}:${target.ref}`], 60_000, ctx.signal);
      if (pushed.code !== 0 || pushed.truncated) {
        ctx.ui.notify("Could not confirm the auto-push. Check Git before retrying.", "warning");
        return;
      }
      // Push uses the pinned URL, so Git doesn't advance the named remote's tracking ref.
      // Compare-and-swap keeps a concurrent fetch from being overwritten.
      await git(repo.root, ["update-ref", current.tracking, queued, base]).catch(() => {});
      ctx.ui.notify(`Pushed ${queued.slice(0, 8)} to ${target.ref.slice(11)}.`, "info");
    } catch { ctx.ui.notify("Auto-push could not finish. Check Git before retrying.", "warning"); }
  });
}
