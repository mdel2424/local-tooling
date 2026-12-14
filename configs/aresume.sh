# Antigravity shell hooks:
# 1. `aresume`: interactive cross-workspace picker with parent-shell CWD sync and optional `async` pull/push.
# 2. `agy`: pulls from `async` when configured and makes `agy -c` resume the latest human session in $PWD
#    (skipping Pi-delegated, worker, read-only, handoff, and /tmp automated sessions).
if ! typeset -f aresume >/dev/null 2>&1 && ! alias aresume >/dev/null 2>&1; then
    function aresume {
        local handoff target exit_code=0 temp_root=${TMPDIR:-/tmp}
        [[ $temp_root == /* ]] || temp_root="$PWD/$temp_root"
        if ! handoff=$(mktemp -d "$temp_root/aresume.XXXXXXXX"); then
            if command -v async >/dev/null 2>&1; then
                command async _launch-aresume "$@"
            else
                command aresume "$@"
            fi
            return $?
        fi

        if command -v async >/dev/null 2>&1; then
            ARESUME_CWD_FILE="$handoff/cwd" command async _launch-aresume "$@" || exit_code=$?
        else
            ARESUME_CWD_FILE="$handoff/cwd" command aresume "$@" || exit_code=$?
        fi
        if [ "$exit_code" -eq 0 ] && [ -f "$handoff/cwd" ] &&
            IFS= read -r -d '' target < "$handoff/cwd" && [[ $target == /* && $target != "$PWD" ]]; then
            CDPATH= builtin cd -- "$target" || exit_code=$?
        fi
        command rm -f -- "$handoff/cwd"
        command rmdir -- "$handoff"
        return "$exit_code"
    }
fi

if ! typeset -f agy >/dev/null 2>&1 && ! alias agy >/dev/null 2>&1; then
    function agy {
        if [ -z "${AGYSYNC_DISABLE:-}" ] && [ -t 0 ] && [ -t 1 ] && command -v async >/dev/null 2>&1; then
            command async _launch-agy "$@"
        else
            command agy "$@"
        fi
    }
fi
