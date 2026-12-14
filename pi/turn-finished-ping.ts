import type { ExtensionAPI } from "@earendil-works/pi-coding-agent";

const sound = Buffer.from("message-new-instant").toString("base64");
export const donePing = `\x1b]99;i=pi-done-${process.pid}:o=unfocused:s=${sound};Pi finished — ready for input\x1b\\`;

export default function (pi: ExtensionAPI, emit = () => process.stdout.write(donePing),
    enabled = () => Boolean(process.stdout.isTTY && process.env.KITTY_WINDOW_ID && process.env.PI_NO_DONE_PING !== "1")) {
  let completed = false;
  pi.on("agent_start", () => { completed = false; });
  pi.on("agent_before_settle", ({ outcome }) => { completed = outcome === "completed"; });
  pi.on("agent_settled", ({ aborted }, ctx) => {
    const notify = completed && !aborted && ctx.mode === "tui" && enabled();
    completed = false;
    if (notify) emit();
  });
}
