# Agent Setup Playbook (`local-tooling`)

Use this repository when the user asks to replicate, audit, or update their local CLI/agent tooling on a machine (for example, bringing a laptop in sync with the desktop).

## Safety Rules

1. **Never commit secrets, tokens, auth files, or private workspace paths** to this repository. Keep `~/.codex/auth.json`, `~/.codex/sessions/`, trusted workspace lists (`[projects.*]` / `trustedWorkspaces`), and machine-specific runtime paths local to each host.
2. **Never clobber existing local configs.** Always preview with `python3 scripts/apply.py --check` or `--dry-run`, and preserve unrelated keys in `~/.gemini/antigravity-cli/settings.json`, `~/.gemini/config/mcp_config.json`, `~/.codex/config.toml`, and `~/.inputrc`.
3. **Never touch `~/.codex/sessions/` directly during tooling setup.** Use the `codex-sync-setup` skill from `~/.agent-context` for session-repo setup.

## Syncing a Pi machine

Follow [the Pi guide](docs/pi-migration.md). Preview with `python3 scripts/apply-pi.py --dry-run`, apply with `--apply`, then check with `--check` and `pi mcp list`. Keep existing Codex data intact. Session syncing requires separate opt-in and a verified private Pi repository; see `~/.agent-context/skills/pi-sync-setup/SKILL.md`.

## Legacy Codex / Antigravity setup

1. Pull the latest changes in `~/dev/local-tooling`:
   ```bash
   git -C ~/dev/local-tooling pull --ff-only
   ```
2. Audit current machine state:
   ```bash
   python3 ~/dev/local-tooling/scripts/apply.py --check
   ```
3. Apply safe symlinks and config merges:
   ```bash
   python3 ~/dev/local-tooling/scripts/apply.py --apply
   ```
4. If `--check` reports missing Codex `[tui]` keys inside an already-existing `[tui]` section of `~/.codex/config.toml`, review `configs/codex-config.snippet.toml` and merge only the missing keys without altering existing `[projects.*]`, `[marketplaces.*]`, or `[plugins.*]` entries.
5. Check companion repos reported as missing by `--check` (`partner-mcp`, `cresume`, `agent-context`, `codex-charge-send`) and clone/install any the user wants on this host (see `docs/tooling-inventory.md`).
6. Verify `~/.local/bin` is on `PATH` and run:
   ```bash
   python3 -m unittest discover -s ~/dev/local-tooling/tests -v
   ```

## Updating This Repo After Changing Local Tooling

When you customize a script (such as `agy-statusline.py`), a shared skill, or a portable CLI config on one machine:
1. Edit the source file inside `~/dev/local-tooling` (since installed scripts/skills are symlinked back here, local changes take effect immediately).
2. Keep `docs/tooling-inventory.md` accurate if a new tool or companion repo is added.
3. Run `python3 -m unittest discover -s tests -v` and double-check `git diff` for any hardcoded `/home/<user>` paths or secrets before committing and pushing.
