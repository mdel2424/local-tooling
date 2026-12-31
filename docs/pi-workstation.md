# Pi workstation setup

Install Pi, Python 3, Git, and `fzf`. Sign in to your preferred model provider with Pi. Clone this repo and, for bidirectional Antigravity review, `partner-mcp` (with `agy` and `uv` installed):

```sh
git clone https://github.com/mdel2424/local-tooling.git ~/dev/local-tooling
git clone https://github.com/mdel2424/partner-mcp.git ~/dev/partner-mcp
cd ~/dev/local-tooling
python3 scripts/apply-pi.py --dry-run
python3 scripts/apply-pi.py --apply
python3 scripts/apply-pi.py --check
pi mcp list
```

Put `~/.local/bin` first on `PATH` and open a new shell (or run `hash -r` after correcting `PATH` in Bash). `command -v pi` should report `~/.local/bin/pi`. The launcher leaves Pi's managed executable alone and supports alternate installs via `PSYNC_PI_BIN=/path/to/pi`. If an update replaces the installed symlink, rerun the installer.

The installer fills missing settings, links shared skills, and adds Readline bindings. It adds a Bash/Zsh hook so `/quit` after `xresume` leaves the shell in the resumed workspace. Open a new shell or run `source ~/.config/agent-sync/xresume.sh` to load the hook in an existing one. It keeps personal Pi instructions and settings intact and backs up JSON before editing. Install external skills such as `design-taste-frontend` separately. Keep the default model or change it with `/model`.

| Command | What it does |
|---|---|
| `pi` | Start a new session in the current directory |
| `pi -c` | Continue the latest session in the current directory |
| `xresume` | Search across projects; Right switches to Antigravity and Left returns to Pi |
| `xresume --cwd-only` | Restrict the search to this directory |
| `xresume --archived` | Open archived Pi and Codex sessions together; Alt+A toggles the view |
| `xresume --codex` | Browse Codex history; Alt+C opens it from the Pi tab |

[Set up private session sync](pi-sessions.md) once per machine. `pi --supervised` confirms model-issued tool calls other than built-in file inspection; it is not an OS sandbox. Use `/review` for independent review. The terminal title is `π(working-folder)` when idle and `Π(working-folder)` while Pi is working.

After each prompt, Pi adds a dim usage line with uncached input, output, and recorded USD cost (including cache charges) (`~` means estimated). `5h` shows only the observed share of the five-hour window used during the prompt, not the running total. It can include concurrent account activity; `—` means no comparable reading. The last figure is elapsed time, including tool calls and waits.

### Local models on long tasks

Start a fresh session or give the local model a short handoff before switching from a larger context. Ask it to work one tested increment at a time; keep a checkpoint of changed files, checks, and next steps. Read noisy logs in slices. With provider ID `rtx5080`, the installer configures compaction for these server slot sizes:

| Model | Context | Compact above | Keep recent | Client output cap |
|---|---:|---:|---:|---:|
| Qwen4-35B-A3B | 131,072 | 98,304 | 16,384 | 16,384 |
| Qwen4-35B-A3B-Uncensored-IQ3_XS | 32,768 | 20,480 | 8,192 | 8,192 |
| Ternary-Bonsai-2.5-27B | 65,536 | 45,056 | 8,192 | 12,288 |

The Uncensored IQ3_XS variant is a separate ~34.4 GiB GGUF profile. The router runs it with Q8 KV cache and 24 MoE layers on CPU. Use the regular Qwen profile for longer context; start a fresh session or use a short handoff for the 32k variant.

The output cap is per response, not per task. Qwen thinking and visible output share that cap: the private client profiles limit thinking to 1,024/2,048/4,096 tokens at low/high/xhigh. Use `/thinking off` for routine edits. If a response hits its length limit while mostly thinking, lower the thinking budget. On another machine, merge only `providers.rtx5080` from the private client template into `~/.pi/agent/models.json` and verify the models with `/model`. The installer sets compaction thresholds, not the endpoint or model entries. Keep the endpoint and credentials out of Git.

### Reading long replies

