# Sync the parent shell working directory to the workspace resumed by xresume (Pi or Antigravity).
if ! typeset -f xresume >/dev/null 2>&1 && ! alias xresume >/dev/null 2>&1; then
    function xresume {
        local handoff target exit_code=0 temp_root=${TMPDIR:-/tmp}
        [[ $temp_root == /* ]] || temp_root="$PWD/$temp_root"
        if ! handoff=$(mktemp -d "$temp_root/xresume.XXXXXXXX"); then
            command xresume "$@"
            return $?
        fi

        XRESUME_CWD_FILE="$handoff/cwd" command xresume "$@" || exit_code=$?
        if [ "$exit_code" -eq 0 ] && [ -f "$handoff/cwd" ] &&
            IFS= read -r -d '' target < "$handoff/cwd" && [[ $target == /* && $target != "$PWD" ]]; then
            CDPATH= builtin cd -- "$target" || exit_code=$?
        fi
        command rm -f -- "$handoff/cwd"
        command rmdir -- "$handoff"
        return "$exit_code"
    }
fi
