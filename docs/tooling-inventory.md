# Local Tooling Inventory & Machine Setup Context

This document captures the full set of custom CLI tools, agent integrations, skills, and quality-of-life tweaks configured on the primary Ubuntu workstation so any secondary machine (e.g., laptop) can reproduce the same environment cleanly.

---

## Pi (primary harness)

See [Pi workstation setup](pi-migration.md) for the installer, workflow replacements, and remaining differences. The tools below also support the legacy Codex setup.

## 1. Antigravity CLI (`agy`)

- **Binary:** Installed via the official Antigravity CLI installer at `~/.local/bin/agy`.
- **Custom Status Line:**
  - Script: `bin/agy-statusline.py` → symlinked to `~/.local/bin/agy-statusline.py`.
  - Config in `~/.gemini/antigravity-cli/settings.json`:
    ```json
    "statusLine": {
      "type": "command",
      "command": "~/.local/bin/agy-statusline.py"
    }
    ```
  - Optional stacked mode: pass `--metrics-only` and set `"stack_with_default": true` to display usage metrics below Antigravity's default status line.
- **Cross-Model Codex Partner MCP (`codex-partner`):**
  - Config in `~/.gemini/config/mcp_config.json` (see `configs/agy-mcp.template.json`): runs `uv run --directory "$HOME/dev/partner-mcp" partner-mcp-codex`.
  - Companion skill: `skills/codex-partner/SKILL.md` → `~/.gemini/config/skills/codex-partner/SKILL.md`.
- **Per-machine only (do not sync via this repo):** `trustedWorkspaces`, `permissions.allow`, and `brain/` conversation transcripts.

---

## 2. Codex CLI (`codex`)

- **Custom TUI Status Line & Preferences (`~/.codex/config.toml`):**
  - Defined in `configs/codex-config.snippet.toml`:
    - `model_reasoning_effort = "high"`
    - `approvals_reviewer = "auto_review"`
    - `[tui]`: `terminal_title = ["project-name"]`, colorized `status_line = ["model-with-reasoning", "current-dir", "five-hour-limit", "weekly-limit", "run-state"]`, `resume_cwd = "session"`
    - `[notice]`: `hide_rate_limit_model_nudge = true`
    - `[features]`: `prevent_idle_sleep = true`
    - `[desktop]`: `followUpQueueMode = "steer"`, `conversationDetailMode = "STEPS_PROSE"`
- **Cross-Model Antigravity Partner MCP (`agy-partner`):**
  - Config in `~/.codex/config.toml`:
    ```toml
    [mcp_servers.agy-partner]
    command = "uv"
    args = ["run", "--directory", "<HOME>/dev/partner-mcp", "partner-mcp-agy"]
    tool_timeout_sec = 600
    default_tools_approval_mode = "approve"
    ```
  - Companion skill: `skills/agy-partner/SKILL.md` → `~/.codex/skills/agy-partner/SKILL.md`.
- **Per-machine only (do not sync via this repo):** `auth.json`, `[projects.*]` trust levels, `[marketplaces.*]` / `[plugins.*]` local cache paths, and SQLite state DBs.

---

## 3. Cross-Device Codex Session Sync (`csync` + `cresume`)

- **`csync` & `codex-sync-setup` skill:**
  - Repo: `https://github.com/mdel2424/agent-context.git` cloned at `~/.agent-context`.
  - Symlinks:
    - `~/.local/bin/csync` → `~/.agent-context/tools/csync`
    - `~/.agents/skills/codex-sync-setup` → `~/.agent-context/skills/codex-sync-setup`
    - `~/.codex/skills/codex-sync-setup` → `~/.agent-context/skills/codex-sync-setup`
  - Syncs `~/.codex/sessions` against a **private** user-owned Git repo (`<user>/codex-sessions`), labeled per host in `~/.config/agent-sync/machine-name` (`desktop` / `laptop`).
  - Usage: `csync codex`, `csync resume`, `csync status`, `csync pull [--stash]`, `csync push`.