Use `/read` to open the latest reply in a centered 66-column Markdown reader. It follows Pi’s light or dark appearance. Fenced blocks have their own surface and language label. Pi renders supported LaTeX as terminal Unicode, including stacked fractions and matrices. Unsupported or oversized display math stays readable as source; this is not a browser typesetter.

**Page Up/Down** scrolls within a reply; **↑/↓**, **Space**, and the fullscreen mouse wheel also scroll. The right-hand scrollbar tracks your place. Use **←/→** or click **‹/›** in fullscreen Pi to move between replies on the current branch (one per user turn). **Home/End** jump to either end of the current reply. Press **W** to switch widths or start with `/read wide`. **Esc** or **q** closes it. The reader is local and leaves the transcript unchanged.

The extension also adds a global Pi prompt guideline for longer answers: short paragraphs, descriptive headings, triple-backtick fences, `\(...\)` for inline math, and `$$` on separate lines for display math. It does not replace your system prompt or override requested formats.

### Footer

The Pi footer groups current context (**Ctx**), session token totals (**In** and **Out**), and cost. **In** excludes separately reported cache tokens. **Out** counts generated tokens, including reasoning and tool calls, not just visible text. Model, effort, and speed sit opposite the workspace; account quotas sit opposite usage when there's room. **TPS avg** uses provider-reported output tokens (including reasoning) over active streaming time. It excludes the wait before the first token, tool execution, and aborted or buffered responses too short to measure. The average starts fresh when you open or reload Pi.

Pi asks once per trusted Git project with a GitHub upstream whether to auto-push completed work. `/autopush` changes the choice or authorizes a different branch. Opt-in is for substantial, finished milestones, not questions, small edits, or intermediate turns. Pi queues one scoped commit with a description of what finished and which checks passed, then pushes after a successful turn from a clean, up-to-date checkout. It skips supervised/offline sessions, never force-pushes, and is separate from private Pi session sync.

For the Antigravity-inspired terminal style, add `include agent-palette.conf` to `~/.config/kitty/kitty.conf` and choose Pi’s **system** theme. Kitty owns the colors; Pi inherits them. **Graphite** remains available in `/settings` → **Theme**. Multi-step tasks can show a live checklist above the prompt; `/steps` toggles its detail without changing tool permissions. When a steering message reaches the model, **Reviewing scope** marks the plan while Pi checks whether the steps need to change. Minor corrections need no rewrite.

In fullscreen Pi, the prompt pins to the top only after it scrolls out of view. **Page Up/Down** jump between prompts; press **Page Down** again at the last prompt to return to live output. **Alt+Page Up/Down** scroll by page. Thinking blocks are visible when the provider supplies them. Tool details start collapsed. **Ctrl+T** toggles edit panels only. Click a finished tool row to expand it individually; **Ctrl+Alt+O** toggles all tool details. **Ctrl+O** copies the last assistant reply.

Fresh installs use the terminal's typing cursor and leave terminal progress off. In an existing Pi, use `/settings` to turn on **Show hardware cursor** or turn off **Terminal progress**. Kitty controls the cursor's blink. Pi requests a short completion ping only when its Kitty pane is unfocused. Set `PI_NO_DONE_PING=1` to disable it. In `~/.config/kitty/kitty.conf`, use `map ctrl+shift+t launch --type=tab --cwd=oldest` so new tabs inherit the foreground agent's workspace rather than an MCP helper's directory.

## `/btw` side conversations

`/btw` is optional. Check `pi list` and install the pinned package if it is missing:

```sh
pi install npm:@luxass/pi-btw@0.2.3
```

Run `python3 scripts/apply-pi.py --apply` to patch the installed package, then restart Pi or run `/reload`. In `/btw`, drag across text to select it; fullscreen copy-on-select follows your Pi setting. Type `/copy` and press Enter (or use your usual copy shortcut) to copy the selection or, with no selection, the latest side reply as Markdown.

## Deepgram dictation

Install the pinned Pi package on each machine (Linux needs `arecord` from `alsa-utils`, or SoX). From this checkout, copy the example only if you don't already have a voice config:

