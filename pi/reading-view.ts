import type { ExtensionAPI, SessionEntry, SessionMessageEntry, Theme } from "@earendil-works/pi-coding-agent";
import {
  backgroundAnsi, Container, Markdown, matchesKey, rgbColor, ScrollView, stripTerminalSequences,
  truncateToWidth, visibleWidth, type MarkdownTheme, type TUI, type TuiMouseEvent,
} from "@earendil-works/pi-tui";

const READING_WIDTH = 74; // 66 content cells plus four-cell gutters.
const WIDE_WIDTH = 112;
const PALETTES = {
  dark: { backdrop: 29, paper: 36, code: 49, text: 210, heading: 227, muted: 164, rule: 113 },
  light: { backdrop: 229, paper: 239, code: 212, text: 49, heading: 34, muted: 85, rule: 132 },
};
const READING_GUIDANCE = String.raw`For longer explanatory replies, use descriptive Markdown headings and short paragraphs. Use triple-backtick fences with a language (text for plain text) for literal blocks. When math benefits from notation, use \(...\) inline and put $$ on separate lines around display equations; explain important symbols in prose. Keep short replies short and honor requested output formats.`;

type Reply = Extract<SessionMessageEntry["message"], { role: "assistant" }>;

function branchReplies(branch: readonly SessionEntry[]): Reply[] {
  const replies: Reply[] = [];
  let found = false;
  for (let i = branch.length - 1; i >= 0; i--) {
    const entry = branch[i];
    if (entry.type !== "message") continue;
    const message = entry.message;
    if (message.role === "user") found = false;
    if (found || message.role !== "assistant" || !message.content.some(p => p.type === "text" && p.text.trim())) continue;
    replies.push(message);
    found = true;
  }
  return replies.reverse();
}

function replyText(reply: Reply): string {
  const text = reply.content.map(part => part.type === "text" ? part.text : "").join("");
  return stripTerminalSequences(text).replace(/\r\n?/g, "\n").replace(/[\x00-\x08\x0b-\x1f\x7f-\x9f]/g, "").trimEnd();
}

function palette(theme: Theme) {
  const values = PALETTES[theme.appearance];
  const gray = (value: number) => rgbColor(value, value, value);
  const ink = (value: number) => (s: string) => theme.style(s, { fg: gray(value) });
  const text = ink(values.text), heading = ink(values.heading), muted = ink(values.muted), rule = ink(values.rule);
  const mode = theme.getColorMode();
  const paperBg = backgroundAnsi(gray(values.paper), mode);
  const codeBg = backgroundAnsi(gray(values.code), mode);
  const markdown: MarkdownTheme = {
    heading, link: s => theme.underline(heading(s)), linkUrl: muted,
    code: heading, codeBlock: s => codeBg + text(s), codeBlockBorder: fence => {
      const lang = fence.slice(3).trim();
      return codeBg + (lang ? `  ${theme.bold(muted(/^(text|plaintext)$/i.test(lang) ? "Plain text" : lang))}` : " ");
    }, quote: muted, quoteBorder: rule,
    hr: rule, listBullet: muted,
    bold: s => theme.bold(s), italic: s => theme.italic(s),
    underline: s => theme.underline(s), strikethrough: s => theme.strikethrough(s),
    resolveLink: href => /^https?:\/\//i.test(href) ? href : undefined,
  };
  // Keep each surface continuous across resets, wrapped lines, and the padded right edge.
  const paint = (bg: string, s: string) => `${bg}${s.replace(/\x1b\[(?:0|49)?m/g, reset => reset + bg)}\x1b[49m`;
  const row = (s: string, width: number, gutter: number, rail = "") => {
    const pad = " ".repeat(gutter);
    const right = rail && gutter ? pad.slice(1) + rail : pad;
    const content = truncateToWidth(s, width, "…", true);
    return s.includes(codeBg) ? paint(paperBg, pad) + paint(codeBg, content) + paint(paperBg, right)
                             : paint(paperBg, pad + content + right);
  };
  const backdropBg = backgroundAnsi(gray(values.backdrop), mode);
  const backdrop = (cells: number) => cells > 0 ? paint(backdropBg, " ".repeat(cells)) : "";
  const badge = (s: string) => theme.style(s, { fg: gray(values.paper), bg: gray(values.heading), bold: true });
  return { text, muted, rule, badge, markdown, row, backdrop };
}

class Reader {
  private readonly document = new Container();
  private readonly scroll = new ScrollView(this.document);
  private colors!: ReturnType<typeof palette>;
  private replyIndex: number;
  private nav?: { previous: number; next: number };
  private headerRow = 0;

  constructor(private readonly replies: readonly Reply[], private readonly tui: TUI, private readonly theme: Theme,
              private wide: boolean, private readonly close: () => void) {
    this.replyIndex = replies.length - 1;
    this.invalidate();
  }

  invalidate(): void {
    this.colors = palette(this.theme);
    this.loadReply();
  }

  private loadReply(): void {
    const text = replyText(this.replies[this.replyIndex]);
    this.document.clear();
    this.document.addChild(new Markdown(text, 0, 0, this.colors.markdown, { color: this.colors.text }));
  }

  private goToReply(delta: number): void {
    const next = Math.max(0, Math.min(this.replies.length - 1, this.replyIndex + delta));
    if (next === this.replyIndex) return;
    this.replyIndex = next;
    this.scroll.scrollToStart();
    this.loadReply();
    this.tui.requestRender();
  }

