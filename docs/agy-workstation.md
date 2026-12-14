# Antigravity workstation setup & Pi bridge

This guide covers the Antigravity CLI (`agy`) workflows bridged from the Pi setup in this repository: cross-workspace session resuming (`aresume`), private session sync (`async`), Pi-aware `agy -c`, Kitty `Ctrl+D` dictation, and Pi-to-Antigravity context bridging (`pi-context-bridge`).

## What is bridged from Pi

| Pi workflow | Antigravity equivalent in `local-tooling` |
|---|---|
| `presume` (cross-workspace `fzf` picker + shell `cd`) | `aresume` (`tools/aresume` + `configs/aresume.sh`) |
| `pi -c` (pull + continue latest CWD session) | `agy -c` shell hook in `configs/aresume.sh` (pulls via `async` and skips Pi-delegated/worker sessions) |
| `psync` (private Git session sync + archive branch) | `async` (`tools/async`, separate private repo at `~/.local/share/agysync/repo`) |
| `Ctrl+D` Deepgram dictation (`better-pi-voice`) | Kitty conditional keymap `Ctrl+D → F5` (`configs/kitty-agent.conf`) + `/settings` → **Voice Mode** → **Dictate** |
| `pi/quota-status.ts` footer & `π`/`Π` tab title | `bin/agy-statusline.py` + `bin/agy-title.py` (`agy(<session or cwd>)` idle, `AGY(<session or cwd>)` working) |
| `pi/turn-finished-ping.ts`, fullscreen layout & hardware cursor | `altScreenMode: "always"`, `notifications: true`, `pickerGrouping: "grouped"`, `useTerminalCursor: true` in `configs/agy-settings.snippet.json` + uniform Kitty padding/margins in `configs/kitty-agent.conf` |
| Pi `/reload` | `/reload` skill (`skills/reload`) — live-reloads Kitty (`SIGUSR1`) and validates `agy-statusline.py` & `agy-title.py` |
| Shared Pi skills & context continuity | `skills/pi-context-bridge`, `skills/reload`, `skills/document-workflows`, `skills/deep-research`, `skills/pi-partner` |

## Daily commands

| Command | What it does |
|---|---|
| `xresume` | Unified cross-workspace picker: starts on **Pi**, press `→` to switch to **Antigravity** (`←` back to Pi, preserving your search query) |
| `agy` | Start Antigravity in the current directory (pulls before opening and pushes on exit when `async` is configured) |
| `agy -c` | Pull via `async` (if configured) and resume the latest **human interactive** Antigravity session in this directory, skipping Pi-delegated/worker/read-only/consult sessions |
| `aresume` | Search all human interactive Antigravity sessions across workspaces (`WORKSPACE · TITLE · LAST MESSAGE · WORKED ON`), `cd` into the chosen workspace, and resume |
| `aresume --cwd-only` | Limit `aresume` to the current working directory |
| `aresume --archived` | Open locally archived sessions (`Alt+A` toggles active/archived; `Ctrl+X` archives/restores) |
| `aresume --all` | Include Pi-delegated, partner-mcp, and `/tmp` automated sessions (`Alt+T` toggles inside the picker) |
| `aresume --list` | Print matching sessions non-interactively |
| `async status` | Show local session counts (human vs. filtered automated) and sync status |
| `async pull` / `async push` | Manually pull or push human interactive sessions to your private sync repo |
| `async archive-sync` | Sync `aresume` hide/restore flags on the `aresume-archive` branch without touching conversation DBs |

Set `AGYSYNC_DISABLE=1` to bypass the `agy` wrapper and run `~/.local/bin/agy` directly. The real `agy` binary at `~/.local/bin/agy` is never overwritten, so `agy update`, `partner-mcp`, and scripted calls continue to work unmodified.

## Filtering Pi-delegated and worker sessions

When Pi calls Antigravity via `partner-mcp` (`delegate_to_agy`, `ask_agy`, `critique_with_agy`, `review_diff_with_agy`, `consult_agy`), Antigravity records those runs in its local history and updates `last_conversations.json`. Both `aresume` and wrapped `agy -c` automatically filter out:
- Internal subagent sessions (`is_internal` / `summary.Internal`)
- Ephemeral `/tmp/` and `/var/tmp/` workspaces (e.g. `consult_agy` scratch runs)
- `partner-mcp` worker/delegation/read-only/blind-review prompts (`Delegated role: ...`, `OPERATING MODE: Strict read-only peer partner.`, `TASK: Independent Round-1 blind ...`, `You are a text-only peer consultant.`)

If no human interactive session exists in a directory where only Pi workers ran, `agy -c` starts a fresh interactive session rather than dropping you into a Pi worker transcript.

## Terminal layout, dynamic tabs, and `/reload`

