---
name: pi-sync-setup
description: Set up or troubleshoot private Git-backed Pi session sync with pi, presume, and psync.
---

Follow [the Pi session sync guide](../../docs/pi-sessions.md). Install the commands with `python3 scripts/apply-pi.py --apply` from the repository root.

- Session JSONL contains prompts, file contents, and tool output. Get explicit confirmation before creating the **separate private** GitHub repository or uploading transcripts for the first time. Never sync the whole agent directory.
- Run `psync init OWNER/pi-sessions`, then `psync pull` before the first push. This links in place without deleting files. Review candidate transcripts before uploading them.
- Use `pi` for a new session, `pi -c` to continue in this directory, or `presume` to search all projects. On quit or terminal close, the last wrapped session pushes after Pi exits. If it fails, check `.git/psync-terminal-close.log` in the sessions repo and retry `psync push` with Pi closed.
- `psync archive-sync` syncs `presume` hide/restore flags separately from transcripts, even when Pi is open. Use the same private session repo and updated tooling on both devices.
