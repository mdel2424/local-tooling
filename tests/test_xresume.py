import importlib.machinery
import importlib.util
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "tools" / "xresume"
HOOK = ROOT / "configs" / "xresume.sh"


def load_module(name: str, path: Path):
    loader = importlib.machinery.SourceFileLoader(name, str(path))
    spec = importlib.util.spec_from_loader(name, loader)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    loader.exec_module(mod)
    return mod


class XresumeTests(unittest.TestCase):
    def setUp(self):
        self.xmod = load_module("xresume_mod", SCRIPT)
        self.amod = load_module("aresume_for_x", ROOT / "tools" / "aresume")
        self.tmp = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.pi_agent = self.tmp / "pi-agent"
        self.pi_sessions = self.pi_agent / "sessions"
        (self.pi_sessions / "--home-example-proj--").mkdir(parents=True)
        self.agy_dir = self.tmp / "agy-cli"
        (self.agy_dir / "cache").mkdir(parents=True)
        (self.agy_dir / "brain").mkdir(parents=True)
        self.agy_db = self.tmp / "aresume-archive.sqlite3"

        # Seed one Pi session and one Antigravity session.
        pi_file = self.pi_sessions / "--home-example-proj--" / "2026-12-13T20-00-00-000Z_pi-1.jsonl"
        pi_file.write_text(
            json.dumps({"type": "session", "version": 3, "id": "pi-1", "timestamp": "2026-12-13T20:00:00Z", "cwd": "/home/example/proj"}) + "\n"
            + json.dumps({"type": "session_info", "name": "pi-proj"}) + "\n"
            + json.dumps({"type": "message", "timestamp": "2026-12-13T20:01:00Z", "message": {"role": "user", "content": "Hello from Pi"}}) + "\n",
            encoding="utf-8",
        )
        agy_meta = {
            "conversations": {
                "11111111-1111-1111-1111-111111111111": {
                    "summary": {
                        "ID": "11111111-1111-1111-1111-111111111111",
                        "Title": "Agy Work",
                        "Preview": "Hello from Agy",
                        "UpdatedAt": "2026-12-13T20:05:00Z",
                        "WorkspaceURIs": ["file:///home/example/agy-proj"],
                    },
                    "is_internal": False,
                }
            }
        }
        (self.agy_dir / "cache" / "conversation_metadata.json").write_text(json.dumps(agy_meta))

    def test_right_arrow_switches_to_antigravity_preserving_query_and_left_returns_to_pi(self):
        seen = []

        def fake_choose_pi(sessions, *, archived, codex, query, notice):
            seen.append(("pi", query, len(sessions)))
            if len(seen) == 1:
                return subprocess.CompletedProcess([], 0, stdout=b"proj\x00right\x000\trow\x00")
            return subprocess.CompletedProcess([], 0, stdout=b"proj\x00\x000\trow\x00")

        def fake_choose_agy(aresume_mod, sessions, *, archived, include_tmp, query, notice):
            seen.append(("agy", query, len(sessions)))
            return subprocess.CompletedProcess([], 0, stdout=b"proj\x00left\x000\trow\x00")

        with mock.patch.object(self.xmod, "choose_pi", side_effect=fake_choose_pi), \
             mock.patch.object(self.xmod, "choose_agy", side_effect=fake_choose_agy):
            picked = self.xmod.select_unified(
                pi_root=self.pi_sessions,
                agy_data_dir=self.agy_dir,
                agy_archive_db=self.agy_db,
                aresume_mod=self.amod,
                async_sync=None,
            )

        self.assertEqual(seen, [("pi", "", 1), ("agy", "proj", 1), ("pi", "proj", 1)])
        self.assertIsNotNone(picked)
        self.assertEqual(picked[0], "pi")
        self.assertEqual(picked[1].name, "pi-proj")

    def test_right_arrow_then_enter_selects_antigravity_session(self):
        def fake_choose_pi(sessions, *, archived, codex, query, notice):
            return subprocess.CompletedProcess([], 1, stdout=b"\x00right\x00")

        def fake_choose_agy(aresume_mod, sessions, *, archived, include_tmp, query, notice):
            return subprocess.CompletedProcess([], 0, stdout=b"\x00\x000\trow\x00")

        with mock.patch.object(self.xmod, "choose_pi", side_effect=fake_choose_pi), \
             mock.patch.object(self.xmod, "choose_agy", side_effect=fake_choose_agy):
            picked = self.xmod.select_unified(
                pi_root=self.pi_sessions,
                agy_data_dir=self.agy_dir,
                agy_archive_db=self.agy_db,
                aresume_mod=self.amod,
                async_sync=None,
            )

        self.assertIsNotNone(picked)
        self.assertEqual(picked[0], "agy")
        self.assertEqual(picked[1].session_id, "11111111-1111-1111-1111-111111111111")

    def test_xresume_shell_hook_changes_parent_cwd_only_on_success(self):
        bin_dir = self.tmp / "bin"
        bin_dir.mkdir()
        start = self.tmp / "start"
        start.mkdir()
        target = self.tmp / "work with spaces\nand a newline"
        target.mkdir()
        fake = bin_dir / "xresume"
        fake.write_text(f"""#!{sys.executable}
import os, sys
from pathlib import Path
if sys.argv[1] != 'cancel':
    Path(os.environ['XRESUME_CWD_FILE']).write_bytes(os.fsencode(os.environ['TARGET']) + b'\\0')
print('original stdout', end='')
sys.exit(42 if sys.argv[1] == 'fail' else 0)
""")
        fake.chmod(0o700)
        env = {
            **os.environ,
            "PATH": f"{bin_dir}:/usr/bin:/bin",
            "XRESUME_HOOK": str(HOOK),
            "TARGET": str(target),
            "TMPDIR": str(self.tmp),
        }
        for shell in filter(None, (shutil.which("bash"), shutil.which("zsh"))):
            for mode, cwd, code in [("open", target, 0), ("cancel", start, 0), ("fail", start, 42)]:
                result = subprocess.run(
                    [shell, "-c", '. "$XRESUME_HOOK"; xresume "$1"; rc=$?; printf "\\0%s\\0%s" "$PWD" "$rc"',
                     "test", mode],
                    cwd=start, env=env, capture_output=True, check=True, timeout=8,
                )
                self.assertEqual(result.stdout.split(b"\0"), [b"original stdout", os.fsencode(cwd), str(code).encode()])
                self.assertFalse(list(self.tmp.glob("xresume.*")))


if __name__ == "__main__":
    unittest.main()
