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

If either checkout is missing, use the [workstation setup guide](pi-workstation.md). The installer repoints known old links but leaves unrelated files alone; resolve any reported conflicts before retiring the old checkout. In a new terminal, `command -v pi` and `command -v presume` should resolve to `~/.local/bin`. `pi --version` should still report the installed Pi release, and `pi mcp list` should show `agy-partner` connected. Use `/reload` in sessions already open on the desktop. In an existing Bash/Zsh shell, run `source ~/.config/agent-sync/presume.sh` so `presume` can return to the resumed workspace on quit.

Install the [pinned `/btw` package](pi-workstation.md#btw-side-conversations) separately if `pi list` doesn't show it. If the `π(working-folder)` tab title still has a busy glyph in front, open Pi's `/settings` and set **Terminal progress** to `false`.

Once the new links work, move a clean `~/.agent-context` checkout to Trash or to a local archive. Check for old shell aliases or links into that checkout first. Do not remove existing session archives, auth files, or trust settings as part of this migration.

## Resume work

Use `/quit` on the source machine before resuming the same session on the desktop. If session sync is already set up, run `psync pull` with Pi closed. Otherwise follow the [private session sync guide](pi-sessions.md) and link the existing private Pi sessions repo. Do not copy or publish the agent directory.

- `pi` starts here; `pi -c` continues the latest session here; `presume` searches across workspaces. Ctrl+X hides a session; `presume --archived` lets you restore it with the same key. With both machines updated, `psync archive-sync` brings hides and restores across without modifying transcripts.
- Fullscreen Pi pins the relevant prompt at the top. Page Up/Down jump between messages and Ctrl+O expands compact tool output. On existing installs, use Ctrl+T to hide thinking blocks if they're still visible.
- The picker shows **Name · Summary · Last message · Worked on**. The highlighted entry's full summary appears below. Unnamed sessions use the working folder's name. Summaries are stored in the session and refresh in the background; set `PI_NO_SESSION_SUMMARY=1` for excerpts only.
- `/quit` syncs when the last wrapped Pi exits. For a Kitty tab or window close, the detached worker finishes after Pi exits. If sync fails, check `.git/psync-terminal-close.log` in the sessions directory, then retry `psync push` with Pi closed.

## Offline dictation

Follow the [MicMe setup](pi-workstation.md#offline-dictation) on the desktop. Install the pinned package and the faster `base.en` model locally; `psync` doesn't carry packages, models, or settings. Run `/reload`, then tap **Alt+M** to start and again to stop. Review the transcript before sending.

## Usage dashboard

Pi packages are installed per machine. If `pi list` on the desktop doesn't show the pinned usage package, run:

```sh
pi install npm:@tmustier/pi-usage-extension@0.10.2
```

Run `/reload` if Pi is already open, then use `/usage` for day/week charts and model, thinking-level, and token breakdowns. See [optional usage reports](pi-workstation.md#optional-usage-reports) for standalone Antigravity reporting.

Verified the installer, session sync and extension tests, MCP bridge tests, and real Pi exits in Kitty using a throwaway Git remote. The summary and picker preview were also verified in Kitty with a local model fixture.
