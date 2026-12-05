import { spawn, type ChildProcess } from "node:child_process";
import type { ExtensionAPI } from "@earendil-works/pi-coding-agent";

const readOnly = new Set(["read", "grep", "find", "ls"]);

export default function (pi: ExtensionAPI) {
  let inhibitor: ChildProcess | undefined;
  let warned = false;
  const release = () => {
    inhibitor?.stdin?.end();
    inhibitor = undefined;
  };

  pi.registerFlag("supervised", { type: "boolean", default: false,
    description: "Confirm model tool calls other than built-in file inspection (not a sandbox)" });

  pi.on("tool_call", async (event, ctx) => {
    const agy = event.toolName.startsWith("mcp__agy_partner__");
    if (!agy) {
      if (!pi.getFlag("supervised")) return;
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
  pi.on("session_shutdown", release);
}
