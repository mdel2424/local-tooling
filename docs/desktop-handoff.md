# Desktop handoff

`local-tooling` now owns the Pi installer, `psync`, the `presume` picker, and the session-summary extension. The former `.agent-context` tooling history is preserved here. The private Pi sessions repo stays separate; archive flags sync on their own branch. `partner-mcp` now serves Pi and Antigravity in both directions.

## Pick up on the desktop

With both checkouts clean, run:

```sh
git -C ~/dev/local-tooling pull --ff-only
git -C ~/dev/partner-mcp pull --ff-only
cd ~/dev/local-tooling
python3 scripts/apply-pi.py --dry-run
python3 scripts/apply-pi.py --apply
python3 scripts/apply-pi.py --check
```

If either checkout is missing, use the [Pi workstation setup guide](pi-workstation.md) and [Antigravity workstation & bridge guide](agy-workstation.md). The installer repoints known old links but leaves unrelated files alone; resolve any reported conflicts before retiring the old checkout. In a new terminal, `command -v pi`, `command -v presume`, `command -v aresume`, `command -v xresume`, and `command -v async` should resolve to `~/.local/bin`. `pi --version` should still report the installed Pi release, and `pi mcp list` should show `agy-partner` connected. Use `/reload` in Pi sessions already open on the desktop. In an existing Bash/Zsh shell, run `source ~/.config/agent-sync/presume.sh`, `source ~/.config/agent-sync/aresume.sh`, and `source ~/.config/agent-sync/xresume.sh` to load all shell hooks.

Install the [pinned `/btw` package](pi-workstation.md#btw-side-conversations) separately if `pi list` doesn't show it. If the `π(working-folder)` tab title still has a busy glyph in front, open Pi's `/settings` and set **Terminal progress** to `false`.

Once the new links work, move a clean `~/.agent-context` checkout to Trash or to a local archive. Check for old shell aliases or links into that checkout first. Do not remove existing session archives, auth files, or trust settings as part of this migration.

## Resume work

Use `/quit` on the source machine before resuming the same session on the desktop. If session sync is already set up, run `psync pull` with Pi closed. Otherwise follow the [private session sync guide](pi-sessions.md) and link the existing private Pi sessions repo. Do not copy or publish the agent directory.

- `pi` starts here; `pi -c` continues the latest session here; `presume` searches across workspaces. Ctrl+X hides a session; `presume --archived` lets you restore it with the same key. With both machines updated, `psync archive-sync` brings hides and restores across without modifying transcripts.
- Fullscreen Pi pins the relevant prompt once it scrolls out of view. Page Up/Down jump between prompts; Page Down again at the last prompt goes to the live end. Ctrl+T toggles edit panels; Ctrl+O expands all tool output. On existing installs, set **Hide thinking blocks** to off in `/settings`.
- The picker shows **Name · Summary · Last message · Worked on**. The highlighted entry's full summary appears below. Unnamed sessions use the working folder's name. Summaries are stored in the session and refresh in the background; set `PI_NO_SESSION_SUMMARY=1` for excerpts only.
- `/quit` syncs when the last wrapped Pi exits. For a Kitty tab or window close, the detached worker finishes after Pi exits. If sync fails, check `.git/psync-terminal-close.log` in the sessions directory, then retry `psync push` with Pi closed.

## Dictation

For the current setup, follow [Deepgram dictation](pi-workstation.md#deepgram-dictation) and test **Ctrl+D** in Pi. Add the key locally on the destination; don't copy it through session sync. Quit Hex and turn off its launch at login if you don't want both tools running.

### Offline fallback

Follow the [Hex setup](pi-workstation.md#offline-dictation) on the desktop. Install Hex and Parakeet Unified English locally; `psync` doesn't carry apps, models, or settings.

To match the laptop, privately copy `~/.local/share/hex-handoff/` from the laptop to the same path on the desktop. Do not commit it or copy Hex's full data directory. The export contains selected preferences, the saved rewrite prompt, and vocabulary—not history or permissions. On the desktop:

```sh
hex model install parakeet_unified_en
hex start
hex settings apply ~/.local/share/hex-handoff/settings.json
hex labs on vocabulary-files
```

In Hex, open **Vocabulary → Import** and select `vocabulary.csv` from that folder. Confirm the GNOME permissions on the desktop when prompted. Test **Alt+M** twice in Pi: the left-side badge should show while recording, and the transcript should paste without submitting. Launch at login is off on the laptop; optionally run `hex launch-at-login on` on the desktop.

For the same blinking caret, set `cursor_shape beam`, `cursor_blink_interval 0.5`, and `cursor_stop_blinking_after 0` in Kitty's `~/.config/kitty/kitty.conf`, then reload Kitty's config. Restart Pi after applying the installer settings.

## Antigravity bridge (`xresume`, `aresume`, `async`, `agy -c`, dictation, and `pi-context-bridge`)

See [Antigravity workstation & bridge](agy-workstation.md) for the full feature table and setup details. After running `python3 scripts/apply-pi.py --apply`:

- **Shell hooks & commands:** `xresume` unifies both pickers (opens Pi by default; press `→` to switch to Antigravity and `←` back to Pi while preserving your query). `aresume` opens Antigravity directly (filtering out internal subagents, `/tmp` runs, and Pi-delegated `partner-mcp` workers), supports reversible archiving (`Ctrl+X` / `Alt+A`, `Alt+T` for partner/tmp), and `cd`s your shell to the resumed workspace on exit. `agy -c` pulls via `async` (when configured) and resumes the latest **human** Antigravity session in the current directory without landing in a Pi worker transcript.
- **Optional private Antigravity sync (`async`):** Link a separate private repo once per device with `async init OWNER/agy-sessions`, then `async pull` (with `agy` closed). Only human interactive conversation DBs (via SQLite online backup) and archive flags are synced; auth, settings, and Pi-delegated workers stay local.
- **Pi-to-Antigravity context skill:** `pi-context-bridge` and `document-workflows` are linked into `~/.gemini/config/skills/` by `apply-pi.py`. Ask Antigravity to grab or incrementally update your CWD context from Pi.
- **Fullscreen layout, dynamic tabs & Kitty `Ctrl+D` dictation:** `configs/agy-settings.snippet.json` enables `"altScreenMode": "always"` (keeping the prompt anchored at the bottom of the screen) and `bin/agy-title.py` (`agy(<working-folder>)` idle / `AGY(<working-folder>)` working for both the Kitty tab and window titlebar). `configs/kitty-agent.conf` sets padding, disables the tab bell icon (`bell_on_tab no`), and maps `Ctrl+D` → `F5` only when `agy` is focused. Reload Kitty (`Ctrl+Shift+F5`), and inside `agy` set `/settings` → **Voice Mode** → **Dictate** (and optionally `"live.toggle": []` in `/keybindings`).

## Usage dashboard

Pi packages are installed per machine. If `pi list` on the desktop doesn't show the pinned usage package, run:

```sh
pi install npm:@tmustier/pi-usage-extension@0.10.2
```

Run `/reload` if Pi is already open, then use `/usage` for day/week charts and model, thinking-level, and token breakdowns. See [optional usage reports](pi-workstation.md#optional-usage-reports) for standalone Antigravity reporting.

Verified the installer, session sync and extension tests, MCP bridge tests, and real Pi exits in Kitty using a throwaway Git remote. The summary and picker preview were also verified in Kitty with a local model fixture.
