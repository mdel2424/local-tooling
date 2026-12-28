import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts/apply-pi.py"


class PiInstallTests(unittest.TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.agent = self.home / ".pi/agent"
        self.agent.mkdir(parents=True)
        self.bin = self.home / ".local/bin"
        self.bin.mkdir(parents=True)
        self.agy = self.home / ".gemini/config/mcp_config.json"
        self.agy.parent.mkdir(parents=True)
        self.agy.write_text(json.dumps({"mcpServers": {"unrelated": {"command": "fixture"}}}))
        partner = self.home / "dev/partner-mcp"
        (partner / "src/partner_mcp").mkdir(parents=True)
        (partner / "pyproject.toml").touch()
        (partner / "src/partner_mcp/server_pi.py").touch()

    def invoke(self, flag, check=True):
        return subprocess.run([sys.executable, str(SCRIPT), "--home", str(self.home), flag],
                              check=check, text=True, capture_output=True).stdout

    def test_migrates_known_links_preserves_settings_and_is_idempotent(self):
        cfg = self.agent / "settings.json"
        defaults = {"defaultProvider": "some-other-provider", "terminal": {"trueColor": False}}
        cfg.write_text(json.dumps(defaults))
        managed = self.agent / "bin/pi"
        managed.parent.mkdir()
        managed.write_text("managed launcher")
        (self.bin / "pi").symlink_to(managed)
        context = self.home / ".agent-context"
        (self.bin / "psync").symlink_to(context / "tools/psync")
        (self.agent / "skills").mkdir()
        skill = self.agent / "skills/pi-sync-setup"
        skill.symlink_to(context / "skills/pi-sync-setup")
        note = self.agent / "AGENTS.md"
        note.write_text("Private local instructions")
        inputrc = self.home / ".inputrc"
        inputrc.write_text("set bell-style none")
        for name in (".bashrc", ".zshrc"):
            (self.home / name).write_text("# existing shell config")

        (self.agent / "keybindings.json").write_text('{"app.tools.expand":["ctrl+o"],"app.exit":[]}')
        (self.bin / "presume").symlink_to(ROOT / "tools/psync")
        (self.bin / "aresume").symlink_to(ROOT / "tools/aresume")
        with (self.home / ".bashrc").open("a") as rc:
            rc.write('\nif [ -r "$HOME/.config/agent-sync/presume.sh" ]; then . "$HOME/.config/agent-sync/presume.sh"; fi\n')
        self.assertIn("[plan]", self.invoke("--dry-run"))
        self.assertTrue((self.bin / "presume").is_symlink())
        self.assertEqual((self.bin / "pi").resolve(), managed)
        self.assertEqual(json.loads(cfg.read_text()), defaults)
        self.invoke("--apply")
        for name in ("pi", "psync"):
            self.assertEqual((self.bin / name).resolve(), ROOT / "tools/psync")
        for name in ("presume", "aresume"):
            self.assertFalse((self.bin / name).exists())
            self.assertFalse((self.bin / name).is_symlink())
        self.assertEqual((self.bin / "xresume").resolve(), ROOT / "tools/xresume")
        self.assertEqual((self.bin / "async").resolve(), ROOT / "tools/async")
        self.assertEqual((self.bin / "agy-title.py").resolve(), ROOT / "bin/agy-title.py")
        self.assertEqual((self.home / ".gemini/config/skills/pi-context-bridge").resolve(), ROOT / "skills/pi-context-bridge")
        self.assertEqual((self.home / ".gemini/config/skills/document-workflows").resolve(), ROOT / "skills/document-workflows")
        self.assertEqual(skill.resolve(), ROOT / "skills/pi-sync-setup")
        self.assertEqual(managed.read_text(), "managed launcher")
        self.assertEqual(note.read_text(), "Private local instructions")
        self.assertTrue(inputrc.read_text().startswith("set bell-style none\n"))
        self.assertFalse((self.home / ".config/agent-sync/presume.sh").exists())
        self.assertEqual((self.home / ".config/agent-sync/aresume.sh").resolve(), ROOT / "configs/aresume.sh")
        self.assertEqual((self.home / ".config/agent-sync/xresume.sh").resolve(), ROOT / "configs/xresume.sh")
        for name in (".bashrc", ".zshrc"):
            rc = (self.home / name).read_text()
            self.assertTrue(rc.startswith("# existing shell config\n"))
            self.assertNotIn('. "$HOME/.config/agent-sync/presume.sh"', rc)
            self.assertIn('. "$HOME/.config/agent-sync/aresume.sh"', rc)
            self.assertIn('. "$HOME/.config/agent-sync/xresume.sh"', rc)
        self.assertEqual(json.loads(cfg.read_text()), {
            **defaults, "defaultThinkingLevel": "high", "showHardwareCursor": True,
            "terminal": {"trueColor": False},
            "compaction": {
                "modelOverrides": {
                    "openai-codex/gpt-6.2-sol": {"reserveTokens": 250000, "keepRecentTokens": 24000},
                    "rtx5080/Qwen4-35B-A3B": {"reserveTokens": 32768, "keepRecentTokens": 16384},
                    "rtx5080/Qwen4-35B-A3B-Uncensored-IQ3_XS": {"reserveTokens": 12288, "keepRecentTokens": 8192},
                    "rtx5080/Ternary-Bonsai-2.5-27B": {"reserveTokens": 20480, "keepRecentTokens": 8192},
                },
            },
        })
        keys = json.loads((self.agent / "keybindings.json").read_text())
        self.assertEqual(keys["app.thinking.toggle"], [])
        self.assertEqual(keys["app.tools.expand"], ["ctrl+alt+o"])
        self.assertEqual(keys["app.message.copy"], ["ctrl+o", "ctrl+x"])
        self.assertEqual(keys["app.exit"], [])
        self.assertIn("pageUp", keys["tui.altScreen.previousPrompt"])
        self.assertIn("pageDown", keys["tui.altScreen.nextPrompt"])
        self.assertEqual((self.home / ".config/kitty/agent-palette.conf").resolve(), ROOT / "configs/kitty-agent.conf")
        self.assertTrue((self.agent / "extensions/transcript-view.ts").is_file())
        self.assertEqual((self.agent / "extensions/reading-view.ts").resolve(), ROOT / "pi/reading-view.ts")
        self.assertTrue((self.agent / "extensions/hex-dictation-status.ts").is_symlink())
        self.assertEqual(set(json.loads(self.agy.read_text())["mcpServers"]), {"pi-partner", "unrelated"})
        self.assertNotIn("[installed]", self.invoke("--apply"))
        self.assertNotIn("[missing]", self.invoke("--check"))
        self.assertEqual(len(list(self.agent.glob("settings.json.before-pi-*.bak"))), 1)

    def test_presume_changes_parent_cwd_only_on_successful_resume(self):
        start = self.home / "start"
        start.mkdir()
        target = self.home / "work with spaces\nand a newline"
        target.mkdir()
        fake = self.bin / "presume"
        fake.write_text(f'''#!{sys.executable}
import os, sys
from pathlib import Path
if sys.argv[1] != 'cancel':
    Path(os.environ['PSYNC_PRESUME_CWD_FILE']).write_bytes(os.fsencode(os.environ['TARGET']) + b'\\0')
print('original stdout', end='')
sys.exit(42 if sys.argv[1] == 'fail' else 0)
''')
        fake.chmod(0o700)
        env = {**os.environ, "PATH": f"{self.bin}:{os.environ['PATH']}", "PRESUME_HOOK": str(ROOT / "configs/presume.sh"),
               "TARGET": str(target), "TMPDIR": str(self.home)}
        for shell in filter(None, (shutil.which("bash"), shutil.which("zsh"))):
            for mode, cwd, code in [("open", target, 0), ("cancel", start, 0), ("fail", start, 42)]:
                result = subprocess.run([shell, "-c", '. "$PRESUME_HOOK"; presume "$1"; rc=$?; printf "\\0%s\\0%s" "$PWD" "$rc"',
                                         "test", mode], cwd=start, env=env, capture_output=True, check=True, timeout=8)
                self.assertEqual(result.stdout.split(b"\0"), [b"original stdout", os.fsencode(cwd), str(code).encode()])
                self.assertFalse(list(self.home.glob("presume.*")))

    def test_keeps_unrelated_executable(self):
        pi = self.bin / "pi"
        pi.write_text("custom launcher")
        self.assertIn("[conflict]", self.invoke("--apply", check=False))
        self.assertEqual(pi.read_text(), "custom launcher")
