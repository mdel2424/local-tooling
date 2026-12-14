---
name: reload
description: >-
  Reload Kitty terminal configuration (colors, margins, padding, tab bar, keymaps) and validate
  Antigravity UI helper scripts (statusline and dynamic title) live without exiting Antigravity.
  Use whenever the user runs /reload or asks to reload terminal UI, Kitty config, or keybindings.
---

# Reload Terminal & Antigravity UI (`/reload`)

Reload Kitty and verify Antigravity's dynamic UI scripts in place without quitting the current Antigravity session.

## Procedure

1. Run [reload_ui.sh](./scripts/reload_ui.sh) outside the sandbox (`BypassSandbox: true`, because signaling running Kitty processes via `SIGUSR1` and reading `~/.config/kitty/kitty.conf` require host process access):
   ```bash
   bash ~/dev/local-tooling/skills/reload/scripts/reload_ui.sh
   ```
2. Report concisely:
   - Whether Kitty reloaded cleanly (`SIGUSR1` sent and `kitty.conf` validated).
   - That `agy-statusline.py` and `agy-title.py` validated and take effect live on the next state update.
   - **Antigravity CLI note:** Antigravity CLI does not expose an in-process `/reload` RPC for its own startup-only settings (`altScreenMode`, external edits to `~/.gemini/antigravity-cli/keybindings.json`). Changes made through `/config`, `/keybindings`, `/statusline`, or `/title` apply natively; for manual JSON edits to `settings.json` or `keybindings.json`, a quick `/exit` then `agy -c` reloads them and drops straight back into this exact session.
