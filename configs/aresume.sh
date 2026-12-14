# Keep Antigravity's same-workspace launch and sync behavior.
# Use xresume to pick a session across workspaces.
if ! typeset -f agy >/dev/null 2>&1 && ! alias agy >/dev/null 2>&1; then
    function agy {
        if [ -z "${AGYSYNC_DISABLE:-}" ] && [ -t 0 ] && [ -t 1 ] && command -v async >/dev/null 2>&1; then
            command async _launch-agy "$@"
        else
            command agy "$@"
        fi
    }
fi
