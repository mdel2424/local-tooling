import { createHash, randomUUID } from "node:crypto";
import { lstat, mkdir, readFile, rename, unlink, writeFile } from "node:fs/promises";
import { homedir } from "node:os";
import { basename, isAbsolute, join, relative, sep } from "node:path";
import type { ExtensionAPI, ExtensionContext } from "@earendil-works/pi-coding-agent";

const windows = ["5h", "wk"] as const;
const slots = ["primary", "secondary"] as const;
const providers = ["chatgpt", "agy"] as const;
const chatgptProvider = "openai-codex"; // Pi's provider ID, not a CLI dependency.
const shortDelegationThreshold = 25;
const shortAgyFirstThreshold = 7;
const weeklyDelegationThreshold = 25;
const weeklyConfirmationThreshold = 15;
const handoffThreshold = 1;
const checkpointTool = "agy_checkpoint";
const checkpointLimit = 4_000;
const checkpointGuidance = `Weekly Codex quota is at or below ${handoffThreshold}%. For substantive work, call ${checkpointTool} early, before long operations or delegating, and update it when progress matters. Keep a concise, self-contained note: workspace goal, progress and changed paths, checks run, unresolved work and the next concrete step. Include no secrets, unnecessary personal data, or transcript dumps. Keep it local; any AGY delegation still uses the existing approval flow.`;
export const agyDelegate = "mcp__agy_partner__delegate_to_agy";
const handoffGuidance = `Keep coordinating and replying in Pi. Use the current workspace's absolute path as cwd. Ask for concise findings and checks, then verify without redoing the work. Honor requests to work solo. If delegation or local work is declined, do not repeat the denied call.`;
const lowCodexGuidance = `For substantive work not yet handed off, make one scoped ${agyDelegate} call now rather than continuing local investigation or edits. Answer simple questions directly. ${handoffGuidance}`;
const agyFirstGuidance = `AGY-first mode: attempt one scoped ${agyDelegate} handoff before doing any work that needs tools, research, or analysis, even if it looks small. Reply directly only to quick questions you can answer without tools or investigation, or when the user explicitly asks you not to delegate. ${handoffGuidance}`;
type Window = typeof windows[number];
type Provider = typeof providers[number];
type Quota = { remaining: number; observedAt: number; resetAt?: number };
type Snapshot = Partial<Record<Window, Quota>>;
const minute = 60_000;
const agyInterval = 5 * minute;
const maxAge = 7 * 24 * 60 * minute;

const number = (value: unknown) => typeof value === "number" || (typeof value === "string" && value.trim()) ? Number(value) : NaN;
const activeWindow = (value: unknown): Window | undefined => {
  const minutes = number(value);
  return minutes === 300 ? "5h" : minutes === 10080 ? "wk" : undefined;
};
const quota = (remaining: number, resetAt: number, observedAt: number): Quota | undefined => {
  if (!Number.isFinite(remaining) || remaining < 0 || remaining > 100) return undefined;
  // Don't show missing timestamps or a provider's zero/epoch sentinel as a reset.
  const validReset = Number.isFinite(resetAt) && resetAt > 0 && Math.abs(resetAt - observedAt) <= maxAge * 2;
  return { remaining, observedAt, ...(validReset ? { resetAt } : {}) };
};

export function chatgptHeaders(headers: Record<string, string>, now: number): Snapshot {
  const result: Snapshot = {};
  for (const slot of slots) {
    const base = `x-codex-${slot}`;
    const window = activeWindow(headers[`${base}-window-minutes`]);
    const value = quota(100 - number(headers[`${base}-used-percent`]), 1000 * number(headers[`${base}-reset-at`]), now);
    if (window && value) result[window] = value;
  }
  return result;
}

export function chatgptEvent(data: unknown, now: number): Snapshot {
  if (!data || typeof data !== "object") return {};
  type Bucket = { window_minutes?: number; used_percent?: number; reset_at?: number };
  const event = data as { type?: string; metered_limit_name?: string; limit_name?: string;
    rate_limits?: Partial<Record<typeof slots[number], Bucket>> };
  if (event.type !== "codex.rate_limits" || (event.metered_limit_name ?? event.limit_name ?? "codex") !== "codex") return {};
  const result: Snapshot = {};
  for (const slot of slots) {
    const bucket = event.rate_limits?.[slot];
    const window = activeWindow(bucket?.window_minutes);
    const value = quota(100 - number(bucket?.used_percent), 1000 * number(bucket?.reset_at), now);
    if (window && value) result[window] = value;
  }
  return result;
}

