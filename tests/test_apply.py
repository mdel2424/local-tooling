"""Unit tests for agy-statusline.py and scripts/apply.py (isolated temp HOME)."""

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
APPLY = REPO_ROOT / "scripts" / "apply.py"
STATUSLINE = REPO_ROOT / "bin" / "agy-statusline.py"


class LocalToolingTests(unittest.TestCase):
    def test_statusline_renders_full_and_metrics_only(self):
        payload = json.dumps({
            "model": {"display_name": "TestModel"},
            "agent_state": "working",
            "cycle_mode": "plan",
            "sandbox": {"enabled": True},
            "workspace": {"current_dir": "/tmp/demo"},
            "vcs": {"branch": "main", "dirty": True},
            "terminal_width": 120,
            "context_window": {
                "used_percentage": 42.5,
                "context_window_size": 200000,
                "total_input_tokens": 12500,
                "total_output_tokens": 3400,
            },
            "cost": {"total_usd": 0.12, "estimated": True},
        })
        full = subprocess.run(
            [sys.executable, str(STATUSLINE)],
            input=payload,
            capture_output=True,
            text=True,
            check=True,
        ).stdout
        self.assertIn("TestModel", full)
        self.assertIn("42.5%", full)
        self.assertIn("main", full)

        metrics = subprocess.run(
            [sys.executable, str(STATUSLINE), "--metrics-only"],
            input=payload,
            capture_output=True,
            text=True,
            check=True,
        ).stdout
        self.assertIn("42.5%", metrics)
        self.assertNotIn("TestModel", metrics)

    def test_apply_is_idempotent_and_preserves_existing_configs(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            # Pre-populate existing AGY settings with unrelated keys
            agy_settings = home / ".gemini" / "antigravity-cli" / "settings.json"
            agy_settings.parent.mkdir(parents=True)
            agy_settings.write_text(json.dumps({"model": "KeepMe", "trustedWorkspaces": ["/keep"]}))

            # Pre-populate existing Codex config with trusted project
            codex_cfg = home / ".codex" / "config.toml"
            codex_cfg.parent.mkdir(parents=True)
            codex_cfg.write_text('model = "custom"\n\n[projects."/keep"]\ntrust_level = "trusted"\n')

            # Dry-run should not touch files
            subprocess.run(
                [sys.executable, str(APPLY), "--dry-run", "--home", str(home)],
                capture_output=True,
                text=True,
                check=True,
            )
            self.assertFalse((home / ".local" / "bin" / "agy-statusline.py").exists())

            # Apply should install symlinks & merge cleanly
            subprocess.run(
                [sys.executable, str(APPLY), "--apply", "--home", str(home)],
                capture_output=True,
                text=True,
                check=True,
            )
            self.assertTrue((home / ".local" / "bin" / "agy-statusline.py").is_symlink())
            self.assertTrue((home / ".codex" / "skills" / "agy-partner").is_symlink())
            self.assertTrue((home / ".gemini" / "config" / "skills" / "codex-partner").is_symlink())
            self.assertTrue((home / ".agents" / "skills" / "deep-research").is_symlink())

            merged_agy = json.loads(agy_settings.read_text())
            self.assertEqual(merged_agy["model"], "KeepMe")
            self.assertEqual(merged_agy["trustedWorkspaces"], ["/keep"])
            self.assertEqual(merged_agy["statusLine"]["command"], "~/.local/bin/agy-statusline.py")

            merged_mcp = json.loads((home / ".gemini" / "config" / "mcp_config.json").read_text())
            self.assertIn(str(home / "dev" / "partner-mcp"), merged_mcp["mcpServers"]["codex-partner"]["args"])

            merged_codex = codex_cfg.read_text()
            self.assertIn('[projects."/keep"]', merged_codex)
            self.assertIn("[tui]", merged_codex)
            self.assertIn("[mcp_servers.agy-partner]", merged_codex)
            self.assertIn(str(home / "dev" / "partner-mcp"), merged_codex)

            # Second --check should report zero [missing] items
            check = subprocess.run(
                [sys.executable, str(APPLY), "--check", "--home", str(home)],
                capture_output=True,
                text=True,
                check=True,
            ).stdout
            self.assertNotIn("[missing]", check)


if __name__ == "__main__":
    unittest.main()
