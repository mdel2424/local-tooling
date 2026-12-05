import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

SCRIPT = Path(__file__).resolve().parents[1] / "scripts/apply-pi.py"


class PiInstallTests(unittest.TestCase):
    def test_preview_and_idempotent_apply_preserve_legacy_and_user_settings(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            agent = home / ".pi/agent"
            agent.mkdir(parents=True)
            cfg = agent / "settings.json"
            defaults = {"defaultProvider": "some-other-provider", "terminal": {"trueColor": False}}
            cfg.write_text(json.dumps(defaults))
            codex = home / ".codex"
            codex.mkdir()
            note = codex / "AGENTS.md"
            note.write_text(f"Read `{codex}/skills/design-taste-frontend/SKILL.md`.\n")
            for name in ("design-taste-frontend", "diagram-design"):
                folder = codex / "skills" / name
                folder.mkdir(parents=True)
                (folder / "SKILL.md").write_text("fixture")
            legacy = note.read_bytes()
            context = home / ".agent-context"
            (context / "tools").mkdir(parents=True)
            for tool in ("psync", "codex-to-pi"):
                (context / "tools" / tool).touch()
            (context / "skills/pi-sync-setup").mkdir(parents=True)
            partner = home / "dev/partner-mcp"
            (partner / "src/partner_mcp").mkdir(parents=True)
            (partner / "pyproject.toml").touch()
            (partner / "src/partner_mcp/server_pi.py").touch()
            agy = home / ".gemini/config/mcp_config.json"
            agy.parent.mkdir(parents=True)
            agy.write_text(json.dumps({"mcpServers": {"codex-partner": {"command": "fixture"}}}))

            def invoke(flag):
                return subprocess.run([sys.executable, str(SCRIPT), "--home", str(home), flag],
                                      check=True, text=True, capture_output=True).stdout

            self.assertIn("[plan]", invoke("--dry-run"))
            self.assertFalse((agent / "AGENTS.md").exists())
            self.assertEqual(json.loads(cfg.read_text()), defaults)
            invoke("--apply")
            self.assertEqual(note.read_bytes(), legacy)
            self.assertNotIn(".codex", (agent / "AGENTS.md").read_text())
            self.assertEqual(json.loads(cfg.read_text()), {
                **defaults, "defaultThinkingLevel": "high", "terminal": {"trueColor": False, "showTerminalProgress": True},
            })
            self.assertEqual(set(json.loads(agy.read_text())["mcpServers"]), {"pi-partner", "codex-partner"})
            self.assertTrue((agent / "skills/diagram-design/SKILL.md").is_file())
            self.assertFalse((agent / "skills/diagram-design").is_symlink())
            self.assertNotIn("[installed]", invoke("--apply"))
            self.assertNotIn("[missing]", invoke("--check"))
            self.assertEqual(len(list(agent.glob("settings.json.before-pi-*.bak"))), 1)


if __name__ == "__main__":
    unittest.main()
