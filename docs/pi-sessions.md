# Private Pi session sync

Run the [workstation installer](pi-workstation.md), install `gh`, then authenticate with `gh auth login` and `gh auth setup-git`.

Choose a **separate, private GitHub repository** for transcripts, initially empty. Review what you are willing to share before the first upload: transcripts can include prompts, file contents, and tool output. Never use a public repo, your tooling repo, or an existing archive from another harness. Keep auth, settings, quota caches, and trust files local.

```sh
psync init OWNER/pi-sessions  # Verifies privacy; does not upload
psync pull
```

## Archive sync

Both devices need the updated tooling and the same private Pi sessions repo. Existing hidden sessions migrate automatically. The picker saves changes locally, syncs them when it closes, and fetches archive flags before it opens. The `presume-archive` branch holds only hashed session keys and hide/restore flags; it does not change `main` or any transcript.

`psync archive-sync` retries offline changes or refreshes the archive without touching transcripts, even while Pi is running. Without a configured remote, archiving stays local. If two devices change the same flag at the same revision offline, restore wins.

## Daily use

- `pi` starts in the current directory. `pi -c` continues this directory's latest session. Both pull before opening when possible.
- `xresume` lists sessions by recorded work time, not filesystem modification time. Pi previews the last user message on the branch it will resume. The Antigravity tab uses the synced preview unless newer local work exists. Older dates are shown in UTC. Enter opens the selected session, and Esc cancels. Right switches to Antigravity and Left returns to Pi. `--cwd-only` limits the list to this workspace. The picker requires `fzf`.
- Press **Alt+A** in `xresume`’s Pi tab to switch between active Pi sessions and the shared archive of Pi and Codex history. **Ctrl+X** archives or restores Pi rows only. **Enter** resumes a Pi row or starts a new Pi session in the current directory and submits the selected Codex handoff as the first message (passed via a private inherited file descriptor, never in `argv`). `xresume --archived` opens the archive; **Alt+C** or `xresume --codex` filters to Codex. Nothing is deleted.
- `psync codex-archive` saves local Codex rollouts and checked-out backups in `~/.local/share/presume/codex`, outside Pi's Git sync. It preserves the source files and the picker deduplicates sessions by ID. `psync codex-pull` first fast-forwards the clean `main` branch of the private Codex checkout (`~/dev/codex-sessions`, override with `PRESUME_CODEX_DIR`), then saves the result. This does not push to GitHub.
- `psync codex-handoffs` builds and refreshes one private (`0600`), validated local handoff artifact per unique archived Codex session in `~/.local/share/presume/codex-handoffs`, offline and outside Pi's Git sync (use `--force` to rebuild unchanged entries). It uses deterministic conversation excerpts from modern and legacy Codex schemas, excludes system/developer wrappers, commentary, reasoning, and tool logs, and records a fallback when no conversation text is recoverable. Cached handoffs populate the archive's summary and last-message previews; missing or stale handoffs are also generated on demand when you select a Codex row.
- Pi defaults unnamed interactive sessions to the working folder's name and keeps explicit `/name` values. Older sessions show an excerpt until Pi saves a summary. After a completed turn, the session model can refresh the summary in the background (at most once a minute per open session). Only short user and assistant text excerpts are sent, not tool logs or attachments. The summary is saved in the transcript and syncs with it. For excerpts only, set `PI_NO_SESSION_SUMMARY=1`.
- Pi shows Git download progress before opening. The last wrapped session to exit pushes after Pi stops writing; `/quit` waits and shows Git upload progress. Closing a Kitty tab or window leaves a detached process to finish it. Check `~/.pi/agent/sessions/.git/psync-terminal-close.log` after closing the terminal. A hard kill cannot save anything Pi hasn't written to disk.
- `psync status`, `psync pull [--stash]`, and `psync push` are for maintenance. Pull and push show verbose Git output and a summary. After a network failure or machine shutdown, retry `psync push` with Pi closed. If the same session was edited on both devices, sync keeps the complete version with the latest recorded conversation work, not the newest checkout or background summary. The other version is saved locally under `~/.pi/agent/session-conflicts/` on the resolving machine; neither transcript is stitched together. Both versions also remain in private Git history. `psync pull` remains fast-forward only; use `psync push` with Pi closed to reconcile divergence.

Sync uses Pi's default workspace-grouped storage under `~/.pi/agent/sessions` (or the same layout under `PI_CODING_AGENT_DIR`). Scripted invocations, explicit `--agent-dir`/`--session-dir` overrides, and `PSYNC_DISABLE=1 pi` bypass sync. Avoid using alternate storage configured in Pi settings with this workflow. Don't leave an unwrapped writer open while syncing, and edit each session on only one machine at a time. Files over 95 MiB aren't pushed; move large sessions outside the sync directory after Pi exits rather than truncating them. Local picker deletion doesn't remove the transcript from Git history.
