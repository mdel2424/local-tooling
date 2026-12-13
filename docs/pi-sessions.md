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
- `presume` lists sessions by most recent work first, showing the name, a short summary, the last message you sent, and when work last happened. The highlighted row's full summary appears below. Enter opens it in its recorded workspace; Esc leaves without opening a session. On `/quit`, the Bash/Zsh shell returns in the workspace Pi was using. Use `--cwd-only` to limit the list or `--native` for Pi's own picker. If `fzf` is unavailable, Pi's picker is used.
- Press **Alt+A** in `presume` to switch between active and archived sessions. **Ctrl+X** hides the highlighted session or restores it from the archive. `presume --archived` opens the archive directly. This only affects `presume`; Pi's `-c` and `--resume` still see the session.
- Press **Alt+C** in `presume`, or run `presume --codex`, to browse Codex history. Pi reads local Codex sessions, backups, and the `~/dev/codex-sessions` checkout (override with `PRESUME_CODEX_DIR`). Enter opens an editable handoff in a new Pi session in the current directory. The draft uses bounded conversation excerpts, not tool logs; review it before sending. Browsing doesn't upload or import Codex history. Update the Git checkout separately.
- Pi defaults unnamed interactive sessions to the working folder's name and keeps explicit `/name` values. Older sessions show an excerpt until Pi saves a summary. After a completed turn, the session model can refresh the summary in the background (at most once a minute per open session). Only short user and assistant text excerpts are sent, not tool logs or attachments. The summary is saved in the transcript and syncs with it. For excerpts only, set `PI_NO_SESSION_SUMMARY=1`.
- Pi shows Git download progress before opening. The last wrapped session to exit pushes after Pi stops writing; `/quit` waits and shows Git upload progress. Closing a Kitty tab or window leaves a detached process to finish it. Check `~/.pi/agent/sessions/.git/psync-terminal-close.log` after closing the terminal. A hard kill cannot save anything Pi hasn't written to disk.
- `psync status`, `psync pull [--stash]`, and `psync push` are for maintenance. Pull and push show verbose Git output and a summary. After a network failure or machine shutdown, retry `psync push` with Pi closed. If the same session was edited on both devices, both Git versions are kept and sync stops for manual resolution.

Sync uses Pi's default workspace-grouped storage under `~/.pi/agent/sessions` (or the same layout under `PI_CODING_AGENT_DIR`). Scripted invocations, explicit `--agent-dir`/`--session-dir` overrides, and `PSYNC_DISABLE=1 pi` bypass sync. Avoid using alternate storage configured in Pi settings with this workflow. Don't leave an unwrapped writer open while syncing, and edit each session on only one machine at a time. Files over 95 MiB aren't pushed; move large sessions outside the sync directory after Pi exits rather than truncating them. Local picker deletion doesn't remove the transcript from Git history.
