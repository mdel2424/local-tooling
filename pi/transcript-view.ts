import { SkillInvocationMessageComponent, UserMessageComponent } from "@earendil-works/pi-coding-agent";
import type { ExtensionAPI, Theme } from "@earendil-works/pi-coding-agent";
import { Container, ScrollView, Text, VStack, isViewportTUI, stripTerminalSequences, truncateToWidth } from "@earendil-works/pi-tui";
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

type Prompt = { row: number; text: string; component: Component };
type PromptJump = { index: number; component: Component; top: number; height: number };
type FlatChildLines = { children: readonly Component[]; parts: readonly (readonly string[])[]; lines: readonly string[] };
type IndexedChildLines = {
  children: readonly Component[];
  entries: readonly ({ kind: "lines"; lines: readonly string[] } | { kind: "nested"; childLines: IndexedChildLines })[];
  height: number;
  joinLines(): readonly string[];
};

function collectIndexedPrompts(layout: IndexedChildLines, row: number, prompts: Prompt[]) {
  if (!Array.isArray(layout.children) || !Array.isArray(layout.entries) ||
      layout.children.length !== layout.entries.length) return;
  for (const [i, child] of layout.children.entries()) {
    const part = layout.entries[i];
    if (part?.kind === "nested" && Number.isSafeInteger(part.childLines?.height)) {
      collectIndexedPrompts(part.childLines, row, prompts);
      row += part.childLines.height;
    } else if (part?.kind === "lines" && Array.isArray(part.lines)) {
      collectPrompts(child, part.lines, row, prompts);
      row += part.lines.length;
    } else {
      return;
    }
  }
}

function collectPrompts(component: Component, lines: readonly string[], row: number, prompts: Prompt[]) {
  if (component instanceof UserMessageComponent || component instanceof SkillInvocationMessageComponent) {
    const text = oneLine(lines.slice(0, 6).join(" "));
    if (text) prompts.push({ row, text, component });
    return;
  }
  // Only walk plain containers whose cached line ranges match the rendered transcript.
  if (component.constructor !== Container) return;
  const layout = (component as Component & { childLines?: FlatChildLines | IndexedChildLines }).childLines;
  if (!layout) return;
  if ("entries" in layout) {
    // Pi 1.12 keeps nested line ranges lazy. Match the root snapshot, then walk only the cached ranges.
    if (typeof layout.joinLines === "function" && layout.joinLines() === lines) collectIndexedPrompts(layout, row, prompts);
    return;
  }
  if (layout.lines !== lines || !Array.isArray(layout.children) || !Array.isArray(layout.parts) ||
      layout.children.length !== layout.parts.length) return;
  for (const [i, child] of layout.children.entries()) {
    const part = layout.parts[i];
    if (!Array.isArray(part)) return;
    collectPrompts(child, part, row, prompts);
    row += part.length;
  }
}

function promptIndexAt(prompts: Prompt[], row: number): number {
  let low = 0, high = prompts.length;
  while (low < high) {
    const mid = (low + high) >>> 1;
    if (prompts[mid].row <= row) low = mid + 1;
    else high = mid;
  }
  return low - 1;
}