```sh
pi install npm:@sfgartland/better-pi-voice@0.2.1
voice_config="$HOME/.pi/agent/better-pi-voice.json"
if [ ! -e "$voice_config" ] && [ ! -L "$voice_config" ]; then
  install -m 600 configs/better-pi-voice.example.json "$voice_config"
fi
```

Apply these patches in order on a fresh install. On an existing install, apply only the missing patches:

```sh
for change in final-only enter-submits quiet-footer prompt-meter compact-meter fit-meter inline-meter; do
  patch --forward -p1 -d ~/.pi/agent/npm/node_modules/@sfgartland/better-pi-voice \
    < "patches/better-pi-voice-0.2.1-$change.patch"
done
```

In `~/.pi/agent/keybindings.json`, set `"app.exit": []` and `"tui.editor.deleteCharForward": ["delete", "shift+delete"]` to free **Ctrl+D**. Run `/reload`, then `/voice key` and enter a Deepgram key in the dialog, not in chat. Tap **Ctrl+D** to start and again to stop for review. Live words stay hidden. While recording, a red dot and live level meter sit together on the prompt's top border (just above it if another extension owns the editor). Press **Enter** while dictating to stop and submit the completed prompt once. `/quit` exits Pi.

Deepgram receives microphone audio when you dictate. The template disables project-derived keyterms. Keep the API key out of Git and session sync.

## Offline dictation

For an offline fallback, install [Hex](https://github.com/anomalyco/hex/blob/dev/docs/linux.md) separately and put `hex` on `PATH`. Open Hex and choose **Parakeet Unified English** for local transcription. On GNOME Wayland, approve the shortcut and paste permissions when prompted, then enable **Terminal paste** for Pi. Review the transcript before pressing **Enter**.

`apply-pi.py` links a Pi extension that shows **● Recording** and **Transcribing…** on the left of the prompt's top border, beside Pi's working indicator (in the footer if another extension supplies an editor). It reads local capture status only; Hex still handles the microphone and paste.

## Optional usage reports

- **Pi, including ChatGPT models used through Pi:** install [`@tmustier/pi-usage-extension`](https://www.npmjs.com/package/@tmustier/pi-usage-extension) with `pi install npm:@tmustier/pi-usage-extension@0.10.2`. Start Pi or run `/reload`, then open `/usage`. Switch between Today and This Week for charts; group by provider, model, or thinking level. The table shows input, output, and cache tokens.
- **Pi and standalone Antigravity together:** [Tokscale](https://github.com/junhoyeo/tokscale) reads local Pi and Antigravity CLI history. After installing it separately, run `tokscale --offline --client pi,antigravity-cli`. It reports tokens by time and model, but effort attribution depends on what each client logged.

These reports count recorded tokens; `/quota` and `agy usage` show remaining account quota and resets, not what each conversation consumed.

Below **25% remaining in either Codex window**, Pi shows a footer warning and prefers AGY for larger tasks (appending low-quota guidance as a trailing system update so the prompt prefix cache stays warm). Pi rechecks between model requests. Below **7% in the five-hour window**, it prefers AGY for smaller tasks too. The quota guard asks about local work only below **15% weekly**, once per prompt before a successful handoff. Pi auto-approves same-workspace delegations when the quota reading is no more than 15 minutes old. `--supervised`, other workspaces, and other file-backed AGY tools still require approval. To bypass the quota safeguards, start Pi with `PI_ALLOW_LOW_CODEX=1 pi`. The installer also configures `compaction.modelOverrides` for `openai-codex/gpt-6.2-sol` (`reserveTokens: 250000`, `keepRecentTokens: 24000`) so Pi auto-compacts at 250k tokens instead of entering the 2× long-context pricing tier above 272k.

Pi 1.9.0 shipped native Gemini sign-in for [Google AI Ultra](https://github.com/earendil-works/pi/pull/12614), not Google AI Pro. An AI Studio key uses the separate Gemini API allowance.

At **1% weekly remaining or less**, Pi asks GPT to save and refresh a short private checkpoint for substantive work. `/agy-handoff` shows its path without spending quota. Run `agy` in the same workspace and ask it to continue from that file. Pi doesn't send it automatically. If the limit hits before a checkpoint is written, use `/session` to find the saved Pi transcript.
