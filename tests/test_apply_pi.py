import json
from pathlib import Path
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

        self.assertIn("[plan]", self.invoke("--dry-run"))
        self.assertEqual((self.bin / "pi").resolve(), managed)
        self.assertEqual(json.loads(cfg.read_text()), defaults)
        self.invoke("--apply")
        for name in ("pi", "psync", "presume"):
            self.assertEqual((self.bin / name).resolve(), ROOT / "tools/psync")
        self.assertEqual(skill.resolve(), ROOT / "skills/pi-sync-setup")
        self.assertEqual(managed.read_text(), "managed launcher")
        self.assertEqual(note.read_text(), "Private local instructions")
        self.assertTrue(inputrc.read_text().startswith("set bell-style none\n"))
        self.assertEqual(json.loads(cfg.read_text()), {
            **defaults, "defaultThinkingLevel": "high", "hideThinkingBlock": True,
            "terminal": {"trueColor": False, "showTerminalProgress": False},
        })
        keys = json.loads((self.agent / "keybindings.json").read_text())
        self.assertIn("pageUp", keys["tui.altScreen.previousPrompt"])
        self.assertIn("pageDown", keys["tui.altScreen.nextPrompt"])
        self.assertTrue((self.agent / "extensions/transcript-view.ts").is_file())
        self.assertEqual(set(json.loads(self.agy.read_text())["mcpServers"]), {"pi-partner", "unrelated"})
        self.assertNotIn("[installed]", self.invoke("--apply"))
        self.assertNotIn("[missing]", self.invoke("--check"))
        self.assertEqual(len(list(self.agent.glob("settings.json.before-pi-*.bak"))), 1)

    def test_keeps_unrelated_executable(self):
        pi = self.bin / "pi"
        pi.write_text("custom launcher")
        self.assertIn("[conflict]", self.invoke("--apply", check=False))
        self.assertEqual(pi.read_text(), "custom launcher")