export function agyGemini(json: string, now: number): Snapshot {
  type Bucket = { id?: string; remaining_fraction?: number; reset_time?: string };
  const result: Snapshot = {};
  const payload = JSON.parse(json) as { command?: { data?: { groups?: { buckets?: Bucket[] }[] } } } | null;
  const groups = payload?.command?.data?.groups;
  if (!Array.isArray(groups)) return result;
  for (const group of groups) {
    if (!Array.isArray(group?.buckets)) continue;
    for (const bucket of group.buckets) {
      const window = bucket?.id === "gemini-5h" ? "5h" : bucket?.id === "gemini-weekly" ? "wk" : undefined;
      if (!window) continue;
      const value = quota(100 * number(bucket.remaining_fraction), Date.parse(bucket.reset_time ?? ""), now);
      if (value) result[window] = value;
    }
  }
  return result;
}

export function countdown(ms: number): string {
  if (ms <= 0) return "due";
  const mins = Math.floor(ms / minute);
  if (!mins) return "<1m";
  const hrs = Math.floor(mins / 60);
  if (hrs >= 24) return `${Math.floor(hrs / 24)}d${hrs % 24 ? `${hrs % 24}h` : ""}`;
  return `${hrs ? `${hrs}h` : ""}${mins % 60 || !hrs ? `${mins % 60}m` : ""}`;
}

export function quotaText(window: Window, value: Quota, now: number): string {
  if (value.resetAt !== undefined && value.resetAt <= now) return `${window} due`;
  const pct = Math.floor(value.remaining + 1e-8);
  return `${window} ${pct}%${value.resetAt === undefined ? "" : `/${countdown(value.resetAt - now)}`}`;
}

function currentQuota(snapshot: Snapshot, window: Window, now: number): Quota | undefined {
  const value = snapshot[window];
  if (!value) return;
  const duration = (window === "5h" ? 300 : 10080) * minute;
  const age = now - value.observedAt;
  const current = age >= -minute && age <= duration &&
    (value.resetAt !== undefined ? value.resetAt > now : age <= 5 * minute);
  return current ? value : undefined;
}

export function lowCodexWindows(snapshot: Snapshot, now: number, maxReadingAge = Infinity) {
  return windows.flatMap((window) => {
    const value = currentQuota(snapshot, window, now);
    if (!value || now - value.observedAt > maxReadingAge) return [];
    const low = value.remaining < (window === "wk" ? weeklyDelegationThreshold : shortDelegationThreshold);
    return low ? [`${window} ${Math.floor(value.remaining)}%`] : [];
  });
}

export function weeklyHandoffDue(snapshot: Snapshot, now: number): boolean {
  return (currentQuota(snapshot, "wk", now)?.remaining ?? 100) <= handoffThreshold;
}

async function checkpointSchema() {
  const { Type } = await import("typebox");
  return Type.Object({ summary: Type.String({ minLength: 1, maxLength: checkpointLimit }) });
}

function merge(current: Snapshot, incoming: Snapshot) {
  for (const window of windows) {
    const value = incoming[window];
    if (!value || (current[window]?.observedAt ?? 0) > value.observedAt) continue;
    current[window] = value;
  }
}

async function readCache(file: string, now: number): Promise<Snapshot> {
  const result: Snapshot = {};
  try {
    const raw = JSON.parse(await readFile(file, "utf8")) as Snapshot | null;
    for (const window of windows) {
      const entry = raw?.[window];
      if (!entry || !Number.isFinite(entry.observedAt) || now - entry.observedAt > maxAge || entry.observedAt > now + minute) continue;
      const value = quota(number(entry.remaining), number(entry.resetAt), entry.observedAt);
      if (value) result[window] = value;
    }
  } catch { /* No saved snapshot, or it was unreadable. */ }
  return result;
}

const quotaRoot = () => process.env.PI_CODING_AGENT_DIR || join(homedir(), ".pi", "agent");

