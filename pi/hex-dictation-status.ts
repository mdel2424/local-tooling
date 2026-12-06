import type { ExtensionAPI } from "@earendil-works/pi-coding-agent";
import { homedir } from "node:os";

const key = "hex-dictation";
type CaptureState = "idle" | "recording" | "transcribing";

function captureState(stdout: string): CaptureState | undefined {
  const capture = JSON.parse(stdout)?.capture;
  if (capture?.state === "recording") return capture.recording === "dictation" ? "recording" : "idle";
  if (capture?.state === "idle" || capture?.state === "transcribing") return capture.state;
}

export default function hexDictationStatus(pi: ExtensionAPI) {
  let stop: (() => void) | undefined;

  pi.on("session_start", (_event, ctx) => {
    stop?.();
    if (ctx.mode !== "tui") return;

    const controller = new AbortController();
    const { signal } = controller;
    let timer: ReturnType<typeof setTimeout> | undefined;
    let shown: CaptureState | undefined;
    const render = (state: CaptureState | undefined) => {
      const active = state === "idle" ? undefined : state;
      if (shown === active) return;
      shown = active;
      const theme = ctx.ui.theme;
      ctx.ui.setStatus(key, active === "recording" ? theme.fg("error", "● Recording")
        : active === "transcribing" ? theme.fg("dim", "Transcribing…") : undefined);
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
    void poll();
  });

  pi.on("session_shutdown", () => stop?.());
}
