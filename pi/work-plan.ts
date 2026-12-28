import type { ExtensionAPI, ExtensionContext, Theme } from "@earendil-works/pi-coding-agent";

const states = ["pending", "in_progress", "completed", "blocked"] as const;
type Status = typeof states[number];
type Step = { step: string; status: Status };
type Plan = Step[];
type Truncate = typeof import("@earendil-works/pi-tui").truncateToWidth;
const key = "workstation-work-plan";
const scopeGuidance = "A new user instruction arrived during this run. Recheck the scope before continuing. If it materially changes multi-step work, use update_plan with the next real tool calls to revise obsolete steps and preserve verified work that still applies. If there is no plan, create one only for substantial work. For minor corrections that do not change the steps, leave the plan alone.";

const markers = {
  pending: ["○", "dim"], in_progress: ["›", "accent"], completed: ["✓", "success"], blocked: ["!", "warning"],
} as const;

export function renderPlan(plan: Plan, width: number, compact: boolean, settled: boolean,
    theme: Pick<Theme, "fg" | "bold">, clip: Truncate, reviewing = false): string[] {
  if (!plan.length || width < 1) return [];
  const done = plan.filter(({ status }) => status === "completed").length;
  const active = plan.find(({ status }) => status === "blocked" || status === "in_progress");
  const phase = reviewing ? " · Reviewing scope" : done === plan.length ? " · Complete" : settled ? " · Paused" : "";
  const header = ` ${theme.bold("Plan")} ${theme.fg("muted", `${done}/${plan.length}${phase}`)}`;
  const item = ({ step, status }: Step) => {
    const [glyph, color] = markers[status];
    return `${theme.fg(color, glyph)} ${theme.fg(status === "completed" ? "muted" : "text", step)}`;
  };
  return (compact ? [header + (active && !reviewing ? ` · ${item(active)}` : "")] : [header, ...plan.map((s) => ` ${item(s)}`)])
    .map((line) => clip(line, width));
}

export default async function workPlan(pi: ExtensionAPI) {
  const [{ Type }, { truncateToWidth }] = await Promise.all([import("typebox"), import("@earendil-works/pi-tui")]);
  let plan: Plan = [];
  let settled = false;
  let reviewing = false;
  let input: "idle" | "initial" | "running" = "idle";
  let expanded: boolean | undefined;
  let redraw: (() => void) | undefined;
  let rows = () => 0;
  const isExpanded = () => expanded ?? (!settled && rows() > 26);
  const update = (ctx: ExtensionContext) => {
    if (ctx.mode !== "tui") return;
    if (!plan.length) {
      ctx.ui.setWidget(key, undefined);
      redraw = undefined;
    } else if (redraw) redraw();
    else ctx.ui.setWidget(key, (tui, theme) => {
      redraw = () => tui.requestRender();
      rows = () => tui.terminal.rows;
      return {
        render: (width) => renderPlan(plan, width, !isExpanded(), settled, theme, truncateToWidth, reviewing),
        invalidate() {},
        dispose: () => { redraw = undefined; },
      };
    }, { placement: "aboveEditor" });
  };

  pi.registerTool({
    name: "update_plan",
    label: "Update plan",
    description: "Show or update a short ordered checklist in the interactive UI. This only updates progress; it does not run the plan or perform work.",
    promptGuidelines: ["In interactive Pi, for substantial multi-step work, use update_plan early with 2–5 concrete steps. Always batch update_plan in parallel with your real tool calls—never spend a solo turn just updating the plan. Do not delay a required AGY handoff. Mark the current step in_progress and update when the active step changes or work stops. Only mark verified work completed. Skip plans for simple questions and routine single-step tasks."],
    parameters: Type.Object({ plan: Type.Array(Type.Object({
      step: Type.String({ minLength: 1, maxLength: 120 }),
      status: Type.Union(states.map((status) => Type.Literal(status))),
    }), { minItems: 2, maxItems: 5 }) }),
    executionMode: "parallel",
    renderShell: "self",
    renderCall: () => ({ render: () => [], invalidate() {} }),
    renderResult: (_result, _options, theme, ctx) => ({
      render: (width) => ctx.isError ? [truncateToWidth(theme.fg("warning", "Could not update plan"), width)] : [],
      invalidate() {},
    }),
    async execute(_id, { plan: next }, _signal, _onUpdate, ctx) {
      const clean = next.map(({ step, status }) => ({ step: step.replace(/[\p{Cc}\p{Cf}]/gu, " ").trim(), status }));
      if (clean.some(({ step }) => !step) || clean.filter(({ status }) => status === "in_progress").length > 1) {
        throw new Error("Use nonempty steps and at most one in-progress step.");
      }
      if (ctx.mode === "tui") {
        plan = clean;
        settled = false;
        reviewing = false;
        update(ctx);
      }
      return { content: [{ type: "text", text: "Plan updated." }], details: {} };
    },
  });
  pi.on("before_agent_start", ({ messageType }, ctx) => {
    input = messageType === "user" ? "initial" : "running";
    reviewing = false;
    if (messageType !== "user" || !plan.length) return;
    plan = [];
    expanded = undefined;
    update(ctx);
  });
  pi.on("message_start", ({ message }, ctx) => {
    if (ctx.mode !== "tui" || message.role !== "user" || input === "idle") return;
    if (input === "initial") { input = "running"; return; }
    // Work from delivered input, not the queue: the user may edit or cancel a queued steer.
    if (reviewing || !pi.getActiveTools().includes("update_plan")) return;
    reviewing = true;
    if (plan.length) update(ctx);
  });
  pi.on("context_with_system", ({ messages }, ctx) => {
    if (!reviewing || ctx.mode !== "tui" || messages[0]?.role !== "system") return;
    // Scope this reminder to the next response; keep the user's text and cached prefix intact.
    return { messages: [...messages, { role: "system", content: scopeGuidance, timestamp: Date.now() }] };
  });
  pi.on("turn_end", ({ outcome }, ctx) => {
    if (!reviewing || outcome !== "completed") return;
    reviewing = false;
    if (plan.length) update(ctx);
  });
  pi.on("agent_settled", (_event, ctx) => {
    input = "idle";
    reviewing = false;
    settled = true;
    expanded = undefined;
    if (plan.length) update(ctx);
  });
  pi.registerCommand("steps", {
    description: "Expand or collapse the current work plan",
    handler: (_args, ctx) => {
      if (!plan.length) { ctx.ui.notify("No work plan yet.", "info"); return; }
      expanded = !isExpanded();
      update(ctx);
    },
  });
}