  render(width: number): string[] {
    const rows = Math.max(1, this.tui.terminal.rows);
    const panelWidth = Math.min(width, this.wide ? WIDE_WIDTH : READING_WIDTH);
    const left = Math.floor((width - panelWidth) / 2);
    this.nav = undefined;
    const panel = this.panel(panelWidth, rows, left);
    const { backdrop } = this.colors;
    const before = backdrop(left), after = backdrop(width - panelWidth - left);
    const blank = backdrop(width);
    const top = Math.floor((rows - panel.length) / 2);
    this.headerRow = top;
    return [...Array<string>(top).fill(blank), ...panel.map(line => before + line + after),
            ...Array<string>(rows - panel.length - top).fill(blank)];
  }

  private panel(width: number, rows: number, left: number): string[] {
    const { muted, rule, badge, row } = this.colors;
    const gutter = width >= 54 ? 4 : width >= 16 ? 2 : width >= 4 ? 1 : 0;
    const inner = width - gutter * 2;
    const height = rows >= 12 ? rows - 4 : rows;
    const chrome = height >= 8 ? 4 : height >= 3 ? 2 : 0;
    const body = this.scroll.render(inner);
    const page = Math.max(1, Math.min(body.length, height - chrome));
    this.scroll.updateLayout(body.length, page, () => this.tui.requestRender());
    const top = this.scroll.scrollTop;
    const line = (s = "") => row(s, inner, gutter);
    const remaining = body.length - page;
    const thumb = Math.max(1, Math.min(page - 1, Math.round(page * page / Math.max(1, body.length))));
    const thumbStart = remaining > 0 ? Math.round(top * (page - thumb) / remaining) : 0;
    const lines = body.slice(top, top + page).map((s, i) => {
      const rail = remaining <= 0 ? "" : i >= thumbStart && i < thumbStart + thumb ? muted("┃") : rule("│");
      return row(s, inner, gutter, rail);
    });
    if (!chrome) return lines.length ? lines : [line()];

    const split = (left: string, right: string) => {
      const gap = inner - visibleWidth(left) - visibleWidth(right);
      return line(gap > 0 ? left + " ".repeat(gap) + right : left);
    };
    const titleLeft = badge(" Reading view ");
    const count = `${this.replyIndex + 1}/${this.replies.length}`;
    const previous = (this.replyIndex > 0 ? badge : rule)(" ‹ ");
    const next = (this.replyIndex < this.replies.length - 1 ? badge : rule)(" › ");
    const nav = previous + muted(count) + next;
    const navWidth = visibleWidth(nav);
    const mode = muted(`${this.wide ? "Wide" : "Focus"} · ${inner} cols  `);
    const room = inner - visibleWidth(titleLeft);
    if (room > navWidth) {
      const previousX = left + gutter + inner - navWidth;
      this.nav = { previous: previousX, next: previousX + navWidth - 3 };
    }
    const title = split(titleLeft, (room > navWidth + visibleWidth(mode) ? mode : "") + nav);
    const progress = `${Math.min(100, Math.round(100 * (top + page) / Math.max(1, body.length)))}%`;
    const help = inner >= 59 ? "PgUp/PgDn Scroll   ←→ Replies   W Width   Esc Close"
               : inner >= 38 ? "←→ Replies   W Width   Esc Close" : "←→ Replies   Esc Close";
    const footer = split(muted(help), muted(progress));
    if (chrome === 2) return [title, ...lines, footer];
    const divider = line(rule("─".repeat(inner)));
    return [title, divider, ...lines, divider, footer];
  }

  handleInput(data: string): void {
    if (matchesKey(data, "escape") || matchesKey(data, "q")) this.close();
    else if (matchesKey(data, "w")) {
      this.wide = !this.wide;
      this.tui.requestRender();
    } else if (matchesKey(data, "up")) this.scroll.scrollBy(-1);
    else if (matchesKey(data, "down")) this.scroll.scrollBy(1);
    else if (matchesKey(data, "left")) this.goToReply(-1);
    else if (matchesKey(data, "right")) this.goToReply(1);
    else if (matchesKey(data, "pageUp")) this.scroll.scrollBy(-Math.max(1, this.scroll.viewportHeight - 1));
    else if (matchesKey(data, "pageDown") || matchesKey(data, "space")) this.scroll.scrollBy(Math.max(1, this.scroll.viewportHeight - 1));
    else if (matchesKey(data, "home")) this.scroll.scrollToStart();
    else if (matchesKey(data, "end")) this.scroll.scrollToEnd();
  }

  handleMouse(event: TuiMouseEvent) {
    if (event.type === "wheel") {
      this.scroll.scrollBy(event.wheelDelta ?? 0);
      return { handled: true };
    }
    if (event.type !== "click" || event.button !== "left" || event.y !== this.headerRow || !this.nav) return;
    const { previous, next } = this.nav;
    if (event.x >= previous && event.x < previous + 3) this.goToReply(-1);
    else if (event.x >= next && event.x < next + 3) this.goToReply(1);
    else return;
    return { handled: true };
  }
}

export default function (pi: ExtensionAPI) {
  pi.on("before_agent_start", ({ systemPromptOptions }) => {
    const guidelines = systemPromptOptions.promptGuidelines ??= [];
    if (!guidelines.includes(READING_GUIDANCE)) guidelines.push(READING_GUIDANCE);
  });
  pi.registerCommand("read", {
    description: "Read the latest reply in a narrow view (/read wide for tables or code)",
    handler: async (args, ctx) => {
      if (ctx.mode !== "tui") return;
      const mode = args.trim();
      if (mode && mode !== "wide") return ctx.ui.notify("Usage: /read [wide]", "info");
      const replies = branchReplies(ctx.sessionManager.getBranch());
      if (!replies.length) return ctx.ui.notify("No assistant reply to read yet.", "info");
      await ctx.ui.custom<void>((tui, theme, _keys, done) => new Reader(replies, tui, theme, mode === "wide", () => done()), {
        overlay: true, overlayOptions: { width: "100%" },
      });
    },
  });
}