- **`cresume`:**
  - Repo: `https://github.com/mdel2424/cresume.git` (cloned at `~/dev/cresume`, installed via `./install.sh` to `~/.local/bin/cresume`).
  - Requires `fzf`, `python3`, and optionally `zstd` (for compressed `.jsonl.zst` rollouts).

---

## 4. Custom Codex CLI Patch (`chargesend`)

- Repo: `https://github.com/mdel2424/codex-charge-send.git` (cloned at `~/dev/codex-charge-send`).
- Builds a patched Codex CLI binary installed under `~/.local/lib/chargesend/...` with launcher `~/.local/bin/chargesend`.
- Follow the repository's README / `skills/chargesend-update/SKILL.md` to build or update on a new machine.

---

## 5. Shared Agent Skills

| Skill | Location | Source |
| :--- | :--- | :--- |
| `agy-partner` | `~/.codex/skills/agy-partner` | This repo (`skills/agy-partner/`) |
| `codex-partner` | `~/.gemini/config/skills/codex-partner` | This repo (`skills/codex-partner/`) |
| `deep-research` | `~/.agents/skills/deep-research` | This repo (`skills/deep-research/`) |
| `codex-sync-setup` | `~/.agents/skills/codex-sync-setup` & `~/.codex/skills/codex-sync-setup` | `~/.agent-context/skills/codex-sync-setup` |
| `design-taste-frontend` | `~/.agents/skills/design-taste-frontend` | External (`tasteskill 2.5.1`, ~40 MB; installed separately, not vendored here) |

---

## 6. Shell, Desktop & Remote-Control QoL

- **Readline word navigation (`~/.inputrc`):** `configs/inputrc` enables `Ctrl+Left` / `Ctrl+Right` word jumping (`\e[1;5D`, `\e[1;5C`).
- **PATH & language toolchains (`~/.bashrc` / `~/.profile`):**
  - `~/.local/bin` prepended to `PATH`
  - `uv` / `uvx` (Python package/tool manager, Python 3.12+)
  - `nvm` (Node.js 22+ / 24 LTS)
  - `rustup` / Cargo (`~/.cargo/env`)
  - Go (`$(go env GOPATH)/bin`)
- **Core CLI utilities:** `gh` (GitHub CLI + `gh auth setup-git`), `git-lfs`, `git-filter-repo` (`uv tool install git-filter-repo`), `fzf`, `zstd`, `flock` (`util-linux`).
- **ChatGPT desktop launcher guard (`bin/chatgpt-desktop-launcher`):** Optional wrapper installed at `~/.local/bin/chatgpt-desktop-launcher` when `/usr/bin/chatgpt` is present, blocking unintended file/URL arguments from desktop openers.
- **T3 Code (`t3`, optional Android remote control):** Installed separately under `~/.t3` with launcher `~/.local/bin/t3`. Keep permission mode set to **Supervised** in the T3 app so commands and edits require explicit approval.

---

## 7. Laptop Sync Checklist

1. Clone this repo to `~/dev/local-tooling` and run `python3 scripts/apply.py --check`.
2. Run `python3 scripts/apply.py --apply` to install `agy-statusline.py`, `inputrc`, skills, and config merges.
3. Clone companion repos as needed:
   - `git clone https://github.com/mdel2424/agent-context.git ~/.agent-context` (and follow `codex-sync-setup`)
   - `git clone https://github.com/mdel2424/cresume.git ~/dev/cresume && (cd ~/dev/cresume && ./install.sh)`
   - `git clone https://github.com/mdel2424/partner-mcp.git ~/dev/partner-mcp`
   - `git clone https://github.com/mdel2424/codex-charge-send.git ~/dev/codex-charge-send` (optional)
4. Re-run `python3 scripts/apply.py --check` to confirm everything resolves cleanly.