- **Preventing bottom-line creep:** `configs/agy-settings.snippet.json` sets `"altScreenMode": "always"` so Antigravity renders in the full alternate-screen viewport (anchoring the prompt and status line to the bottom edge instead of inline scrollback), while `configs/kitty-agent.conf` sets uniform `window_padding_width 4 8`, `window_margin_width 0`, `single_window_margin_width 0`, `placement_strategy top-left`, and clean zero-margin tab chrome.
- **Dynamic tab titles (`bin/agy-title.py`):** Matches Pi's `π`/`Π` convention — displays `agy(<session title or cwd>)` when idle and `AGY(<session title or cwd>)` while `working`, `tool_use`, `thinking`, or `reviewing`.
- **`/reload` skill (`skills/reload`):** Live-reloads Kitty (`SIGUSR1`) and validates `agy-statusline.py` and `agy-title.py` without quitting `agy`. Note that Antigravity CLI does not expose an in-process RPC to hot-reload its own startup-only `settings.json` (`altScreenMode`) or manual `keybindings.json` edits—for those, `/exit` + `agy -c` restarts cleanly back into the same session.

## Voice dictation (`Ctrl+D`) in Kitty

Antigravity protects `cli.exit` (`Ctrl+D`) from being disabled in `keybindings.json`. Instead, [kitty-agent.conf](../configs/kitty-agent.conf) maps `Ctrl+D` to Antigravity's native dictation shortcut (`F5`) **only when `agy` is the focused foreground process**:

```conf
map --when-focus-on 'cmdline:"(^|/)agy($| )"' ctrl+d send_key f5
```

Per-machine Antigravity UI settings (once per device):
1. Ensure `~/.config/kitty/kitty.conf` includes `agent-palette.conf` and reload Kitty (`Ctrl+Shift+F5`).
2. Inside `agy`, run `/settings` → **Voice Mode** → choose **Dictate** so bare `/voice` dictates instead of starting live Voice Mode.
3. Optionally open `/keybindings` and set `"live.toggle": []` if you want to disable `F6` live Voice Mode.
4. Tap **`Ctrl+D`** inside `agy` to start dictating and **`Ctrl+D`** again (or `Enter`) to stop and leave the transcript in the prompt box. Use `/exit` or `Ctrl+C` twice to quit `agy`.

## Bridging Pi context into Antigravity (`pi-context-bridge`)

The [pi-context-bridge](../skills/pi-context-bridge/SKILL.md) skill lets you ask Antigravity in plain language:
- **New session:** *"Grab my Pi context for this CWD"* — locates the latest `~/.pi/agent/sessions` (or `~/.codex/sessions`) log for the active directory, summarizes recent work/edits/aborts, and records a line watermark.
- **Continuing session:** *"Update this context from my Pi context"* — reads only entries after the previous watermark (`--after-line` / `--after-ts`) and bridges the delta over cleanly.

## Optional private Antigravity session sync (`async`)

Unlike Pi's plain-text JSONL logs, Antigravity stores each conversation as a SQLite database (`~/.gemini/antigravity-cli/conversations/<id>.db`) alongside live caches and WAL files. `async` never initializes Git inside `~/.gemini/antigravity-cli/`. Instead, it maintains an isolated staging repo at `~/.local/share/agysync/repo` that:
- Snapshots only **human interactive** conversation DBs via SQLite's online backup API (skipping active/WAL-dirty DBs, files over 95 MiB, internal subagents, `/tmp`, and Pi-delegated sessions).
- Syncs a lightweight `index.json` and merges missing/newer entries into `cache/conversation_metadata.json` on pull.
- Syncs reversible `aresume` archive flags on a separate `aresume-archive` branch (mirroring `psync`'s `presume-archive`).

Set it up once per machine with a **separate, private GitHub repository** (confirm privacy before uploading):

```sh
gh repo create OWNER/agy-sessions --private   # once, on the first machine
async init OWNER/agy-sessions                 # verifies privacy; does not upload
async pull
async push
```

## Setup on another device

```sh
git -C ~/dev/local-tooling pull --ff-only
git -C ~/dev/partner-mcp pull --ff-only
cd ~/dev/local-tooling
python3 scripts/apply-pi.py --dry-run
python3 scripts/apply-pi.py --apply
python3 scripts/apply-pi.py --check
```

Then in any open terminal:
```sh
source ~/.config/agent-sync/aresume.sh
```
1. Reload Kitty (`Ctrl+Shift+F5`) so `include agent-palette.conf` picks up the `agy` `Ctrl+D → F5` mapping.
2. In `agy`, set `/settings` → **Voice Mode** → **Dictate** (and optionally `"live.toggle": []` in `/keybindings`).
3. If using cross-device Antigravity session sync, run `async init OWNER/agy-sessions` and `async pull` with `agy` closed.
4. Verify: `command -v aresume`, `command -v async`, `aresume --list`, and `async status`.