function pinPrompt(tui: TUI, theme: Theme): () => void {
  if (!isViewportTUI(tui)) return () => {};
  const mounted = tui as typeof tui & {
    layoutRoot?: Component;
    scrollToPrompt?: (direction: -1 | 1) => void;
  };
  const root = mounted.layoutRoot;
  if (!(root instanceof VStack)) return () => {};
  const viewport = root.children.find((child) => child instanceof ScrollView && child.primary);
  if (!(viewport instanceof ScrollView) || viewport.children.length !== 1 ||
      typeof viewport.updateLayout !== "function" || typeof mounted.scrollToPrompt !== "function") return () => {};
  const document = viewport.children[0];
  const render = document.render;
  const update = viewport.updateLayout;
  const nativeJump = mounted.scrollToPrompt;
  let lastLines: readonly string[] | undefined;
  let prompts: Prompt[] = [];
  let clampedJump: PromptJump | undefined;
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
  const currentPrompt = () => {
    const top = viewport.scrollTop;
    const height = viewport.viewportHeight;
    if (clampedJump && !viewport.isFollowingEnd && clampedJump.top === top && clampedJump.height === height) {
      const prompt = prompts[clampedJump.index];
      if (prompt?.component === clampedJump.component && prompt.row >= top && prompt.row < top + height) {
        return clampedJump.index;
      }
    }
    clampedJump = undefined;
    return promptIndexAt(prompts, viewport.isFollowingEnd ? Infinity : top);
  };
  const jump = (direction: -1 | 1) => {
    if (!prompts.length || mounted.layoutRoot !== layout) return nativeJump?.call(tui, direction);
    const target = currentPrompt() + direction;
    const prompt = prompts[target];
    if (!prompt) {
      if (direction === 1) {
        clampedJump = undefined;
        viewport.scrollToEnd();
        tui.requestRender();
      }
      return;
    }
    // The last prompt is still a navigation stop; the following Page Down returns to live output.
    viewport.scrollTo(prompt.row, { disableFollow: true });
    clampedJump = !viewport.isFollowingEnd && viewport.scrollTop < prompt.row
      ? { index: target, component: prompt.component, top: viewport.scrollTop, height: viewport.viewportHeight }
      : undefined;
    tui.requestRender();
  };
  const sync = (...args: Parameters<ScrollView["updateLayout"]>) => {
    update.call(viewport, ...args);
    const prompt = prompts[currentPrompt()];
    const next = prompt?.text ?? "";
    // Pin only after the prompt's first line has scrolled out of view.
    const visible = !!prompt && prompt.row < viewport.scrollTop;
    if (next === label && visible === headerVisible) return;
    label = next;
    headerVisible = visible;
    // A scroll-only frame can reuse the old header; redraw only when its prompt changes.
    tui.requestRender();
  };
  const header: Component = {
    render(width) {
      if (!label) return [""];
      const rail = theme.fg("accent", "│");
      const prompt = theme.fg("userMessageText", ` You: ${label}`);
      return [theme.bg("userMessageBg", truncateToWidth(rail + prompt, width, "…", true))];
    },
    invalidate() {},
  };
  const layout = new VStack([
    { component: header, basis: 1, shrink: 0, visible: ({ height }) => height >= 8 && headerVisible },
    { component: root, basis: 0, grow: 1, shrink: 1, minSize: 1 },
  ]);
  document.render = index;
  viewport.updateLayout = sync;
  // Keep Pi's key routing intact so overlays and selectors retain their Page Up/Down keys.
  if (typeof nativeJump === "function") mounted.scrollToPrompt = jump;
  tui.setLayoutRoot(layout);
  return () => {
    if (mounted.scrollToPrompt === jump) mounted.scrollToPrompt = nativeJump;
    if (document.render === index) document.render = render;
    if (viewport.updateLayout === sync) viewport.updateLayout = update;
    if (mounted.layoutRoot === layout) tui.setLayoutRoot(root);
  };
}

export default function (pi: ExtensionAPI) {
  let expandEdits = false;
  let redraw: (() => void) | undefined;
  pi.registerShortcut("ctrl+t", {
    description: "Toggle edit panels",
    handler: () => {
      expandEdits = !expandEdits;
      redraw?.();
    },
  });
  pi.registerToolRenderer((name, next) => {
    const native = next();
    const edit = name === "edit" || name === "write" || name === "apply_patch";
    if (native?.renderShell === "self" && !edit) return native;
    return {
      renderShell: "self",
      renderCall(args, theme, ctx) {
        const expanded = ctx.expanded || (edit && expandEdits);
        if (expanded && native?.renderCall) {
          const lastComponent = ctx.lastComponent instanceof ToolRow ? undefined : ctx.lastComponent;
          return native.renderCall(args, theme, { ...ctx, expanded, lastComponent });
        }
        const detail = toolDetail(args);
        const title = theme.fg(ctx.isError ? "error" : "toolTitle", ctx.isError ? `${name} (failed)` : name);
        return new ToolRow(` ${theme.fg("borderMuted", "│")} ${title}${detail ? `  ${theme.fg("dim", detail)}` : ""}`);
      },
      renderResult(result, options, theme, ctx) {
        const expanded = options.expanded || (edit && expandEdits);
        if (!expanded) return empty;
        if (native?.renderResult) {
          const lastComponent = ctx.lastComponent === empty ? undefined : ctx.lastComponent;
          return native.renderResult(result, { ...options, expanded }, theme, { ...ctx, expanded, lastComponent });
        }
        const text = result.content.flatMap((part) => part.type === "text" ? [part.text] : []).join("\n");
        return new Text(stripTerminalSequences(text), 1, 0);
      },
    };
  });
  pi.on("session_start", (_event, ctx) => {
    if (ctx.mode !== "tui") return;
    expandEdits = false;
    ctx.ui.setWidget("workstation-pinned-prompt", (tui, theme) => {
      const unpin = pinPrompt(tui, theme);
      redraw = () => { tui.invalidate(); tui.requestRender(); };
      return { ...empty, dispose: () => { redraw = undefined; unpin(); } };
    });
  });
}
