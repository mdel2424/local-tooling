import { spawn, type ChildProcess } from "node:child_process";
import { closeSync, fstatSync, readFileSync, writeFileSync } from "node:fs";
import { realpath } from "node:fs/promises";
import { isAbsolute } from "node:path";
import type { ExtensionAPI, ExtensionContext } from "@earendil-works/pi-coding-agent";
import { agyDelegate, freshLowCodexQuota, usesCodexSafeguard } from "./quota-status.ts";

const readOnly = new Set(["read", "grep", "find", "ls"]);
const agyConsult = "mcp__agy_partner__consult_agy";
const agyGuidance = `When available, use ${agyConsult} by default if a second opinion could materially improve a nontrivial task: collaborate on a stuck diagnosis or a choice between approaches, or challenge a risky design, migration, or proposed fix. One short non-sensitive question; verify the answer yourself. Skip routine tasks and honor requests to work solo. For file-backed reviews or edits, use the agy-partner skill and approval flow.`;

const presumeCwdKey = Symbol.for("local-tooling.presume-cwd-file");
const maxCodexHandoffBytes = 16_384;

async function sameWorkspace(requested: unknown, cwd: string): Promise<boolean> {
  if (typeof requested !== "string" || !isAbsolute(requested)) return false;
  try {
    const [target, workspace] = await Promise.all([realpath(requested), realpath(cwd)]);
    return target === workspace;
  } catch { return false; }
}

function takeCodexHandoff(): string | undefined {
  const value = process.env.PSYNC_CODEX_HANDOFF_FD;
  delete process.env.PSYNC_CODEX_HANDOFF_FD;
  if (!value || !/^\d{1,6}$/.test(value) || Number(value) < 3) return;
  const fd = Number(value);
  try {
    const stat = fstatSync(fd);
    if (!stat.isFile() || stat.uid !== process.getuid?.() || (stat.mode & 0o077) !== 0 ||
        stat.size <= 0 || stat.size > maxCodexHandoffBytes) return;
    const text = readFileSync(fd, "utf8");
    if (!text.trim() || text.includes("\0")) return;
    return text;
  } catch { return; }
  finally { try { closeSync(fd); } catch { /* Already closed. */ } }
}

function hasConversationHistory(ctx: ExtensionContext): boolean {
  const entries = ctx.sessionManager?.getEntries?.();
  return Array.isArray(entries) && entries.some(
    (entry) => entry.type === "message" || entry.type === "compaction" || entry.type === "branch_summary",
  );
}

