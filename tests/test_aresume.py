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

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "tools" / "aresume"
ASYNC_SCRIPT = ROOT / "tools" / "async"
HOOK = ROOT / "configs" / "aresume.sh"


def load_module(name: str, path: Path):
    loader = importlib.machinery.SourceFileLoader(name, str(path))
    spec = importlib.util.spec_from_loader(name, loader)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    loader.exec_module(mod)
    return mod


def load_aresume_module():
    return load_module("aresume_mod", SCRIPT)


def load_async_module():
    return load_module("async_mod", ASYNC_SCRIPT)


class AresumeTests(unittest.TestCase):
    def setUp(self):
        self.mod = load_aresume_module()
        self.tmp = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.data = self.tmp / "antigravity-cli"
        (self.data / "cache").mkdir(parents=True)
        (self.data / "brain").mkdir(parents=True)
        self.db = self.tmp / "aresume-archive.sqlite3"

    def write_transcript(self, cid: str, entries: list[dict]) -> Path:
        p = self.data / "brain" / cid / ".system_generated" / "logs" / "transcript.jsonl"
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text("\n".join(json.dumps(e) for e in entries) + "\n", encoding="utf-8")
        return p

    def test_load_sessions_filters_internal_and_extracts_last_user_message(self):
        ws_a = self.tmp / "proj-a"
        ws_b = self.tmp / "nested" / "proj-a"
        ws_a.mkdir(parents=True)
        ws_b.mkdir(parents=True)

        meta = {
            "conversations": {
                "11111111-1111-1111-1111-111111111111": {
                    "summary": {
                        "ID": "11111111-1111-1111-1111-111111111111",
                        "Title": "Fix auth flow",
                        "Preview": "initial prompt",
                        "UpdatedAt": "2026-12-13T20:00:00.123456789Z",
                        "WorkspaceURIs": [f"file://{ws_a}"],
                        "Archived": False,
                        "Internal": False,
                        "NumSteps": 12,
                    },
                    "is_internal": False,
                },
                "22222222-2222-2222-2222-222222222222": {
                    "summary": {
                        "ID": "22222222-2222-2222-2222-222222222222",
                        "Title": "Voice follow-up",
                        "Preview": "first voice prompt",
                        "UpdatedAt": "2026-12-13T21:00:00Z",
                        "WorkspaceURIs": [f"file://{ws_b}"],
                        "Archived": False,
                        "Internal": False,
                    },
                    "is_internal": False,
                },
                "33333333-3333-3333-3333-333333333333": {
                    "summary": {
                        "ID": "33333333-3333-3333-3333-333333333333",
                        "Title": "Subagent",
                        "Preview": "internal",
                        "UpdatedAt": "2026-12-13T22:00:00Z",
                        "WorkspaceURIs": [f"file://{ws_a}"],
                        "Internal": True,
                    },
                    "is_internal": True,
                },
                "44444444-4444-4444-4444-444444444444": {
                    "summary": {
                        "ID": "44444444-4444-4444-4444-444444444444",
                        "Title": "",
                        "Preview": "peer consultant",
                        "UpdatedAt": "2026-12-13T22:30:00Z",
                        "WorkspaceURIs": ["file:///tmp/agy-consult-abc"],
                    },
                    "is_internal": False,
                },
            }
        }
        (self.data / "cache" / "conversation_metadata.json").write_text(json.dumps(meta))
        self.write_transcript(
            "11111111-1111-1111-1111-111111111111",
            [
                {"type": "USER_INPUT", "source": "USER_EXPLICIT", "content": "<USER_REQUEST>\nFirst turn\n</USER_REQUEST>"},
                {"type": "USER_INPUT", "source": "USER_EXPLICIT", "content": "<USER_REQUEST>\nLatest plain turn\n</USER_REQUEST>"},
            ],
        )
        self.write_transcript(
            "22222222-2222-2222-2222-222222222222",
            [
                {
                    "type": "USER_INPUT",
                    "source": "USER_EXPLICIT",
                    "content": '<USER_REQUEST>\n<talker_agent_context>\n[2026-12-13T17:32:44-08:00] user: "Spoken request here"\n</talker_agent_context>\n</USER_REQUEST>',
                }
            ],
        )

        sessions = self.mod.load_sessions(self.data)
        self.assertEqual([s.session_id for s in sessions], [
            "44444444-4444-4444-4444-444444444444",
            "22222222-2222-2222-2222-222222222222",
            "11111111-1111-1111-1111-111111111111",
        ])
        by_id = {s.session_id: s for s in sessions}
        self.assertTrue(by_id["44444444-4444-4444-4444-444444444444"].automated)
        self.assertEqual(by_id["11111111-1111-1111-1111-111111111111"].last_message, "Latest plain turn")
        self.assertEqual(by_id["22222222-2222-2222-2222-222222222222"].last_message, "Spoken request here")
        # Disambiguates colliding basenames with parent folder name.
        self.assertNotEqual(
            by_id["11111111-1111-1111-1111-111111111111"].workspace_label,
            by_id["22222222-2222-2222-2222-222222222222"].workspace_label,
        )

    def test_archive_toggle_and_list_cli(self):
        ws = "/home/example/repo"
        cid = "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa"
        meta = {
            "conversations": {
                cid: {
                    "summary": {
                        "ID": cid,
                        "Title": "Build picker",
                        "Preview": "hello",
                        "UpdatedAt": "2026-12-13T20:00:00Z",
                        "WorkspaceURIs": [f"file://{ws}"],
                    },
                    "is_internal": False,
                }
            }
        }
        (self.data / "cache" / "conversation_metadata.json").write_text(json.dumps(meta))

        out = subprocess.run(
            [sys.executable, str(SCRIPT), "--list", "--data-dir", str(self.data), "--archive-db", str(self.db)],
            capture_output=True, text=True, check=True,
        ).stdout
        self.assertIn("Build picker", out)

        hidden = self.mod.archive_state(self.db, change=(cid, True))
        self.assertEqual(hidden, {cid})

        out_active = subprocess.run(
            [sys.executable, str(SCRIPT), "--list", "--data-dir", str(self.data), "--archive-db", str(self.db)],
            capture_output=True, text=True, check=True,
        ).stdout
        self.assertIn("No matching Antigravity sessions.", out_active)

        out_arch = subprocess.run(
            [sys.executable, str(SCRIPT), "--list", "--archived", "--data-dir", str(self.data), "--archive-db", str(self.db)],
            capture_output=True, text=True, check=True,
        ).stdout
        self.assertIn("Build picker", out_arch)

    def test_aresume_shell_hook_changes_parent_cwd_only_on_success(self):
        bin_dir = self.tmp / "bin"
        bin_dir.mkdir()
        start = self.tmp / "start"
        start.mkdir()
        target = self.tmp / "work with spaces\nand a newline"
        target.mkdir()
        fake = bin_dir / "aresume"
        fake.write_text(f"""#!{sys.executable}
import os, sys
from pathlib import Path
if sys.argv[1] != 'cancel':
    Path(os.environ['ARESUME_CWD_FILE']).write_bytes(os.fsencode(os.environ['TARGET']) + b'\\0')
print('original stdout', end='')
sys.exit(42 if sys.argv[1] == 'fail' else 0)
""")
        fake.chmod(0o700)
        env = {
            **os.environ,
            "PATH": f"{bin_dir}:/usr/bin:/bin",
            "ARESUME_HOOK": str(HOOK),
            "TARGET": str(target),
            "TMPDIR": str(self.tmp),
        }
        for shell in filter(None, (shutil.which("bash"), shutil.which("zsh"))):
            for mode, cwd, code in [("open", target, 0), ("cancel", start, 0), ("fail", start, 42)]:
                result = subprocess.run(
                    [shell, "-c", '. "$ARESUME_HOOK"; aresume "$1"; rc=$?; printf "\\0%s\\0%s" "$PWD" "$rc"',
                     "test", mode],
                    cwd=start, env=env, capture_output=True, check=True, timeout=8,
                )
                self.assertEqual(result.stdout.split(b"\0"), [b"original stdout", os.fsencode(cwd), str(code).encode()])
                self.assertFalse(list(self.tmp.glob("aresume.*")))

    def test_agy_continue_skips_pi_delegated_and_worker_sessions(self):
        ws = "/home/example/project"
        human_id = "11111111-1111-1111-1111-111111111111"
        worker_id = "22222222-2222-2222-2222-222222222222"
        readonly_id = "33333333-3333-3333-3333-333333333333"
        meta = {
            "conversations": {
                human_id: {
                    "summary": {
                        "ID": human_id,
                        "Title": "Real Interactive Work",
                        "Preview": "Help me refactor auth",
                        "UpdatedAt": "2026-12-13T20:00:00Z",
                        "WorkspaceURIs": [f"file://{ws}"],
                    },
                    "is_internal": False,
                },
                worker_id: {
                    "summary": {
                        "ID": worker_id,
                        "Title": "Auto Generated Title",
                        "Preview": "Delegated role: coder\nImplement the scoped task...",
                        "UpdatedAt": "2026-12-13T21:00:00Z",
                        "WorkspaceURIs": [f"file://{ws}"],
                    },
                    "is_internal": False,
                },
                readonly_id: {
                    "summary": {
                        "ID": readonly_id,
                        "Title": "Review Diff",
                        "Preview": "OPERATING MODE: Strict read-only peer partner. You may read local files...",
                        "UpdatedAt": "2026-12-13T21:30:00Z",
                        "WorkspaceURIs": [f"file://{ws}"],
                    },
                    "is_internal": False,
                },
            }
        }
        (self.data / "cache" / "conversation_metadata.json").write_text(json.dumps(meta))
        latest = self.mod.latest_human_session_for_cwd(self.data, str(ws), self.db)
        self.assertIsNotNone(latest)
        self.assertEqual(latest.session_id, human_id)

        # Archiving the only human session makes agy -c return None (never falling back to workers).
        self.mod.archive_state(self.db, change=(human_id, True))
        self.assertIsNone(self.mod.latest_human_session_for_cwd(self.data, str(ws), self.db))

    def test_async_push_pull_and_archive_sync_excludes_pi_workers(self):
        import sqlite3

        async_mod = load_async_module()
        remote = self.tmp / "remote.git"
        subprocess.run(["git", "init", "--bare", "-b", "main", str(remote)], check=True, capture_output=True)

        def make_machine(name: str):
            base = self.tmp / name
            data = base / "antigravity-cli"
            (data / "cache").mkdir(parents=True)
            (data / "conversations").mkdir(parents=True)
            (data / "brain").mkdir(parents=True)
            repo = base / "repo"
            repo.mkdir(parents=True)
            subprocess.run(["git", "-C", str(repo), "init", "-b", "main"], check=True, capture_output=True)
            subprocess.run(["git", "-C", str(repo), "config", "user.email", "test@example.com"], check=True, capture_output=True)
            subprocess.run(["git", "-C", str(repo), "config", "user.name", "Test"], check=True, capture_output=True)
            subprocess.run(["git", "-C", str(repo), "remote", "add", "origin", str(remote)], check=True, capture_output=True)
            state = base / "state"
            archive_db = base / "aresume-archive.sqlite3"
            return async_mod.AgySync(data, repo, state, archive_db, self.mod)

        laptop = make_machine("laptop")
        desktop = make_machine("desktop")

        human_id = "aaaaaaaa-1111-1111-1111-111111111111"
        worker_id = "bbbbbbbb-2222-2222-2222-222222222222"
        ws = "/home/example/app"

        for cid, label in ((human_id, "human-row"), (worker_id, "worker-row")):
            db_file = laptop.data_dir / "conversations" / f"{cid}.db"
            conn = sqlite3.connect(db_file)
            conn.execute("CREATE TABLE items (val TEXT)")
            conn.execute("INSERT INTO items VALUES (?)", (label,))
            conn.commit()
            conn.close()

        meta = {
            "conversations": {
                human_id: {
                    "summary": {
                        "ID": human_id,
                        "Title": "App Feature",
                        "Preview": "Build feature X",
                        "UpdatedAt": "2026-12-13T20:00:00Z",
                        "WorkspaceURIs": [f"file://{ws}"],
                    },
                    "is_internal": False,
                },
                worker_id: {
                    "summary": {
                        "ID": worker_id,
                        "Title": "Worker",
                        "Preview": "Delegated role: verifier\nRun tests",
                        "UpdatedAt": "2026-12-13T20:05:00Z",
                        "WorkspaceURIs": [f"file://{ws}"],
                    },
                    "is_internal": False,
                },
            }
        }
        (laptop.data_dir / "cache" / "conversation_metadata.json").write_text(json.dumps(meta))
        self.mod.archive_state(laptop.archive_db, change=(human_id, True))

        push_msg = laptop.push("Initial test sync")
        self.assertIn("Pushed 1", push_msg)
        self.assertTrue((laptop.repo_dir / "conversations" / f"{human_id}.db").is_file())
        self.assertFalse((laptop.repo_dir / "conversations" / f"{worker_id}.db").exists())

        pull_msg = desktop.pull()
        self.assertIn("Imported 1", pull_msg)
        imported_db = desktop.data_dir / "conversations" / f"{human_id}.db"
        self.assertTrue(imported_db.is_file())
        self.assertFalse((desktop.data_dir / "conversations" / f"{worker_id}.db").exists())

        conn = sqlite3.connect(imported_db)
        rows = conn.execute("SELECT val FROM items").fetchall()
        conn.close()
        self.assertEqual(rows, [("human-row",)])

        # Metadata and archive flag both arrived on desktop.
        desktop_sessions = self.mod.load_sessions(desktop.data_dir)
        self.assertEqual([s.session_id for s in desktop_sessions], [human_id])
        self.assertEqual(self.mod.archive_state(desktop.archive_db), {human_id})

    def test_agy_title_formats_idle_working_session_and_cwd(self):
        title_script = ROOT / "bin" / "agy-title.py"

        def run_title(payload: dict) -> str:
            res = subprocess.run(
                [sys.executable, str(title_script)],
                input=json.dumps(payload),
                capture_output=True, text=True, check=True,
            )
            return res.stdout.strip()

        self.assertEqual(
            run_title({"agent_state": "idle", "cwd": "/home/example/dev/local-tooling"}),
            "agy(local-tooling)",
        )
        self.assertEqual(
            run_title({"agent_state": "working", "cwd": "/home/example/dev/local-tooling"}),
            "AGY(local-tooling)",
        )
        self.assertEqual(
            run_title({"agent_state": "tool_use", "cwd": "/home/example/dev/local-tooling", "conversation_title": "Fix Layout"}),
            "AGY(local-tooling)",
        )
        self.assertEqual(
            run_title({"agent_state": "idle", "workspace": {"current_dir": "/home/example/dev/trip-2026"}, "conversation_title": "Ignored Title"}),
            "agy(trip-2026)",
        )

    def test_launch_with_worker_pushes_after_kitty_tab_close_sighup(self):
        import signal
        import sqlite3
        import time

        remote = self.tmp / "remote-hup.git"
        subprocess.run(["git", "init", "--bare", "-b", "main", str(remote)], check=True, capture_output=True)

        base = self.tmp / "hup-machine"
        data = base / "antigravity-cli"
        (data / "cache").mkdir(parents=True)
        (data / "conversations").mkdir(parents=True)
        (data / "brain").mkdir(parents=True)
        repo = base / "repo"
        repo.mkdir(parents=True)
        subprocess.run(["git", "-C", str(repo), "init", "-b", "main"], check=True, capture_output=True)
        subprocess.run(["git", "-C", str(repo), "config", "user.email", "test@example.com"], check=True, capture_output=True)
        subprocess.run(["git", "-C", str(repo), "config", "user.name", "Test"], check=True, capture_output=True)
        subprocess.run(["git", "-C", str(repo), "remote", "add", "origin", str(remote)], check=True, capture_output=True)
        state = base / "state"
        archive_db = base / "aresume-archive.sqlite3"

        bin_dir = self.tmp / "hup-bin"
        bin_dir.mkdir()
        ready_file = self.tmp / "fake-agy-ready"
        cid = "cccccccc-3333-3333-3333-333333333333"
        fake_agy = bin_dir / "agy"
        fake_agy.write_text(f"""#!{sys.executable}
import json, os, signal, sqlite3, sys, time
from pathlib import Path

data = Path(os.environ["ANTIGRAVITY_CLI_DIR"])
cid = {cid!r}
ready = Path({str(ready_file)!r})

def on_hup(_sig, _frame):
    db_file = data / "conversations" / f"{{cid}}.db"
    conn = sqlite3.connect(db_file)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("CREATE TABLE turns (msg TEXT)")
    conn.execute("INSERT INTO turns VALUES ('saved-on-tab-close')")
    conn.commit()
    conn.close()
    meta = {{
        "conversations": {{
            cid: {{
                "summary": {{
                    "ID": cid,
                    "Title": "Saved On Close",
                    "Preview": "hello",
                    "UpdatedAt": "2026-12-13T21:18:00Z",
                    "WorkspaceURIs": ["file:///home/example/proj"],
                }},
                "is_internal": False,
            }}
        }}
    }}
    (data / "cache" / "conversation_metadata.json").write_text(json.dumps(meta))
    sys.exit(0)

signal.signal(signal.SIGHUP, on_hup)
ready.write_text("ready")
while True:
    time.sleep(0.1)
""")
        fake_agy.chmod(0o700)

        env = {
            **os.environ,
            "PATH": f"{bin_dir}:{os.environ['PATH']}",
            "ANTIGRAVITY_CLI_DIR": str(data),
            "AGYSYNC_REPO_DIR": str(repo),
            "AGYSYNC_STATE_DIR": str(state),
            "ARESUME_ARCHIVE_DB": str(archive_db),
        }
        # Run launch_with_worker directly (simulates interactive agy wrapper without needing a PTY).
        runner = (
            "import importlib.machinery, importlib.util, os, sys\n"
            f"p = {str(ASYNC_SCRIPT)!r}\n"
            "loader = importlib.machinery.SourceFileLoader('async_run', p)\n"
            "spec = importlib.util.spec_from_loader('async_run', loader)\n"
            "mod = importlib.util.module_from_spec(spec); loader.exec_module(mod)\n"
            "am = mod.load_aresume_module()\n"
            "s = mod.AgySync(am.default_data_dir(), mod.default_repo_dir(), mod.default_state_dir(), am.default_archive_db(), am)\n"
            f"sys.exit(s.launch_with_worker([{str(fake_agy)!r}], already_pulled=True))\n"
        )
        proc = subprocess.Popen([sys.executable, "-c", runner], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        deadline = time.monotonic() + 5.0
        while not ready_file.exists() and time.monotonic() < deadline:
            time.sleep(0.05)
        self.assertTrue(ready_file.exists(), "fake agy never became ready")

        # Simulate closing the Kitty tab (SIGHUP to wrapper).
        proc.send_signal(signal.SIGHUP)
        proc.wait(timeout=5)

        # Wait for the detached _sync-on-exit worker to push to the bare remote.
        pushed_db = False
        deadline = time.monotonic() + 8.0
        while time.monotonic() < deadline:
            ls = subprocess.run(
                ["git", "--git-dir", str(remote), "ls-tree", "-r", "--name-only", "main"],
                capture_output=True, text=True,
            )
            if ls.returncode == 0 and f"conversations/{cid}.db" in ls.stdout:
                pushed_db = True
                break
            time.sleep(0.1)
        self.assertTrue(pushed_db, f"detached worker did not push after SIGHUP; log={(state / 'terminal-close.log').read_text() if (state / 'terminal-close.log').exists() else 'missing'}")

    @unittest.skipUnless(shutil.which("kitty"), "needs kitty installed")
    def test_kitty_agent_conf_when_focus_on_expression_parses_cleanly(self):
        conf = ROOT / "configs" / "kitty-agent.conf"
        code = (
            "import re\n"
            "from kitty.config import load_config\n"
            "from kitty.search_query_parser import search\n"
            f"opts = load_config({str(conf)!r})\n"
            "assert opts.bell_on_tab == ''\n"
            "km = opts.keyboard_modes[''].keymap\n"
            "kd = next(v[0] for k, v in km.items() if k.mods == 4 and k.key == 100)\n"
            "samples = {'agy': '/home/u/.local/bin/agy --resume x', 'pi': '/home/u/.pi/agent/bin/pi'}\n"
            "matched = search(kd.options.when_focus_on, ('cmdline',), set(samples), "
            "lambda k, v, c, _s=samples, _re=re: {n for n, val in _s.items() if _re.search(v, val)})\n"
            "assert matched == {'agy'}, matched\n"
        )
        subprocess.run(["kitty", "+runpy", code], check=True, capture_output=True, text=True)


if __name__ == "__main__":
    unittest.main()
