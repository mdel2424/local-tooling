---
name: pi-context-bridge
description: >-
  Bridge conversation context from local Pi (and Codex) sessions for the current working directory
  into Antigravity. Use whenever the user asks to grab, load, pull, read, check, sync, bridge, or
  update context from Pi or Codex for this workspace — both when starting a new Antigravity session
  and when continuing an existing session to pull incremental updates from Pi.
---

# Pi Context Bridge

Pull context from local Pi sessions (`~/.pi/agent/sessions`) — or Codex sessions (`~/.codex/sessions`) as a fallback — for the active working directory into the current Antigravity conversation.

## Helper Script

Run [extract_pi_context.py](./scripts/extract_pi_context.py) from the workspace or any path. It is read-only and works inside the standard sandbox.

## Mode 1: Fresh Session Load ("grab CWD context from Pi")

1. Extract the most recent session for the current working directory:
   ```bash
   python3 ~/dev/local-tooling/skills/pi-context-bridge/scripts/extract_pi_context.py --cwd "<CWD>" --turns 8
   ```
   - If no exact match exists, retry with `--include-parents` (for example, when Pi was started in `$HOME` while editing a subdirectory repo) or `--source codex` if the user explicitly refers to Codex CLI sessions.
   - To inspect multiple candidate sessions first, pass `--list`.
2. Review the output:
   - Active session path, model, and last activity timestamp.
   - Recent user requests, assistant responses, edited files, compaction summaries, and any `aborted`/`error` stop reasons or failing tool calls.
3. If the session mentions uncommitted work in a Git repository, optionally run read-only `git status --short` in that repo to verify current disk state against the transcript.
4. Reply concisely with:
   - What was completed (including commit hashes or key files).
   - What is currently in progress, blocked, or aborted.
   - A compact **Pi sync watermark** line containing the exact `--session <path> --after-line <N>` cursor returned by the script so future updates in this Antigravity session can pull only the delta.

## Mode 2: Continuing Session Update ("update / sync this context from Pi")

1. Locate the most recent **Pi sync watermark** (`--session <path> --after-line <N>`) from earlier in this Antigravity conversation.
2. Check if a newer session file appeared in the same CWD by running `--list --cwd "<CWD>"` when unsure; otherwise pull only new entries since the watermark:
   ```bash
   python3 ~/dev/local-tooling/skills/pi-context-bridge/scripts/extract_pi_context.py --session "<SESSION_PATH>" --after-line <N>
   ```
   - If no line watermark is in conversation history, use `--after-ts "<ISO_TIMESTAMP>"` from the previous bridge turn, or fall back to `--cwd "<CWD>" --turns 4`.
3. Bridge only the **delta** into this conversation:
   - Summarize what changed in Pi since the last sync (new prompts, edits, test outcomes, commits, or aborts).
   - Note any conflicts or overlap with changes already made in this Antigravity session.
   - Record the updated **Pi sync watermark** (`--session <path> --after-line <NEW_N>`).

## Guardrails

- Never copy secrets, API keys, or auth tokens from session logs into replies or commits.
- Never commit raw Pi/Codex transcripts into project repositories.
- Do not modify Pi session files; treat `~/.pi/agent/sessions` and `~/.codex/sessions` as strictly read-only.
