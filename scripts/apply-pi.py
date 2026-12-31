#!/usr/bin/env python3
"""Install the portable Pi and Antigravity setup without overwriting existing preferences."""

import argparse
import json
import os
from pathlib import Path
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]
PRESUME_SOURCE = 'if [ -r "$HOME/.config/agent-sync/presume.sh" ]; then . "$HOME/.config/agent-sync/presume.sh"; fi'
ARESUME_SOURCE = 'if [ -r "$HOME/.config/agent-sync/aresume.sh" ]; then . "$HOME/.config/agent-sync/aresume.sh"; fi'
XRESUME_SOURCE = 'if [ -r "$HOME/.config/agent-sync/xresume.sh" ]; then . "$HOME/.config/agent-sync/xresume.sh"; fi'


class Installer:
    def __init__(self, home, mode):
        self.home = home
        self.mode = mode
        self.agent = home / ".pi/agent"
        self.incomplete = False

    def report(self, state, path, reason=""):
        print(f"[{state}] {path}" + (f" ({reason})" if reason else ""))
        if state in {"missing", "skip", "conflict"}:
            self.incomplete = True

    def add(self, path, operation):
        if self.mode == "apply":
            path.parent.mkdir(parents=True, exist_ok=True)
            operation()
            self.report("installed", path)
        else:
            self.report("plan" if self.mode == "dry-run" else "missing", path)

    def link(self, source, path, *, replace=None):
        current = path.resolve() if path.is_symlink() else None
        if not source.exists():
            self.report("skip", path, f"source not installed: {source}")
        elif current == source.resolve():
            self.report("ok", path)
        elif replace is not None and current == replace.resolve():
            def relink():
                with tempfile.TemporaryDirectory(dir=path.parent) as tmp:
                    link = Path(tmp) / path.name
                    link.symlink_to(source, target_is_directory=source.is_dir())
                    os.replace(link, path)
            self.add(path, relink)
        elif path.exists() or path.is_symlink():
            self.report("conflict", path, "existing entry kept")
        else:
            self.add(path, lambda: path.symlink_to(source, target_is_directory=source.is_dir()))

    def json_defaults(self, path, defaults, *, replace_defaults=None):
        existing = {}
        if path.is_symlink():
            self.report("conflict", path, "config symlink kept")
            return
        if path.exists():
            try:
                existing = json.loads(path.read_text())
            except (ValueError, OSError) as exc:
                self.report("conflict", path, f"unreadable JSON: {exc}")
                return
        if not isinstance(existing, dict):
            self.report("conflict", path, "expected a JSON object")
            return

        def merge(target, source, prefix=""):
            changed = False
            for key, val in source.items():
                if key not in target:
                    target[key] = val
                    changed = True
                elif key in {"mcpServers", "terminal", "compaction", "modelOverrides"} and isinstance(target[key], dict):
                    changed = merge(target[key], val, f"{key}.") or changed
                elif target[key] != val:
                    self.report("kept", path, f"existing {prefix}{key}")
            return changed

        migrated = False
        for key, previous in (replace_defaults or {}).items():
            if existing.get(key) in previous:
                existing[key] = defaults[key]
                migrated = True
        if not (merge(existing, defaults) or migrated):
            self.report("ok", path)
            return

        def write():
            if path.exists():
                # Keep distinct backups; these are machine-local and may contain private settings.
                with tempfile.NamedTemporaryFile(prefix=path.name + ".before-pi-", suffix=".bak", dir=path.parent, delete=False) as backup:
                    backup.write(path.read_bytes())
            with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", prefix=".apply-pi-", dir=path.parent, delete=False) as out:
                json.dump(existing, out, indent=2)
                out.write("\n")
            os.replace(out.name, path)

        self.add(path, write)

    def patch_btw(self):
        package = self.agent / "npm/node_modules/@luxass/pi-btw"
        metadata = package / "package.json"
        if not metadata.is_file():
            return  # /btw is optional.
        try:
            version = json.loads(metadata.read_text()).get("version")
        except (OSError, ValueError, AttributeError):
            self.report("conflict", package, "could not read package version")
            return
        if version != "0.2.3":
            self.report("kept", package, f"clipboard patch applies only to 0.2.3, not {version}")
            return

        patch = ROOT / "patches/pi-btw-0.2.3-copy.patch"

        def apply(*args):
            return subprocess.run(["git", "apply", *args, str(patch)], cwd=package, capture_output=True)

        if apply("--check", "--reverse").returncode == 0:
            self.report("ok", package, "popup clipboard patch")
        elif apply("--check").returncode != 0:
            self.report("conflict", package, "popup clipboard patch does not apply; existing files kept")
        elif self.mode == "apply" and apply().returncode != 0:
            self.report("conflict", package, "could not install popup clipboard patch")
        else:
            self.report({"apply": "installed", "dry-run": "plan", "check": "missing"}[self.mode],
                        package, "popup clipboard patch")

    def retire_link(self, path, source):
        if path.is_symlink() and path.resolve() == source.resolve():
            self.add(path, path.unlink)
        elif path.exists() or path.is_symlink():
            self.report("kept", path, "unmanaged command or hook")

    def append_lines(self, path, wanted, *, symlink_reason, remove=()):
        if path.is_symlink():
            self.report("kept", path, symlink_reason)
            return
        text = path.read_text() if path.exists() else ""
        filtered = "".join(line for line in text.splitlines(keepends=True) if line.rstrip("\r\n") not in remove)
        missing = [line for line in wanted if line and line not in filtered.splitlines()]
        if not missing and filtered == text:
            self.report("ok", path)
            return

        def append():
            suffix = ("\n" if filtered and not filtered.endswith("\n") else "") + "\n".join(missing) + "\n" if missing else ""
            path.write_text(filtered + suffix)

        self.add(path, append)

    def install(self, *, desktop=False):
        home, agent = self.home, self.agent
        local_bin = home / ".local/bin"
        self.link(ROOT / "configs/kitty-agent.conf", home / ".config/kitty/agent-palette.conf")
        self.link(ROOT / "bin/agy-statusline.py", local_bin / "agy-statusline.py")
        self.link(ROOT / "bin/agy-title.py", local_bin / "agy-title.py")
        if desktop or Path("/usr/bin/chatgpt").is_file():
            self.link(ROOT / "bin/chatgpt-desktop-launcher", local_bin / "chatgpt-desktop-launcher")
        self.append_lines(home / ".inputrc", (ROOT / "configs/inputrc").read_text().splitlines(),
                          symlink_reason="custom Readline config symlink")
        self.json_defaults(home / ".gemini/antigravity-cli/settings.json",
                           json.loads((ROOT / "configs/agy-settings.snippet.json").read_text()))
        self.json_defaults(agent / "settings.json", {
            "defaultThinkingLevel": "high", "showHardwareCursor": True,
            "compaction": {
                "modelOverrides": {
                    # gpt-6.2-sol has a 500k window with a 2x pricing tier above 272k tokens; compact at 250k.
                    "openai-codex/gpt-6.2-sol": {"reserveTokens": 250000, "keepRecentTokens": 24000},
                    "rtx5080/Qwen4-35B-A3B": {"reserveTokens": 32768, "keepRecentTokens": 16384},
                    "rtx5080/Qwen4-35B-A3B-Uncensored-IQ3_XS": {"reserveTokens": 12288, "keepRecentTokens": 8192},
                    "rtx5080/Ternary-Bonsai-2.5-27B": {"reserveTokens": 20480, "keepRecentTokens": 8192},
                },
            },
        })
        self.json_defaults(agent / "keybindings.json", {
            "app.thinking.toggle": [], "app.tools.expand": ["ctrl+alt+o"],
            "app.message.copy": ["ctrl+o", "ctrl+x"],
            "tui.altScreen.search": ["ctrl+shift+f", "ctrl+alt+f"],
            "tui.altScreen.pageUp": ["alt+pageUp"], "tui.altScreen.pageDown": ["alt+pageDown"],
            "tui.altScreen.previousPrompt": ["pageUp", "ctrl+shift+up"],
            "tui.altScreen.nextPrompt": ["pageDown", "ctrl+shift+down"],
        }, replace_defaults={"app.tools.expand": (["ctrl+t", "ctrl+o"], ["ctrl+o"], "ctrl+o")})
        self.link(ROOT / "skills/deep-research", home / ".agents/skills/deep-research")
        self.link(ROOT / "skills/pi-context-bridge", home / ".agents/skills/pi-context-bridge")
        self.link(ROOT / "skills/pi-context-bridge", home / ".gemini/config/skills/pi-context-bridge")
        self.link(ROOT / "skills/document-workflows", home / ".gemini/config/skills/document-workflows")
        self.link(ROOT / "skills/agy-partner", agent / "skills/agy-partner")
        self.link(ROOT / "skills/document-workflows", agent / "skills/document-workflows")
        for extension in ("pi-workflow.ts", "quota-status.ts", "session-summary.ts", "transcript-view.ts", "reading-view.ts", "hex-dictation-status.ts", "work-plan.ts", "project-push.ts", "turn-finished-ping.ts"):
            self.link(ROOT / "pi" / extension, agent / "extensions" / extension)
        self.patch_btw()
        self.link(ROOT / "pi/graphite.json", agent / "themes/graphite.json")
        self.link(ROOT / "pi/review.md", agent / "prompts/review.md")
        self.link(ROOT / "tools/psync", local_bin / "pi", replace=agent / "bin/pi")
        self.retire_link(local_bin / "presume", ROOT / "tools/psync")
        self.retire_link(local_bin / "aresume", ROOT / "tools/aresume")
        self.link(ROOT / "tools/xresume", local_bin / "xresume")
        self.link(ROOT / "tools/async", local_bin / "async")
        self.retire_link(home / ".config/agent-sync/presume.sh", ROOT / "configs/presume.sh")
        self.link(ROOT / "configs/aresume.sh", home / ".config/agent-sync/aresume.sh")
        self.link(ROOT / "configs/xresume.sh", home / ".config/agent-sync/xresume.sh")
        shells = [home / ".bashrc"]
        if (home / ".zshrc").exists() or Path(os.environ.get("SHELL", "")).name == "zsh":
            shells.append(home / ".zshrc")
        for rc in shells:
            self.append_lines(rc, [ARESUME_SOURCE, XRESUME_SOURCE], remove=(PRESUME_SOURCE,),
                              symlink_reason="source ~/.config/agent-sync/{aresume,xresume}.sh manually")
        self.link(ROOT / "tools/psync", local_bin / "psync", replace=home / ".agent-context/tools/psync")
        self.link(ROOT / "skills/pi-sync-setup", agent / "skills/pi-sync-setup",
                  replace=home / ".agent-context/skills/pi-sync-setup")

        partner = home / "dev/partner-mcp"
        if (partner / "pyproject.toml").is_file():
            args = ["run", "--locked", "--directory", str(partner)]
            self.json_defaults(agent / "mcp.json", {"mcpServers": {"agy-partner": {
                "command": "uv", "args": [*args, "partner-mcp-agy"], "timeout": 620, "exposure": "direct",
                "description": "Independent Antigravity review, research, and scoped delegation."}}})
            if (partner / "src/partner_mcp/server_pi.py").is_file():
                self.json_defaults(home / ".gemini/config/mcp_config.json", {"mcpServers": {"pi-partner": {
                    "command": "uv", "args": [*args, "partner-mcp-pi"], "disabled": False}}})
                self.link(ROOT / "skills/pi-partner", home / ".gemini/config/skills/pi-partner")
            else:
                self.report("skip", partner, "update partner-mcp to enable AGY → Pi")
        else:
            self.report("skip", partner, "clone partner-mcp to enable the bridge")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--apply", action="store_true")
    modes.add_argument("--check", action="store_true")
    modes.add_argument("--dry-run", action="store_true")
    parser.add_argument("--home", type=Path, default=Path.home())
    parser.add_argument("--include-desktop-launcher", action="store_true", help="Also link the optional desktop launcher")
    args = parser.parse_args()
    installer = Installer(args.home.resolve(), "apply" if args.apply else "dry-run" if args.dry_run else "check")
    installer.install(desktop=args.include_desktop_launcher)
    return int(installer.incomplete and not args.dry_run)


if __name__ == "__main__":
    raise SystemExit(main())
