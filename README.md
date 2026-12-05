# `local-tooling`

Portable context, scripts, config snippets, and setup automation for reproducing my local developer and AI-agent CLI environment across Linux machines (desktop ↔ laptop).

Everything in this repository is **public-safe**: no API keys, tokens, credentials, machine-specific trusted workspace lists, or hardcoded home paths.

---

## Pi setup

Use [the Pi workstation guide](docs/pi-migration.md) for the daily workflow and clean-machine setup. Preview with `python3 scripts/apply-pi.py --dry-run`, then run it with `--apply`. This sets up Pi without rewriting the legacy Codex environment below.

## Legacy and shared tooling

| Component | Path in this repo | Installed target |
| :--- | :--- | :--- |
| **Antigravity (`agy`) custom status line** | `bin/agy-statusline.py` | `~/.local/bin/agy-statusline.py` + `statusLine` in `~/.gemini/antigravity-cli/settings.json` |
| **Codex CLI TUI status line & preferences** | `configs/codex-config.snippet.toml` | Merged into `~/.codex/config.toml` |
| **Cross-model partner MCP wiring** | `configs/agy-mcp.template.json` & `configs/codex-config.snippet.toml` | `~/.gemini/config/mcp_config.json` & `~/.codex/config.toml` (points to `~/dev/partner-mcp`) |
| **Cross-model partner skills** | `skills/agy-partner/`, `skills/codex-partner/` | `~/.codex/skills/agy-partner`, `~/.gemini/config/skills/codex-partner` |
| **Deep research skill** | `skills/deep-research/` | `~/.agents/skills/deep-research` |
| **Readline Ctrl+Arrow word navigation** | `configs/inputrc` | Merged into `~/.inputrc` |
| **ChatGPT desktop app-menu guard** | `bin/chatgpt-desktop-launcher` | Optional: `~/.local/bin/chatgpt-desktop-launcher` (only when `/usr/bin/chatgpt` is installed) |
| **Full tooling & companion-repo map** | `docs/tooling-inventory.md` | Context for humans and agents replicating the full setup |
| **Idempotent installer & checker** | `scripts/apply.py` | Checks drift (`--check`), previews (`--dry-run`), or applies (`--apply`) |

---

## Legacy Codex / Antigravity setup on a new machine

```bash
git clone https://github.com/mdel2424/local-tooling.git ~/dev/local-tooling
cd ~/dev/local-tooling

# 1. Inspect what is already set up vs. missing on this machine
python3 scripts/apply.py --check

# 2. Preview changes without touching any files
python3 scripts/apply.py --dry-run

# 3. Apply scripts, skills, and safe config merges (backs up modified configs as *.bak)
python3 scripts/apply.py --apply
```

Or simply open Codex or Antigravity inside `~/dev/local-tooling` and ask it to follow [`AGENTS.md`](AGENTS.md) to bring the machine in sync.

---

## Companion Repositories (Installed Separately)

These live in their own repositories rather than being vendored here:

| Tool | Repository | Local path | Purpose |
| :--- | :--- | :--- | :--- |
| **`csync` + `codex-sync-setup`** | `https://github.com/mdel2424/agent-context.git` | `~/.agent-context` | Git-backed cross-device sync for `~/.codex/sessions` (via your **private** sessions repo) |
| **`cresume`** | `https://github.com/mdel2424/cresume.git` | `~/dev/cresume` → `~/.local/bin/cresume` | Interactive `fzf` thread picker used by `csync resume` |
| **`partner-mcp`** | `https://github.com/mdel2424/partner-mcp.git` | `~/dev/partner-mcp` | Bidirectional read-only review/critique & delegation MCP between Codex and Antigravity |
| **`codex-charge-send`** | `https://github.com/mdel2424/codex-charge-send.git` | `~/dev/codex-charge-send` → `~/.local/bin/chargesend` | Custom Codex CLI patch (`chargesend`) |

See [`docs/tooling-inventory.md`](docs/tooling-inventory.md) for the complete list of companion repos, optional third-party skills (`design-taste-frontend`), `t3` remote control notes, and the core CLI toolchain (`uv`, `gh`, `git-lfs`, `git-filter-repo`, `fzf`, `zstd`).

---

## Antigravity Status Line Details

`bin/agy-statusline.py` reads Antigravity CLI's status JSON on stdin and prints a responsive, color-coded bar with:
- Agent state icon (`idle`, `thinking`, `working`, `tool_use`, `reviewing`, `error`), active model, cycle mode, and sandbox badge
- Compact working directory + git branch & dirty marker (`*`), active subagent/task counts
- Context window progress bar + `%` + window size, active quota buckets with reset countdowns, token totals (`↑` / `↓`), and estimated cost
- Automatically compacts on narrow terminals (`< 85` columns) or wraps cleanly onto two lines; supports `--metrics-only` if stacked under the built-in status line.

Quick smoke test:
```bash
echo '{"model":{"display_name":"Model"},"agent_state":"idle","context_window":{"used_percentage":24.5,"context_window_size":200000,"total_input_tokens":12400,"total_output_tokens":3100}}' \
  | python3 bin/agy-statusline.py
```

---

## Tests

```bash
python3 -m unittest discover -s tests -v
```
