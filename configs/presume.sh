# See the workspace Pi was actually using after the executable and its sync worker return.
if ! typeset -f presume >/dev/null 2>&1 && ! alias presume >/dev/null 2>&1; then
    function presume {
        local handoff target exit_code=0 temp_root=${TMPDIR:-/tmp}
        [[ $temp_root == /* ]] || temp_root="$PWD/$temp_root"
        if ! handoff=$(mktemp -d "$temp_root/presume.XXXXXXXX"); then
            command presume "$@"
            return $?
        fi

        PSYNC_PRESUME_CWD_FILE="$handoff/cwd" command presume "$@" || exit_code=$?
        if [ "$exit_code" -eq 0 ] && [ -f "$handoff/cwd" ] &&
            IFS= read -r -d '' target < "$handoff/cwd" && [[ $target == /* && $target != "$PWD" ]]; then
            CDPATH= builtin cd -- "$target" || exit_code=$?
        fi
        command rm -f -- "$handoff/cwd"
        command rmdir -- "$handoff"
        return "$exit_code"
    }
fi
