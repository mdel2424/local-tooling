#!/usr/bin/env bash
# Reload Kitty terminal configuration (palette, margins, padding, tab bar, keymaps)
# and validate Antigravity UI scripts (statusline + title) without quitting agy.
set -euo pipefail

echo "=== Kitty config reload ==="
if command -v kitty >/dev/null 2>&1; then
    if [ -r "$HOME/.config/kitty/kitty.conf" ]; then
        kitty +runpy 'from kitty.config import load_config; load_config()' >/dev/null
        echo "Validated ~/.config/kitty/kitty.conf"
    fi
    pids=$(pgrep -x kitty || true)
    if [ -n "$pids" ]; then
        kill -SIGUSR1 $pids
        echo "Sent SIGUSR1 to Kitty process(es): $(echo "$pids" | tr '\n' ' ')"
    else
        echo "No running Kitty process found to signal."
    fi
else
    echo "Kitty not installed on PATH."
fi

echo "=== Antigravity UI helpers ==="
for helper in "$HOME/.local/bin/agy-statusline.py" "$HOME/.local/bin/agy-title.py"; do
    if [ -x "$helper" ]; then
        sample='{"agent_state":"idle","cwd":"'"$PWD"'","conversation_title":"Reload Check","terminal_width":100}'
        out=$(printf '%s' "$sample" | "$helper" 2>&1)
        echo "OK $(basename "$helper"): $out"
    else
        echo "MISSING or non-executable: $helper"
    fi
done