export function usesCodexSafeguard(ctx: Pick<ExtensionContext, "mode" | "model">): boolean {
  return ctx.mode === "tui" && ctx.model?.provider === chatgptProvider && process.env.PI_ALLOW_LOW_CODEX !== "1";
}

export async function freshLowCodexQuota(now = Date.now()): Promise<boolean> {
  const cached = await readCache(join(quotaRoot(), "quota-chatgpt.json"), now);
  return lowCodexWindows(cached, now, 15 * minute).length > 0;
}

type WidthTools = Pick<typeof import("@earendil-works/pi-tui"), "truncateToWidth" | "visibleWidth" | "wrapTextWithAnsi">;

function footerRows(width: number, workspace: string, usage: string[], model: string[], quotas: string[], tools: WidthTools): string[] {
  const { truncateToWidth: clip, visibleWidth: columns, wrapTextWithAnsi: wrap } = tools;
  const pack = (items: string[]) => {
    const rows: string[] = [];
    const append = (row: string) => {
      if (columns(row) <= width) rows.push(row);
      else rows.push(...wrap(row, width));
    };
    let row = "";
    for (const item of items) {
      const next = row ? `${row} · ${item}` : item;
      if (row && columns(next) > width) {
        append(row);
        row = item;
      } else row = next;
    }
    if (row) append(row);
    return rows;
  };
  const alignRight = (right: string, left = "") => left + " ".repeat(Math.max(0, width - columns(left) - columns(right))) + right;
  const pair = (left: string[], right: string[]) => {
    if (left.length === 1 && right.length === 1 && columns(left[0]) + columns(right[0]) + 2 <= width) {
      return [alignRight(right[0], left[0])];
    }
    return [...left, ...right.map((row) => alignRight(row))];
  };
  return [...pair([clip(workspace, width)], pack(model)), ...pair(pack(usage), pack(quotas))];
}

function shortenNumber(count: number): string {
  if (count < 1000) return String(count);
  if (count < 10_000) return `${(count / 1000).toFixed(1)}k`;
  if (count < 1_000_000) return `${Math.round(count / 1000)}k`;
  return `${(count / 1_000_000).toFixed(1)}M`;
}

type Entry = ReturnType<ExtensionContext["sessionManager"]["getEntries"]>[number];
const entryUsage = (entry: Entry) => entry.type === "message"
  ? (entry.message.role === "assistant" || entry.message.role === "toolResult" ? entry.message.usage : undefined)
  : (entry.type === "usage" || entry.type === "compaction" || entry.type === "branch_summary" ? entry.usage : undefined);
const usageEntry = "workstation-prompt-usage-uncached";
type PromptUsage = { input: number; output: number; usd: number; estimated: boolean; accountDelta?: number; elapsedMs?: number };

export function promptUsage(entries: readonly Entry[], before?: Quota, after?: Quota): PromptUsage | undefined {
  const result: PromptUsage = { input: 0, output: 0, usd: 0, estimated: false };
  for (const entry of entries) {
    const usage = entryUsage(entry);
    if (!usage) continue;
    result.input += usage.input;
    result.output += usage.output;
    result.usd += usage.cost.total;
    result.estimated ||= !usage.cost.totalFromProvider;
  }
  if (!result.input && !result.output && !result.usd) return;
  if (after && before?.resetAt !== undefined && before.resetAt === after.resetAt &&
      after.observedAt >= before.observedAt && after.remaining <= before.remaining) {
    result.accountDelta = before.remaining - after.remaining;
  }
  return result;
}

export function promptUsageLine(data: PromptUsage): string {
  const percent = (value: number) => String(Number(value.toFixed(2)));
  const usd = data.usd > 0 && data.usd < 0.0001 ? "<$0.0001" : `$${data.usd.toFixed(4)}`;
  const window = typeof data.accountDelta === "number" && Number.isFinite(data.accountDelta)
    ? `5h ${percent(data.accountDelta)}%` : "5h —";
  const seconds = typeof data.elapsedMs === "number" && Number.isFinite(data.elapsedMs)
    ? Math.max(0, Math.round(data.elapsedMs / 1000)) : undefined;
  const elapsed = seconds === undefined ? "" : seconds < 60 ? ` · ${seconds}s` :
    ` · ${Math.floor(seconds / 60)}m ${seconds % 60}s`;
  return `In ${shortenNumber(data.input)} · Out ${shortenNumber(data.output)} · ${data.estimated ? "~" : ""}${usd} · ${window}${elapsed}`;
}