export default function (pi: ExtensionAPI) {
  let pendingHandoff = takeCodexHandoff();
  let handoffTimer: ReturnType<typeof setTimeout> | undefined;
  let closed = false;
  const clearPendingHandoff = () => {
    pendingHandoff = undefined;
    if (handoffTimer !== undefined) {
      clearTimeout(handoffTimer);
      handoffTimer = undefined;
    }
  };
  const fallbackToEditor = (ctx: ExtensionContext, text: string) => {
    if (closed) return;
    ctx.ui.setEditorText(text);
    ctx.ui.notify?.("Could not submit the Codex handoff automatically; it is ready in the editor.", "warning");
  };
  const submitPendingHandoff = (ctx: ExtensionContext) => {
    const text = pendingHandoff;
    clearPendingHandoff();
    if (closed || !text || ctx.mode !== "tui" || hasConversationHistory(ctx)) return;
    if (ctx.isIdle && !ctx.isIdle()) {
      fallbackToEditor(ctx, text);
      return;
    }
    try {
      void Promise.resolve(pi.sendUserMessage(text, { expandPromptTemplates: false })).catch(() => {
        fallbackToEditor(ctx, text);
      });
    } catch {
      fallbackToEditor(ctx, text);
    }
  };
  if (pendingHandoff) {
    pi.on("session_start", (event, ctx) => {
      if (!pendingHandoff) return;
      if (ctx.mode !== "tui" || (event?.reason !== undefined && event.reason !== "startup") || hasConversationHistory(ctx)) {
        clearPendingHandoff();
        return;
      }
      if (handoffTimer !== undefined) return;
      // Defer to the next turn so synchronous session_start setup settles before the first message submits.
      handoffTimer = setTimeout(() => submitPendingHandoff(ctx), 0);
      handoffTimer.unref?.();
    });
  }
  // Keep the handoff across /resume and /reload, but don't pass it to nested agent processes.
  const runtime = globalThis as typeof globalThis & { [presumeCwdKey]?: string };
  if (process.env.PSYNC_PRESUME_CWD_FILE) {
    runtime[presumeCwdKey] = process.env.PSYNC_PRESUME_CWD_FILE;
    delete process.env.PSYNC_PRESUME_CWD_FILE;
  }
  let inhibitor: ChildProcess | undefined;
  let warned = false;
  const release = () => {
    inhibitor?.stdin?.end();
    inhibitor = undefined;
  };

  pi.registerFlag("supervised", { type: "boolean", default: false,
    description: "Confirm model tool calls other than built-in file inspection (not a sandbox)" });

  pi.on("before_agent_start", ({ systemPromptOptions }) => {
    const rules = systemPromptOptions.promptGuidelines ??= [];
    if (!rules.includes(agyGuidance)) rules.push(agyGuidance);
  });

  pi.on("tool_call", async (event, ctx) => {
    const agy = event.toolName.startsWith("mcp__agy_partner__");
    const supervised = pi.getFlag("supervised");
    if (agy && !supervised && event.toolName === agyConsult) {
      const hints = pi.getAllTools().find((tool) => tool.name === agyConsult)?.annotations;
      if (hints?.readOnlyHint === true && hints.destructiveHint === false) return;
    } else if (!supervised && event.toolName === agyDelegate && ctx.hasUI && usesCodexSafeguard(ctx) &&
        await sameWorkspace(event.input.cwd, ctx.cwd) && await freshLowCodexQuota()) {
      return;
    } else if (!agy) {
      if (!supervised) return;
      const tool = pi.getAllTools().find((item) => item.name === event.toolName);
      if (tool?.sourceInfo?.source === "builtin" && readOnly.has(event.toolName)) return;
    }
    if (!ctx.hasUI) return { block: true, reason: "This tool requires interactive approval." };
    const details = JSON.stringify(event.input, null, 2);
    const preview = details.length > 1000 ? details.slice(0, 1000) + "\n[… more arguments]" : details;
    const title = agy
      ? "Send this request to Antigravity?" + (event.toolName.endsWith("__delegate_to_agy") ? " Delegation can run commands or edit files." : "")
      : "Allow this model tool call?";
    if (!(await ctx.ui.confirm(title, `${event.toolName}\n${preview}`, { signal: ctx.signal }))) {
      return { block: true, reason: "User did not approve this tool call." };
    }
  });

  pi.on("agent_start", (_event, ctx) => {
    if (process.platform !== "linux" || ctx.mode !== "tui" || process.env.PI_NO_IDLE_INHIBIT === "1" || inhibitor) return;
    const child = spawn("systemd-inhibit", ["--what=idle", "--mode=block", "--who=Pi",
      "--why=Agent is working", process.execPath, "-e", "process.stdin.resume()"], { stdio: ["pipe", "ignore", "ignore"] });
    inhibitor = child;
    const failed = () => {
      if (inhibitor !== child) return;
      release();
      if (!warned) {
        warned = true;
        ctx.ui.notify("Could not inhibit idle sleep. Pi will keep working normally.", "warning");
      }
    };
    child.once("error", failed);
    child.once("exit", failed);
    child.stdin?.on("error", failed);
  });
  pi.on("agent_settled", release);
  pi.on("session_shutdown", ({ reason }, ctx) => {
    closed = true;
    release();
    clearPendingHandoff();
    const path = runtime[presumeCwdKey];
    if (!path || reason !== "quit" || ctx.mode !== "tui") return;
    delete runtime[presumeCwdKey];
    if (!isAbsolute(path) || !isAbsolute(ctx.cwd)) return;
    try {
      writeFileSync(path, `${ctx.cwd}\0`, { flag: "wx", mode: 0o600 });
    } catch { /* Missing or already used handoff; don't interfere with Pi's exit. */ }
  });
}
