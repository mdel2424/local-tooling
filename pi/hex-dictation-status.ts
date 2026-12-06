import type { ExtensionAPI } from "@earendil-works/pi-coding-agent";
import { homedir } from "node:os";

const key = "hex-dictation";
type CaptureState = "idle" | "recording" | "transcribing";

function captureState(stdout: string): CaptureState | undefined {
  const capture = JSON.parse(stdout)?.capture;
  if (capture?.state === "recording") return capture.recording === "dictation" ? "recording" : "idle";
  if (capture?.state === "idle" || capture?.state === "transcribing") return capture.state;
}

export function placeBadgeOnLeft(border: string, label: string, columns: number, color: (text: string) => string): string {
  const occupied = columns + 4;
  const scroll = border.indexOf(" ↑ ");
  const beforeScroll = scroll < 0 ? border : border.slice(0, scroll);
  // The native working indicator starts with two rules. Use the first long run after it.
  return beforeScroll.replace(new RegExp(`─{${occupied + 1},}`), (rules) =>
    color("── ") + label + color(` ${"─".repeat(rules.length - occupied)}`)) + border.slice(beforeScroll.length);
}

export default function hexDictationStatus(pi: ExtensionAPI) {
  let stop: (() => void) | undefined;

  pi.on("session_start", async (_event, ctx) => {
    stop?.();
    if (ctx.mode !== "tui") return;

    const controller = new AbortController();
    const { signal } = controller;
    let timer: ReturnType<typeof setTimeout> | undefined;
    let shown: CaptureState | undefined;
    let redrawEditor: (() => void) | undefined;
    const badge = () => shown === "recording" ? ctx.ui.theme.fg("error", "● Recording")
      : shown === "transcribing" ? ctx.ui.theme.fg("muted", "Transcribing…") : undefined;
    const render = (state: CaptureState | undefined) => {
      const active = state === "idle" ? undefined : state;
      if (shown === active) return;
      shown = active;
      if (redrawEditor) redrawEditor();
      else ctx.ui.setStatus(key, badge());
    };

    const poll = async () => {
      let state: CaptureState | undefined;
      try {
        const result = await pi.exec("hex", ["status", "--json"], {
          cwd: homedir(), signal, timeout: 1_000, maxBuffer: 16 * 1024,
        });
        if (result.code === 0 && !result.truncated) state = captureState(result.stdout);
      } catch {
        // Hex is optional. Invalid or unavailable status should leave no indicator.
      }
      if (signal.aborted) return;
      render(state);
      timer = setTimeout(poll, state === undefined ? 4_000 : state === "idle" ? 500 : 200);
      timer.unref();
    };

    stop = () => {
      controller.abort();
      clearTimeout(timer);
      render(undefined);
      stop = undefined;
    };

    // Don't replace another extension's editor. Keep the footer as a fallback.
    if (!ctx.ui.getEditorComponent()) {
      try {
        const [{ CustomEditor }, { visibleWidth }] = await Promise.all([
          import("@earendil-works/pi-coding-agent"), import("@earendil-works/pi-tui"),
        ]);
        if (signal.aborted) return;
        if (!ctx.ui.getEditorComponent()) {
          class DictationEditor extends CustomEditor {
            protected renderTopBorder(width: number, hiddenLineCount: number): string {
              const border = super.renderTopBorder(width, hiddenLineCount);
              const label = badge();
              return label ? placeBadgeOnLeft(border, label, visibleWidth(label), this.borderColor) : border;
            }
          }
          ctx.ui.setEditorComponent((tui, theme, keybindings) => {
            redrawEditor = () => tui.requestRender();
            return new DictationEditor(tui, theme, keybindings, { embedWorkingStatus: true });
          });
        }
      } catch { /* Keep the footer if the editor API is unavailable. */ }
    }
    if (!signal.aborted) void poll();
  });

  pi.on("session_shutdown", () => stop?.());
}
