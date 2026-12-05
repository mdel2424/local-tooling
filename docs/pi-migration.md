# Pi workstation setup

Pi is the everyday harness. The existing provider stays selected; `high` is the default for new sessions. Add another provider with `/login`, choose any configured model with `/model`, and use `Ctrl+P` to cycle your scoped models. Nothing in the default setup requires the Codex CLI for new Pi sessions.

## Set up or update a machine

Install Pi and sign in to your preferred provider. Check out `local-tooling`, `partner-mcp` and `agent-context` at `~/dev/local-tooling`, `~/dev/partner-mcp`, and `~/.agent-context` respectively. Use versions containing the Pi migration files.

```sh
cd ~/dev/local-tooling
python3 scripts/apply-pi.py --dry-run
python3 scripts/apply-pi.py --apply
pi mcp list
```

The installer only fills missing settings, creates links, and copies local Codex preferences/design assets when Pi doesn't already have them. It backs up modified JSON as `*.before-pi-*.bak` and does not write to Codex. It adds `pi-partner` alongside the old partner in AGY. On a new host without Codex, restore your personal `AGENTS.md` and the two external design skills from a trusted copy; they are not vendored. Run `pi update` to update Pi and `pi auth check --provider openai-codex` to check ChatGPT sign-in without printing credentials.

## Everyday workflows

| Previously | In Pi |
| --- | --- |
| `codex` / `csync codex` | `psync codex` opens Pi scoped to ChatGPT Codex models. `psync pi` uses Pi's configured model defaults. Both push on exit once you opt in to [private session sync](https://github.com/mdel2424/agent-context/blob/main/docs/pi-sessions.md). |
| `cresume` / `csync resume` | `psync resume` searches session names and last sent messages across projects with `fzf`; use `--cwd-only` to limit the list. `psync resume --native`, `pi --resume`, and Pi's `/resume` use the built-in picker (Tab for all projects). Pi restores the saved working directory. |
| Existing Codex thread | `codex-to-pi /path/to/rollout.jsonl[.zst]`, then open the resulting path with `pi --session`. A bounded visible-chat excerpt only, not tool state; originals still open with `cresume`. |
| ChargeSend / per-turn effort | `Shift+Tab` changes thinking for the current session without changing the default; select the desired level before Enter and switch back afterward. `pi --thinking high` sets the startup level for one invocation. No hold/release patch. |
| Steer / queue | Enter steers while Pi is working; `Alt+Enter` queues a follow-up and `Alt+Up` restores queued text. `Ctrl+T` toggles thinking display, `Ctrl+O` tool detail. |
| Status, title, keep awake | The footer shows the project, Git branch, context, and token totals, with model/effort and Codex and AGY Gemini quotas right-aligned. Pi keeps its built-in working indicator. Kitty keeps using the project title. `Ctrl+Alt+F` searches the Pi transcript. `PI_NO_IDLE_INHIBIT=1` disables Linux idle inhibition. |
| Independent review and delegation | Pi uses AGY for a quick, text-only second opinion by default when helpful: collaborate on alternatives or challenge a risky decision. `/review` applies the same rule to substantial diffs. File-backed review, web research, and delegation still ask for approval; `--supervised` also confirms quick consults. In AGY, ask for `pi-partner` to use Pi instead of Codex. |
| Deep research | `/skill:deep-research`; in Pi, independent AGY research tracks use parallel calls with approval. Verify citations separately. No browser/search access is assumed when AGY is unavailable. |
| Document and diagram tools | `/skill:document-workflows` uses local PDF/Office tools. The installed design skills keep all their assets. Pi displays images and Mermaid. `/review` and the partner cover the independent review workflow. |

For interactive oversight start `pi --supervised` (or `psync pi --supervised`). This confirms model-issued tool calls other than built-in file inspection. It is **not** Codex's sandbox or auto-review policy and not a filesystem or network boundary. Pi project trust controls resource loading, not shell permissions. Use a VM/container with only the needed workspace mounted for untrusted work. Old Codex trust lists, command allow rules, tokens and app state were not imported.

## Quota footer

Quota readouts sit to the right of the model and reasoning effort. At narrower terminal widths they wrap to right-aligned rows. `5h 82%/3h15m` means 82% remaining, resetting in about 3h15m. `~` marks a reading older than five minutes; `due` means the last reported reset time passed but a new quota has not been reported. `/quota` refreshes AGY and shows the latest exact reset times available. Codex figures come from normal Pi replies (the first launch has no numbers until the provider sends them); AGY uses `agy usage --json` at startup and about every five minutes. `PI_NO_AGY_USAGE=1` or `pi --offline` disables AGY background queries. The small quota caches are stored locally in the Pi agent directory, outside the synced transcripts.

## Still separate

- **Browser, computer-use, `node_repl`, and desktop artifacts:** The proprietary Codex app/plugin runtime wasn't copied. For browser QA, use the project's Playwright tests or configure a reviewed browser MCP with a fresh browser profile. Don't give unattended tools a logged-in browser by default. Pi's codemode is available for tool orchestration (`pi --tools +codemode`); it is not a desktop automation REPL. Use local office tools, preview output, and review documents for injection.
- **T3 mobile:** The running T3 service was left unchanged; no verified Pi provider exists in this installation. For the Pi TUI remotely, use SSH over a trusted private connection and `tmux new -A -s pi` on the host (install tmux separately). This does not migrate T3 threads or start a new remote service.
- **Private history:** A Pi sync remote was not created or linked automatically. Use a separate private repository (never the Codex sessions repo), review local transcripts, and configure each computer with the [Pi sync guide](https://github.com/mdel2424/agent-context/blob/main/docs/pi-sessions.md) (local copy: `~/.agent-context/docs/pi-sessions.md`).
