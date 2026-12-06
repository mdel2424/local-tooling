import { SkillInvocationMessageComponent, UserMessageComponent } from "@earendil-works/pi-coding-agent";
import type { ExtensionAPI, Theme } from "@earendil-works/pi-coding-agent";
import { Container, ScrollView, Text, VStack, isViewportTUI, mixColors, stripTerminalSequences, truncateToWidth } from "@earendil-works/pi-tui";
import type { Component, TUI } from "@earendil-works/pi-tui";

const empty: Component = { render: () => [], invalidate() {} };
const oneLine = (text: string) => stripTerminalSequences(text.slice(0, 2048))
  .replace(/\s+/gu, " ").replace(/[\p{Cc}\p{Cf}\p{Cs}]/gu, "").trim();

class ToolRow implements Component {
  constructor(private readonly text: string) {}
  render(width: number) { return [truncateToWidth(this.text, width)]; }
  invalidate() {}
}

function toolDetail(args: unknown): string {
  if (args === null || typeof args !== "object") return "";
  const values = args as Record<string, unknown>;
  for (const key of ["command", "path", "file_path", "pattern", "query", "url", "objective", "question"]) {
    const value = values[key];
    if (typeof value === "string" && value.trim()) return oneLine(value);
  }
  return "";
}

type Prompt = { row: number; text: string };
type ChildLines = { children: readonly Component[]; parts: readonly (readonly string[])[]; lines: readonly string[] };

function collectPrompts(component: Component, lines: readonly string[], row: number, prompts: Prompt[]) {
  if (component instanceof UserMessageComponent || component instanceof SkillInvocationMessageComponent) {
    const text = oneLine(lines.slice(0, 6).join(" "));
    if (text) prompts.push({ row, text });
    return;
  }
  // Only walk plain containers whose cached line ranges match the rendered transcript.
  if (component.constructor !== Container) return;
  const layout = (component as Component & { childLines?: ChildLines }).childLines;
  if (layout?.lines !== lines || layout.children.length !== layout.parts.length) return;
  for (const [i, child] of layout.children.entries()) {
    const part = layout.parts[i];
    collectPrompts(child, part, row, prompts);
    row += part.length;
  }
}

function promptAt(prompts: Prompt[], row: number): string {
  let low = 0, high = prompts.length;
  while (low < high) {
    const mid = (low + high) >>> 1;
    if (prompts[mid].row <= row) low = mid + 1;
    else high = mid;
  }
  return prompts[low - 1]?.text ?? "";
}

function pinPrompt(tui: TUI, theme: Theme): () => void {
  if (!isViewportTUI(tui)) return () => {};
  // The fullscreen host exposes a layout setter but no getter for its mounted root.
  const mounted = tui as typeof tui & { layoutRoot?: Component };
  const root = mounted.layoutRoot;
  if (!(root instanceof VStack)) return () => {};
  const viewport = root.children.find((child) => child instanceof ScrollView && child.primary);
  if (!(viewport instanceof ScrollView) || viewport.children.length !== 1) return () => {};
  const document = viewport.children[0];
  const render = document.render;
  const update = viewport.updateLayout;
  let lastLines: readonly string[] | undefined;
  let prompts: Prompt[] = [];
  let label = "";
  let headerVisible = false;

  const index = (width: number) => {
    const lines = render.call(document, width);
    if (lines !== lastLines) {
      lastLines = lines;
      prompts = [];
      collectPrompts(document, lines, 0, prompts);
    }
    return lines;
  };
  const sync = (...args: Parameters<ScrollView["updateLayout"]>) => {
    update.call(viewport, ...args);
    const next = promptAt(prompts, viewport.isFollowingEnd ? Infinity : viewport.scrollTop);
    const visible = prompts.length > 0;
    if (next === label && visible === headerVisible) return;
    label = next;
    headerVisible = visible;
    // A scroll-only frame can reuse the old header; redraw only when its prompt changes.
    tui.requestRender();
  };
  const header: Component = {
    render(width) {
      if (!label) return [""];
      const line = truncateToWidth(` You: ${label}`, width, "…", true);
      const bg = mixColors(theme.colors.userMessageBg, theme.colors.accent, 0.24);
      return [theme.style(line, { fg: "userMessageText", bg })];
    },
    invalidate() {},
  };
  const layout = new VStack([
    { component: header, basis: 1, shrink: 0, visible: ({ height }) => height >= 8 && headerVisible },
    { component: root, basis: 0, grow: 1, shrink: 1, minSize: 1 },
  ]);
  document.render = index;
  viewport.updateLayout = sync;
  tui.setLayoutRoot(layout);
  return () => {
    if (document.render === index) document.render = render;
    if (viewport.updateLayout === sync) viewport.updateLayout = update;
    if (mounted.layoutRoot === layout) tui.setLayoutRoot(root);
  };
}

export default function (pi: ExtensionAPI) {
  pi.registerToolRenderer((name, next) => {
    const native = next();
    return {
      renderShell: "self",
      renderCall(args, theme, ctx) {
        if (ctx.expanded && native?.renderCall) {
          const lastComponent = ctx.lastComponent instanceof ToolRow ? undefined : ctx.lastComponent;
          return native.renderCall(args, theme, { ...ctx, lastComponent });
        }
        const detail = toolDetail(args);
        const title = theme.fg(ctx.isError ? "error" : "toolTitle", ctx.isError ? `${name} (failed)` : name);
        return new ToolRow(` ${title}${detail ? `  ${theme.fg("dim", detail)}` : ""}`);
      },
      renderResult(result, options, theme, ctx) {
        if (!options.expanded) return empty;
        if (native?.renderResult) {
          const lastComponent = ctx.lastComponent === empty ? undefined : ctx.lastComponent;
          return native.renderResult(result, options, theme, { ...ctx, lastComponent });
        }
        const text = result.content.flatMap((part) => part.type === "text" ? [part.text] : []).join("\n");
        return new Text(stripTerminalSequences(text), 1, 0);
      },
    };
  });
  pi.on("session_start", (_event, ctx) => {
    if (ctx.mode === "tui") ctx.ui.setWidget("workstation-pinned-prompt", (tui, theme) => ({
      ...empty,
      dispose: pinPrompt(tui, theme),
    }));
  });
}
