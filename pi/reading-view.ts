import type { ExtensionAPI, SessionEntry, Theme } from "@earendil-works/pi-coding-agent";
import {
  backgroundAnsi, Container, Markdown, matchesKey, rgbColor, ScrollView, stripTerminalSequences,
  truncateToWidth, visibleWidth, type MarkdownTheme, type TUI, type TuiMouseEvent,
} from "@earendil-works/pi-tui";

const READING_WIDTH = 74; // 66 content cells plus four-cell gutters.
const WIDE_WIDTH = 112;
const PALETTES = {
  dark: { backdrop: 29, paper: 36, text: 210, heading: 227, muted: 164, rule: 107 },
  light: { backdrop: 229, paper: 239, text: 49, heading: 34, muted: 90, rule: 155 },
};

function lastReply(branch: readonly SessionEntry[]): string {
  for (let i = branch.length - 1; i >= 0; i--) {
    const entry = branch[i];
    if (entry.type !== "message" || entry.message.role !== "assistant") continue;
    const text = entry.message.content.map(part => part.type === "text" ? part.text : "").join("");
    const clean = stripTerminalSequences(text).replace(/\r\n?/g, "\n").replace(/[\x00-\x08\x0b-\x1f\x7f-\x9f]/g, "").trimEnd();
    if (clean.trim()) return clean;
  }
  return "";
}

function palette(theme: Theme) {
  const values = PALETTES[theme.appearance];
  const gray = (value: number) => rgbColor(value, value, value);
  const ink = (value: number) => (s: string) => theme.style(s, { fg: gray(value) });
  const text = ink(values.text), heading = ink(values.heading), muted = ink(values.muted), rule = ink(values.rule);
  const markdown: MarkdownTheme = {
    heading, link: s => theme.underline(heading(s)), linkUrl: muted,
    code: heading, codeBlock: text, codeBlockBorder: muted, quote: muted, quoteBorder: rule,
    hr: rule, listBullet: muted,
    bold: s => theme.bold(s), italic: s => theme.italic(s),
    underline: s => theme.underline(s), strikethrough: s => theme.strikethrough(s),
    resolveLink: href => /^https?:\/\//i.test(href) ? href : undefined,
  };
  const bg = backgroundAnsi(gray(values.paper), theme.getColorMode());
  // Soft wraps can reset all SGR attributes. Restore the paper behind the next span.
  const paint = (s: string) => `${bg}${s.replace(/\x1b\[(?:0|49)?m/g, reset => reset + bg)}\x1b[49m`;
  const backdrop = (cells: number) => cells > 0 ? theme.style(" ".repeat(cells), { bg: gray(values.backdrop) }) : "";
  return { text, heading, muted, rule, markdown, paint, backdrop };
}

class Reader {
  private readonly document = new Container();
  private readonly scroll = new ScrollView(this.document);
  private colors!: ReturnType<typeof palette>;

  constructor(private readonly text: string, private readonly tui: TUI, private readonly theme: Theme,
              private readonly measure: number, private readonly close: () => void) {
    this.invalidate();
  }

  invalidate(): void {
    this.colors = palette(this.theme);
    this.document.clear();
    this.document.addChild(new Markdown(this.text, 0, 0, this.colors.markdown, { color: this.colors.text }));
  }

  render(width: number): string[] {
    const rows = Math.max(1, this.tui.terminal.rows);
    const panelWidth = Math.min(width, this.measure);
    const panel = this.panel(panelWidth, rows);
    const { backdrop } = this.colors;
    const left = Math.floor((width - panelWidth) / 2);
    const before = backdrop(left), after = backdrop(width - panelWidth - left);
    const blank = backdrop(width);
    const top = Math.floor((rows - panel.length) / 2);
    return [...Array<string>(top).fill(blank), ...panel.map(line => before + line + after),
            ...Array<string>(rows - panel.length - top).fill(blank)];
  }

  private panel(width: number, rows: number): string[] {
    const { heading, muted, rule, paint } = this.colors;
    const gutter = width >= 54 ? 4 : width >= 16 ? 2 : width >= 4 ? 1 : 0;
    const inner = width - gutter * 2;
    const height = rows >= 12 ? rows - 4 : rows;
    const chrome = height >= 8 ? 4 : height >= 3 ? 2 : 0;
    const body = this.scroll.render(inner);
    const page = Math.max(1, Math.min(body.length, height - chrome));
    this.scroll.updateLayout(body.length, page, () => this.tui.requestRender());
    const top = this.scroll.scrollTop;
    const pad = " ".repeat(gutter);
    const line = (s = "") => paint(pad + truncateToWidth(s, inner, "…", true) + pad);
    const lines = body.slice(top, top + page).map(line);
    if (!chrome) return lines.length ? lines : [line()];
    const title = line(this.theme.bold(heading("Reading view")));
    const progress = `${Math.min(100, Math.round(100 * (top + page) / Math.max(1, body.length)))}%`;
    const help = inner >= 45 ? "↑↓ Scroll   PgUp/PgDn Page   Esc Close" : "↑↓  Esc Close";
    const gap = Math.max(1, inner - visibleWidth(help) - progress.length);
    const footer = line(muted(help + " ".repeat(gap) + progress));
    if (chrome === 2) return [title, ...lines, footer];
    return [title, line(rule("─".repeat(inner))), ...lines, line(), footer];
  }

  handleInput(data: string): void {
    if (matchesKey(data, "escape") || matchesKey(data, "q")) this.close();
    else if (matchesKey(data, "up")) this.scroll.scrollBy(-1);
    else if (matchesKey(data, "down")) this.scroll.scrollBy(1);
    else if (matchesKey(data, "pageUp")) this.scroll.scrollBy(-Math.max(1, this.scroll.viewportHeight - 1));
    else if (matchesKey(data, "pageDown") || matchesKey(data, "space")) this.scroll.scrollBy(Math.max(1, this.scroll.viewportHeight - 1));
    else if (matchesKey(data, "home")) this.scroll.scrollToStart();
    else if (matchesKey(data, "end")) this.scroll.scrollToEnd();
  }

  handleMouse(event: TuiMouseEvent) {
    if (event.type !== "wheel") return;
    this.scroll.scrollBy(event.wheelDelta ?? 0);
    return { handled: true };
  }
}

export default function (pi: ExtensionAPI) {
  pi.registerCommand("read", {
    description: "Read the latest reply in a narrow view (/read wide for tables or code)",
    handler: async (args, ctx) => {
      if (ctx.mode !== "tui") return;
      const mode = args.trim();
      if (mode && mode !== "wide") return ctx.ui.notify("Usage: /read [wide]", "info");
      const text = lastReply(ctx.sessionManager.getBranch());
      if (!text) return ctx.ui.notify("No assistant reply to read yet.", "info");
      const width = mode === "wide" ? WIDE_WIDTH : READING_WIDTH;
      await ctx.ui.custom<void>((tui, theme, _keys, done) => new Reader(text, tui, theme, width, () => done()), {
        overlay: true, overlayOptions: { width: "100%" },
      });
    },
  });
}