const plain = (text: string) => text.replace(/[\x00-\x1f\x7f]/g, " ");

export default function (pi: ExtensionAPI, loadWidthTools: () => Promise<WidthTools> = () => import("@earendil-works/pi-tui"),
    loadCheckpointSchema = checkpointSchema, nowMs = () => performance.now()) {
  const cacheRoot = quotaRoot();
  const checkpointDir = join(cacheRoot, "agy-handoffs");
  const checkpointFile = (ctx: ExtensionContext) => {
    const session = createHash("sha256").update(ctx.sessionManager.getSessionId()).digest("hex").slice(0, 24);
    return join(checkpointDir, `${session}.md`);
  };
  const cacheFile = (provider: Provider) => join(cacheRoot, `quota-${provider}.json`);
  const snapshots: Record<Provider, Snapshot> = { chatgpt: {}, agy: {} };
  const pending: Partial<Record<Provider, Promise<void>>> = {};
  const shutdown = new AbortController();
  let timer: ReturnType<typeof setTimeout> | undefined;
  let nextAgy = 0;
  let agyQuery: Promise<void> | undefined;
  let agyProblem = "";
  let working = false;
  let promptStart: { offset: number; startedAt: number; before?: Quota; after?: Quota } | undefined;
  let widthTools: WidthTools | undefined;
  pi.registerEntryRenderer?.<PromptUsage>(usageEntry, (entry, _options, theme) => ({
    render(width) {
      const data = entry.data;
      if (!widthTools || !data || ![data.input, data.output, data.usd].every(Number.isFinite)) return [];
      return [widthTools.truncateToWidth(theme.fg("dim", ` ${promptUsageLine(data)}`), width)];
    },
    invalidate() {},
  }));
  let handedOff = false;
  let lastQuotaWarning = "";
  let localQuotaApproval: Promise<boolean> | undefined;
  let firstDelta: number | undefined;
  let lastDelta: number | undefined;
  let streamedMs = 0;
  let streamedTokens = 0;
  const resetStream = () => { firstDelta = lastDelta = undefined; };
  let refreshTitle = () => {};
  let redrawFooter = () => {};
  const setWorking = (active: boolean) => {
    if (working === active) return;
    working = active;
    refreshTitle();
  };
  const agyEnabled = () => process.env.PI_NO_AGY_USAGE !== "1" && process.env.PI_OFFLINE !== "1";

  const save = (provider: Provider, update: Snapshot) => {
    const file = cacheFile(provider);
    pending[provider] = (pending[provider] ?? Promise.resolve()).then(async () => {
      const current = await readCache(file, Date.now());
      merge(current, update);
      const tmp = `${file}.${randomUUID()}.tmp`;
      try {
        await writeFile(tmp, JSON.stringify(current) + "\n", { mode: 0o600, flag: "wx" });
        await rename(tmp, file);
      } catch { await unlink(tmp).catch(() => {}); }
    });
  };

  const values = (provider: Provider, now: number) => windows.flatMap((window) => {
    const value = snapshots[provider][window];
    return value && now - value.observedAt <= maxAge ? [[window, value] as const] : [];
  });

  const quotaBadges = (ctx: ExtensionContext, theme: ExtensionContext["ui"]["theme"], now: number) =>
    providers.flatMap((provider) => {
      const entries = values(provider, now);
      if (!entries.length) {
        return provider === "chatgpt" && ctx.model?.provider === chatgptProvider
          ? [theme.fg("dim", "ChatGPT: after first reply")] : [];
      }
      const label = provider === "chatgpt" ? "ChatGPT" : "AGY";
      const stats = entries.map(([window, value]) => {
        const color = value.remaining <= 10 && (value.resetAt === undefined || value.resetAt > now) ? "warning" : "dim";
        const stale = now - value.observedAt > agyInterval ? "~" : "";
        return theme.fg(color, stale + quotaText(window, value, now));
      });
      return [`${theme.fg("accent", label)} ${stats.join(" ")}`];
    });

  const installFooter = async (ctx: ExtensionContext) => {
    const widths = await loadWidthTools();
    if (shutdown.signal.aborted) return;
    widthTools = widths;
    ctx.ui.setFooter((tui, theme, data) => {
      // Pi also writes the title directly after binding the UI and on /name.
      const terminal = tui.terminal;
      const setTitle = terminal.setTitle;
      const folder = (basename(ctx.cwd) || ctx.cwd).replace(/[\p{Cc}\p{Cf}]/gu, "");
      const setWorkspaceTitle = () => setTitle.call(terminal, `${working ? "Π" : "π"}(${folder})`);
      terminal.setTitle = refreshTitle = setWorkspaceTitle;
      setWorkspaceTitle();
      redrawFooter = () => tui.requestRender();
      const unsubscribe = data.onBranchChange(redrawFooter);
      let lastLeaf: string | null | undefined;
      let lastModel: ExtensionContext["model"];
      let usageItems: string[] = [];
      return {
        invalidate() { lastLeaf = undefined; },
        dispose() {
          if (terminal.setTitle === setWorkspaceTitle) terminal.setTitle = setTitle;
          refreshTitle = () => {};
          unsubscribe();
          redrawFooter = () => {};
        },
        render(width) {
          if (width < 1 || shutdown.signal.aborted) return [];
          const session = ctx.sessionManager;
          const model = ctx.model;
          const leaf = session.getLeafId();
          if (lastLeaf !== leaf || lastModel !== model) {
            lastLeaf = leaf;
            lastModel = model;
            let input = 0, output = 0, cost = 0;
            for (const entry of session.getEntries()) {
              const usage = entryUsage(entry);
              if (!usage) continue;
              input += usage.input;
              output += usage.output;
              cost += usage.cost.total;
            }
            const context = ctx.getContextUsage();
            const used = context?.percent;
            const limit = context?.contextWindow ?? model?.contextWindow;
            const contextText = limit ? `Ctx ${used == null ? "?" : `${used.toFixed(1)}%`} of ${shortenNumber(limit)}` : "";
            const tokens = [input ? `In ${shortenNumber(input)}` : "", output ? `Out ${shortenNumber(output)}` : ""]
              .filter(Boolean).join(" · ");
            usageItems = [contextText && theme.fg((used ?? 0) > 90 ? "error" : (used ?? 0) > 70 ? "warning" : "dim", contextText),
              tokens, cost ? `$${cost.toFixed(3)}` : ""].filter(Boolean);
          }

          const fromHome = relative(homedir(), ctx.cwd);
          const cwd = isAbsolute(fromHome) || fromHome === ".." || fromHome.startsWith(`..${sep}`)
            ? ctx.cwd : (fromHome ? `~${sep}${fromHome}` : "~");
          const branch = data.getGitBranch();
          const name = session.getSessionName();
          const cwdLine = plain(`${cwd}${branch ? ` (${branch})` : ""}${name ? ` • ${name}` : ""}`);
          const effort = model?.reasoning ? ` • ${ctx.thinkingLevel ?? "off"}` : "";
          const modelItems = [theme.fg("dim", plain((model?.id ?? "no-model") + effort))];
          if (streamedMs > 0) modelItems.push(theme.fg("dim", `${(1000 * streamedTokens / streamedMs).toFixed(1)} TPS avg`));
          const rows = footerRows(width, theme.fg("dim", cwdLine), usageItems, modelItems, quotaBadges(ctx, theme, Date.now()), widths);
          const statuses = [...data.getExtensionStatuses().entries()].sort(([a], [b]) => a.localeCompare(b))
            .map(([, text]) => text.replace(/[\r\n\t]/g, " ").trim()).filter(Boolean).join(" ");
          const low = usesCodexSafeguard(ctx) ? lowCodexWindows(snapshots.chatgpt, Date.now()) : [];
          const warning = low.length ? theme.fg("warning", `Low Codex: ${low.join(" · ")} · AGY for larger tasks`) : "";
          return [...rows, ...(warning ? [widths.truncateToWidth(warning, width)] : []),
            ...(statuses ? [widths.truncateToWidth(statuses, width)] : [])];
        },
      };
    });
  };

  const update = (provider: Provider, snapshot: Snapshot) => {
    if (!Object.keys(snapshot).length || shutdown.signal.aborted) return;
    if (provider === "chatgpt" && snapshot["5h"] && promptStart) promptStart.after = snapshot["5h"];
    merge(snapshots[provider], snapshot);
    redrawFooter();
    save(provider, snapshot);
  };

  const fetchAgy = (force = false): Promise<void> => {
    if (agyQuery) return agyQuery;
    if (!agyEnabled() || shutdown.signal.aborted || (!force && Date.now() < nextAgy)) return Promise.resolve();
    nextAgy = Date.now() + agyInterval;
    agyQuery = (async () => {
      try {
        // AGY usage is an account query, not a prompt or a workspace handoff.
        const result = await pi.exec("agy", ["usage", "--json"], {
          cwd: homedir(), timeout: 15_000, maxBuffer: 128 * 1024, signal: shutdown.signal,
        });
        const snapshot = result.code === 0 && !result.truncated ? agyGemini(result.stdout, Date.now()) : {};
        agyProblem = Object.keys(snapshot).length ? "" : "AGY usage unavailable; check `agy usage`.";
        update("agy", snapshot);
      } catch { agyProblem = "AGY usage unavailable; check `agy usage`."; }
    })().finally(() => { agyQuery = undefined; });
    return agyQuery;
  };

  pi.on("session_start", async (_event, ctx) => {
    if (ctx.mode !== "tui") return;
    await Promise.all(providers.map(async (provider) => merge(snapshots[provider], await readCache(cacheFile(provider), Date.now()))));
    const cachedAgy = windows.map((window) => snapshots.agy[window]);
    if (cachedAgy.every((value) => value && (value.resetAt === undefined || value.resetAt > Date.now()))) {
      nextAgy = Math.min(...cachedAgy.map((value) => value?.observedAt ?? 0)) + agyInterval;
    }
    await installFooter(ctx);
    void fetchAgy();
    const tick = () => {
      if (shutdown.signal.aborted) return;
      redrawFooter();
      void fetchAgy();
      timer = setTimeout(tick, 15_000);
      timer.unref();
    };
    timer = setTimeout(tick, 15_000);
    timer.unref();
  });
  const refreshCodex = async () => {
    const now = Date.now();
    const cached = await readCache(cacheFile("chatgpt"), now);
    for (const window of windows) {
      if ((cached[window]?.observedAt ?? 0) > (snapshots.chatgpt[window]?.observedAt ?? 0)) {
        snapshots.chatgpt[window] = cached[window];
      }
    }
    return now;
  };
  let checkpointRegistered = false;
  const registerCheckpoint = async () => {
    if (checkpointRegistered) return;
    const parameters = await loadCheckpointSchema();
    pi.registerTool({
      name: checkpointTool,
      label: "AGY handoff checkpoint",
      description: "Save a concise local handoff note for this Pi session. Does not send it to AGY.",
      defaultActive: false,
      parameters,
      async execute(_id, { summary }, signal, _update, ctx) {
        const text = summary.trim();
        if (!text || Buffer.byteLength(text, "utf8") > checkpointLimit) throw new Error("Checkpoint must be 1–4000 bytes.");
        if (!usesCodexSafeguard(ctx) || !weeklyHandoffDue(snapshots.chatgpt, await refreshCodex())) {
          throw new Error(`Weekly Codex quota must be at or below ${handoffThreshold}% to save a checkpoint.`);
        }
        signal?.throwIfAborted();
        await mkdir(checkpointDir, { mode: 0o700, recursive: true });
        const directory = await lstat(checkpointDir);
        if (!directory.isDirectory() || directory.mode & 0o077) throw new Error("Checkpoint directory is not private.");
        const file = checkpointFile(ctx);
        const tmp = `${file}.${randomUUID()}.tmp`;
        try {
          const header = `# AGY handoff\n\nWorkspace: ${plain(ctx.cwd)}\nUpdated: ${new Date().toISOString()}\n\n`;
          await writeFile(tmp, header + text + "\n", { mode: 0o600, flag: "wx" });
          signal?.throwIfAborted();
          await rename(tmp, file);
        } finally { await unlink(tmp).catch(() => {}); }
        return { content: [{ type: "text", text: "Private checkpoint saved. Use /agy-handoff to find it." }], details: {} };
      },
    });
    checkpointRegistered = true;
  };
  pi.on("before_agent_start", async ({ systemPromptOptions }, ctx) => {
    handedOff = false;
    localQuotaApproval = undefined;
    const startedAt = nowMs();
    const observeCodex = ctx.mode === "tui" && ctx.model?.provider === chatgptProvider;
    const now = observeCodex ? await refreshCodex() : undefined;
    if (ctx.mode === "tui" && !promptStart) {
      const entries = ctx.sessionManager?.getEntries?.();
      const before = now !== undefined ? currentQuota(snapshots.chatgpt, "5h", now) : undefined;
      if (entries) promptStart = { offset: entries.length, startedAt,
        before: before && now !== undefined && now - before.observedAt <= 15 * minute ? before : undefined };
    }
    const tools = systemPromptOptions.selectedTools;
    const addRule = (rule: string) => {
      const rules = systemPromptOptions.promptGuidelines ??= [];
      if (!rules.includes(rule)) rules.push(rule);
    };
    if (now !== undefined && usesCodexSafeguard(ctx) && weeklyHandoffDue(snapshots.chatgpt, now)) {
      await registerCheckpoint();
      if (!tools.includes(checkpointTool)) tools.push(checkpointTool);
      addRule(checkpointGuidance);
    } else if (tools.includes(checkpointTool)) {
      systemPromptOptions.selectedTools = tools.filter((tool) => tool !== checkpointTool);
    }
  });
  const currentLow = async () => {
    const now = await refreshCodex();
    return {
      low: lowCodexWindows(snapshots.chatgpt, now),
      agyFirst: (currentQuota(snapshots.chatgpt, "5h", now)?.remaining ?? 100) < shortAgyFirstThreshold,
      confirmLocal: (currentQuota(snapshots.chatgpt, "wk", now)?.remaining ?? 100) < weeklyConfirmationThreshold,
    };
  };
  pi.on("context_with_system", async ({ messages }, ctx) => {
    const [head] = messages;
    if (!usesCodexSafeguard(ctx) || handedOff || head?.role !== "system") return;
    const { low, agyFirst, confirmLocal } = await currentLow();
    const tier = low.map((reading) => reading.split(" ")[0]).join("+") + (confirmLocal ? ":confirm" : agyFirst ? ":first" : "");
    if (tier !== lastQuotaWarning) {
      lastQuotaWarning = tier;
      if (low.length) ctx.ui.notify?.(`Low Codex quota: ${low.join(", ")} remaining. ${confirmLocal ? "Local work may require confirmation." : "Large tasks go to AGY; local tools won’t prompt."}`, "warning");
    }
    if (!low.length) return;
    const guidance = pi.getActiveTools().includes(agyDelegate) ? (agyFirst ? agyFirstGuidance : lowCodexGuidance)
      : `Antigravity delegation is unavailable. For ${agyFirst ? "any work requiring tools or investigation" : "substantial work"}, tell the user and suggest enabling the AGY bridge or switching models instead of spending the remaining Codex quota.`;
    const note = `Low Codex quota (${low.join(", ")} remaining). ${guidance}`;
    // Append a trailing system update rather than mutating messages[0], so volatile quota readings never invalidate the prompt prefix cache.
    return { messages: [...messages, { role: "system" as const, content: note, timestamp: Date.now() }] };
  });
  pi.on("tool_call", async ({ toolName }, ctx) => {
    if (!usesCodexSafeguard(ctx) || handedOff || pi.getFlag("supervised") || toolName === checkpointTool ||
        toolName.startsWith("mcp__agy_partner__")) return;
    const { low, agyFirst, confirmLocal } = await currentLow();
    if (!confirmLocal) return;
    localQuotaApproval ??= ctx.hasUI
      ? ctx.ui.confirm(agyFirst ? "Skip AGY and use the remaining Codex quota for local tools?" : "Spend Codex quota on local tools for this prompt?",
        `Remaining: ${low.join(", ")}. Decline to keep local tools blocked and prefer AGY.`, { signal: ctx.signal })
      : Promise.resolve(false);
    if (!(await localQuotaApproval)) {
      return { block: true, reason: `Local tools declined while Codex quota is low. Use ${agyDelegate} if available and appropriate, or stop and report the limit. Do not retry local tools.` };
    }
  });
  pi.on("tool_execution_end", ({ toolName, isError, durationMs }) => {
    if (toolName === agyDelegate && !isError && durationMs !== undefined) handedOff = true;
  });
  pi.on("after_provider_response", ({ headers }, ctx) => {
    if (ctx.mode === "tui" && ctx.model?.provider === chatgptProvider) update("chatgpt", chatgptHeaders(headers, Date.now()));
  });
  pi.on("provider_stream_event", ({ provider, data }, ctx) => {
    if (ctx.mode === "tui" && provider === chatgptProvider) update("chatgpt", chatgptEvent(data, Date.now()));
  });
  pi.on("message_start", ({ message }) => {
    if (message.role === "assistant") resetStream();
  });
  pi.on("message_update", ({ assistantMessageEvent: event }, ctx) => {
    if (ctx.mode !== "tui" || (event.type !== "text_delta" && event.type !== "thinking_delta" && event.type !== "toolcall_delta") || !event.delta) return;
    lastDelta = nowMs();
    firstDelta ??= lastDelta;
  });
  pi.on("message_end", ({ message }, ctx) => {
    if (ctx.mode !== "tui" || message.role !== "assistant") return;
    const elapsed = lastDelta === undefined || firstDelta === undefined ? 0 : lastDelta - firstDelta;
    resetStream();
    // Ignore buffered, near-instant bursts. Usage is provider-reported, not the number of deltas.
    if (elapsed < 100 || (message.stopReason !== "stop" && message.stopReason !== "toolUse" && message.stopReason !== "length")) return;
    const tokens = message.usage.output;
    if (!Number.isFinite(tokens) || tokens <= 0) return;
    streamedMs += elapsed;
    streamedTokens += tokens;
    redrawFooter();
  });
  pi.on("agent_start", () => setWorking(true));
  pi.on("agent_settled", (_event, ctx) => {
    resetStream();
    setWorking(false);
    const start = promptStart;
    promptStart = undefined;
    if (!start || ctx.mode !== "tui") return;
    const usage = promptUsage(ctx.sessionManager.getEntries().slice(start.offset), start.before, start.after);
    if (usage) pi.appendEntry(usageEntry, { ...usage, elapsedMs: nowMs() - start.startedAt });
  });
  pi.on("model_select", () => redrawFooter());
  pi.on("thinking_level_select", () => redrawFooter());
  pi.on("session_shutdown", async () => {
    shutdown.abort();
    clearTimeout(timer);
    await Promise.all(Object.values(pending));
  });

  pi.registerCommand("agy-handoff", {
    description: "Find this session's private AGY checkpoint without spending model quota",
    handler: async (_args, ctx) => {
      const file = checkpointFile(ctx);
      const exists = await lstat(file).then((stat) => stat.isFile() && !(stat.mode & 0o077)).catch(() => false);
      ctx.ui.notify(exists
        ? `Run agy in this workspace and ask it to continue from:\n${plain(file)}`
        : "No private AGY checkpoint for this session yet.", "info");
    },
  });

  pi.registerCommand("quota", {
    description: "Refresh AGY Gemini usage and show last reported quota and reset times",
    handler: async (_args, ctx) => {
      if (ctx.mode !== "tui") return;
      await fetchAgy(true);
      const now = Date.now();
      const details = providers.flatMap((provider) => {
        const entries = values(provider, now);
        const name = provider === "chatgpt" ? "ChatGPT" : "AGY Gemini";
        return entries.length
          ? entries.map(([window, value]) => `${name} ${quotaText(window, value, now)}${value.resetAt === undefined ? "" : ` (${new Date(value.resetAt).toLocaleString()})`}`)
          : [`${name}: ${provider === "chatgpt" ? "waiting for quota metadata in a reply" : "no quota snapshot"}`];
      });
      if (agyProblem) details.push(agyProblem);
      ctx.ui.notify(details.join("\n"), "info");
    },
  });
}
