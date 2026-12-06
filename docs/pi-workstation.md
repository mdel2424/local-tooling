# Pi workstation setup

Install Pi, Python 3, Git, and `fzf`. Sign in to your preferred model provider with Pi. Clone this repo and, for bidirectional Antigravity review, `partner-mcp` (with `agy` and `uv` installed):

```sh
git clone https://github.com/mdel2424/local-tooling.git ~/dev/local-tooling
git clone https://github.com/mdel2424/partner-mcp.git ~/dev/partner-mcp
cd ~/dev/local-tooling
python3 scripts/apply-pi.py --dry-run
python3 scripts/apply-pi.py --apply
python3 scripts/apply-pi.py --check
pi mcp list
```

Put `~/.local/bin` first on `PATH` and open a new shell (or run `hash -r` after correcting `PATH` in Bash). `command -v pi` should report `~/.local/bin/pi`. The launcher leaves Pi's managed executable alone and supports alternate installs via `PSYNC_PI_BIN=/path/to/pi`. If an update replaces the installed symlink, rerun the installer.

The installer fills missing settings, links shared skills, and adds Readline bindings. It adds a Bash/Zsh hook so `/quit` after `presume` leaves the shell in the resumed workspace. Open a new shell or run `source ~/.config/agent-sync/presume.sh` to load the hook in an existing one. It keeps personal Pi instructions and settings intact and backs up JSON before editing. Install external skills such as `design-taste-frontend` separately. Keep the default model or change it with `/model`.

| Command | What it does |
|---|---|
| `pi` | Start a new session in the current directory |
| `pi -c` | Continue the latest session in the current directory |
| `presume` | Search across projects by session name, summary, or last message |
| `presume --cwd-only` / `presume --native` | Restrict the search to this directory or use Pi's own picker |
| `presume --archived` | Browse hidden sessions; use Ctrl+X to hide or restore in either view |

[Set up private session sync](pi-sessions.md) once per machine. `pi --supervised` confirms model-issued tool calls other than built-in file inspection; it is not an OS sandbox. Use `/review` for independent review. The terminal title is `π(working-folder)` when idle and `Π(working-folder)` while Pi is working. The Pi footer shows context and token totals, model and effort, and ChatGPT and AGY quotas when available.

In fullscreen Pi, the top line pins the user prompt for the part of the transcript you're reading. **Page Up/Down** jump between messages; **Alt+Page Up/Down** scroll by page. **Ctrl+O** expands or collapses tool details, and clicking a finished tool row expands just that row. **Ctrl+T** toggles thinking blocks.

Fresh installs leave terminal progress off. If Kitty still shows a busy glyph before the title on an existing install, set **Terminal progress** to `false` in Pi's `/settings`.

## `/btw` side conversations

`/btw` is a separate Pi package, not installed by `apply-pi.py`. To match this workstation, check `pi list` and install the pinned package if it is missing:

```sh
pi install npm:@luxass/pi-btw@0.2.3
```

Start Pi or run `/reload`, then try `/btw <question>`.

## Offline dictation

MicMe is optional and installed per machine, not by `apply-pi.py`. On Ubuntu, install FFmpeg and [`whisper.cpp`](https://github.com/ggml-org/whisper.cpp) if they are missing:

```sh
sudo apt install ffmpeg whisper.cpp
```

If your distro doesn't package `whisper.cpp`, [build it from source](https://github.com/ggml-org/whisper.cpp#quick-start) and put `whisper-cli` on `PATH`. On Linux, MicMe uses FFmpeg's PulseAudio input, which also works with PipeWire's PulseAudio compatibility service.

Check `pi list` and install the pinned package if missing. From the `local-tooling` checkout, download and verify the English `base.en` model and copy the starter config only if you don't already have one:

```sh
pi install npm:@senad-d/micme@0.5.2
(
  set -eu
  model_dir="$HOME/.cache/whisper.cpp"
  mkdir -p "$model_dir" "$HOME/.pi/agent"
  if [ ! -f "$model_dir/ggml-base.en.bin" ]; then
    tmp=$(mktemp "$model_dir/.ggml-base.en.bin.XXXXXXXX")
    trap 'rm -f "$tmp"' EXIT
    curl -fsSL --retry 2 -o "$tmp" \
      'https://huggingface.co/ggerganov/whisper.cpp/resolve/5359861c739e955e79d9a303bcbc70fb988958b1/ggml-base.en.bin?download=true'
    printf '%s  %s\n' a03779c86df3323075f5e796cb2ce5029f00ec8869eee3fdfb897afe36c6d002 "$tmp" | sha256sum -c -
    mv "$tmp" "$model_dir/ggml-base.en.bin"
  fi
  config="$HOME/.pi/agent/micme.json"
  if [ ! -e "$config" ] && [ ! -L "$config" ]; then
    install -m 600 configs/micme.example.json "$config"
  fi
)
```

Run `/reload`, then tap **Alt+M** to start and again to stop. Review the transcript before pressing **Enter**. MicMe transcribes locally; only the submitted prompt goes to Pi's configured model. If needed, use `/micme conf` to choose the microphone or change **Transcription → ASR model**. `base.en` is faster than `small.en`, but can miss more technical terms.

If you use [Hex](https://github.com/anomalyco/hex) with `hex` on `PATH`, `apply-pi.py` links a Pi extension that shows **● Recording** and **Transcribing…** in the footer. It reads local capture status only; Hex still handles the microphone and paste.

## Optional usage reports

- **Pi, including ChatGPT models used through Pi:** install [`@tmustier/pi-usage-extension`](https://www.npmjs.com/package/@tmustier/pi-usage-extension) with `pi install npm:@tmustier/pi-usage-extension@0.10.2`. Start Pi or run `/reload`, then open `/usage`. Switch between Today and This Week for charts; group by provider, model, or thinking level. The table shows input, output, and cache tokens.
- **Pi and standalone Antigravity together:** [Tokscale](https://github.com/junhoyeo/tokscale) reads local Pi and Antigravity CLI history. After installing it separately, run `tokscale --offline --client pi,antigravity-cli`. It reports tokens by time and model, but effort attribution depends on what each client logged.

These reports count recorded tokens; `/quota` and `agy usage` show remaining account quota and resets, not what each conversation consumed.
