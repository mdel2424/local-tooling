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

    def test_synced_preview_beats_stale_transcript_but_not_new_local_work(self):
        cid = "11111111-1111-1111-1111-111111111111"
        (self.data / "cache" / "conversation_metadata.json").write_text(json.dumps({"conversations": {
            cid: {"summary": {"Title": "Test", "Preview": "First prompt", "UpdatedAt": "2026-12-13T09:00:00Z"}}
        }}))
        synced = self.mod.parse_timestamp("2026-12-13T10:00:00Z")
        index = self.tmp / "index.json"
        index.write_text(json.dumps({"sessions": {cid: {"worked_at": synced, "last_message": "Synced prompt"}}}))
        transcript = self.write_transcript(cid, [{"type": "USER_INPUT", "content": "Older local prompt",
                                                  "created_at": "2026-12-13T09:00:00Z"}])
        os.utime(transcript, None)
        stale = self.mod.load_sessions(self.data, sync_index=index)[0]
        transcript.unlink()
        absent = self.mod.load_sessions(self.data, sync_index=index)[0]
        self.assertEqual((stale.last_message, stale.worked_at), ("Synced prompt", synced))
        self.assertEqual((stale.last_message, stale.worked_at), (absent.last_message, absent.worked_at))
        self.write_transcript(cid, [{"type": "USER_INPUT", "content": "New local work",
                                     "created_at": "2026-12-13T11:00:00Z"}])
        fresh = self.mod.load_sessions(self.data, sync_index=index)[0]
        self.assertEqual((fresh.last_message, fresh.worked_at), ("New local work", synced + 3600))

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

    def test_shell_hook_wraps_agy_without_installing_aresume(self):
        for shell in filter(None, (shutil.which("bash"), shutil.which("zsh"))):
            subprocess.run([shell, "-c", '. "$1"; ! typeset -f aresume >/dev/null && typeset -f agy >/dev/null',
                            "test", str(HOOK)], check=True, timeout=8)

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

        hook = remote / "hooks" / "pre-receive"
        hook.write_text("#!/bin/sh\nexit 1\n")
        hook.chmod(0o700)
        with self.assertRaises(async_mod.SyncError):
            laptop.push("Initial test sync")
        self.assertEqual(laptop.git("status", "--porcelain").stdout, b"")
        hook.unlink()
        self.assertEqual(laptop.push(), "Pushed previously saved commits.")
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

    def test_git_timeout_stops_a_stalled_subprocess(self):
        async_mod = load_async_module()
        sync = async_mod.AgySync(self.data, self.tmp, self.tmp / "state", self.db, self.mod)
        sync.git("init", "-b", "main")
        with mock.patch.object(async_mod, "GIT_TIMEOUT", .2):
            with self.assertRaisesRegex(async_mod.SyncError, "git -c timed out"):
                sync.git("-c", "alias.stalled=!exec sleep 60", "stalled")
        self.assertEqual(sync.git("status", "--porcelain").stdout, b"")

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
        self.check_worker_exit("hup")

    def test_normal_exit_ignores_daemon_fds_and_does_not_wait_for_slow_upload(self):
        self.check_worker_exit("normal")

    def test_only_last_wrapped_session_pushes(self):
        self.check_worker_exit("multiple")

    @unittest.skipUnless(hasattr(os, "pidfd_open"), "needs Linux pidfds")
    def test_worker_waits_for_agy_after_wrapper_is_killed(self):
        self.check_worker_exit("kill-wrapper")

    def check_worker_exit(self, mode):
        import fcntl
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
        exit_file = self.tmp / "quit"
        allow_upload = self.tmp / "allow-upload"
        uploading = self.tmp / "uploading"
        if mode == "normal":
            import shlex
            hook = remote / "hooks" / "pre-receive"
            hook.write_text(f"#!/bin/sh\ntouch {shlex.quote(str(uploading))}\n"
                            f"while [ ! -f {shlex.quote(str(allow_upload))} ]; do sleep .05; done\n")
            hook.chmod(0o700)
            self.addCleanup(allow_upload.touch)
        cid = "cccccccc-3333-3333-3333-333333333333"
        fake_agy = bin_dir / "agy"
        fake_agy.write_text(f"""#!{sys.executable}
import json, os, signal, sqlite3, subprocess, sys, time
from pathlib import Path

data = Path(os.environ["ANTIGRAVITY_CLI_DIR"])
cid = {cid!r}
ready = Path(os.environ.get("FIXTURE_READY", {str(ready_file)!r}))
quit_file = Path(os.environ.get("FIXTURE_QUIT", {str(exit_file)!r}))

def on_hup(_sig, _frame):
    db_file = data / "conversations" / f"{{cid}}.db"
    conn = sqlite3.connect(db_file)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("CREATE TABLE IF NOT EXISTS turns (msg TEXT)")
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
daemon = subprocess.Popen(["sleep", "30"], start_new_session=True, close_fds=False) if {mode == "normal"!r} else None
ready.write_text(f"{{os.getpid()}} {{daemon.pid if daemon else 0}}")
while not quit_file.exists():
    time.sleep(0.03)
on_hup(None, None)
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
        # Exercise the bare agy path, including the startup pull, without needing a PTY.
        runner = (
            "import importlib.machinery, importlib.util, os, sys\n"
            f"p = {str(ASYNC_SCRIPT)!r}\n"
            "loader = importlib.machinery.SourceFileLoader('async_run', p)\n"
            "spec = importlib.util.spec_from_loader('async_run', loader)\n"
            "mod = importlib.util.module_from_spec(spec); loader.exec_module(mod)\n"
            "am = mod.load_aresume_module()\n"
            "s = mod.AgySync(am.default_data_dir(), mod.default_repo_dir(), mod.default_state_dir(), am.default_archive_db(), am)\n"
            "sys.stdin.isatty = sys.stdout.isatty = lambda: True\n"
            "sys.exit(mod.launch_agy(s, []))\n"
        )
        env.pop("AGYSYNC_DISABLE", None)
        with (base / "launcher.log").open("w") as out:
            proc = subprocess.Popen([sys.executable, "-c", runner], env=env, stdout=out, stderr=out)

        def stop_wrapper():
            if proc.poll() is None:
                proc.kill()
                proc.wait(timeout=5)
        self.addCleanup(stop_wrapper)
        deadline = time.monotonic() + 5.0
        while not ready_file.exists() and proc.poll() is None and time.monotonic() < deadline:
            time.sleep(0.05)
        self.assertTrue(ready_file.exists(), "fake agy never became ready")
        child_pid, daemon_pid = map(int, ready_file.read_text().split())

        def stop_fixture_processes():
            for pid in (child_pid, daemon_pid):
                if pid:
                    try:
                        os.kill(pid, signal.SIGKILL)
                    except ProcessLookupError:
                        pass
        self.addCleanup(stop_fixture_processes)

        lock_path = state / "active.lock"
        if mode == "hup":
            proc.send_signal(signal.SIGHUP)
        elif mode == "multiple":
            ready2, exit2 = base / "ready2", base / "quit2"
            with (base / "launcher2.log").open("w") as out:
                proc2 = subprocess.Popen([sys.executable, "-c", runner], stdout=out, stderr=out,
                                         env={**env, "FIXTURE_READY": str(ready2), "FIXTURE_QUIT": str(exit2)})

            def stop_second_wrapper():
                exit2.touch()
                if proc2.poll() is None:
                    proc2.wait(timeout=5)
            self.addCleanup(stop_second_wrapper)
            deadline = time.monotonic() + 4
            while not ready2.exists() and proc2.poll() is None and time.monotonic() < deadline:
                time.sleep(.03)
            self.assertTrue(ready2.exists())
            exit_file.touch()
            self.assertEqual(proc.wait(timeout=4), 0)
            self.assertIn("deferring push", (base / "launcher.log").read_text())
            self.assertFalse((repo / "index.json").exists())
            exit2.touch()
            self.assertEqual(proc2.wait(timeout=4), 0)
        elif mode == "kill-wrapper":
            proc.kill()
            proc.wait(timeout=5)
            with lock_path.open("rb") as lock, self.assertRaises(BlockingIOError):
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            self.assertFalse((base / "repo" / "index.json").exists())
            exit_file.touch()
        else:
            exit_file.touch()
            self.assertEqual(proc.wait(timeout=4), 0)
            self.assertIn("sync continuing in the background", (base / "launcher.log").read_text())
            self.assertTrue(uploading.exists(), "daemon kept sync from starting")
            os.kill(daemon_pid, 0)  # Clipboard-like helper is still alive.
            with lock_path.open("rb") as lock:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            allow_upload.touch()
        proc.wait(timeout=5)

        # Wait for the detached watcher to finish pushing.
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

    def test_agy_statusline_resets_stale_ctx_after_checkpoint_until_next_turn(self):
        status_mod = load_module("agy_statusline_mod", ROOT / "bin" / "agy-statusline.py")
        cid = "b8249609-38ab-4e30-bb44-71566bf78f24"
        t_path = self.tmp / "antigravity-cli" / "brain" / cid / ".system_generated" / "logs" / "transcript.jsonl"
        t_path.parent.mkdir(parents=True, exist_ok=True)
        t_path.write_text(
            json.dumps({"step_index": 613, "type": "PLANNER_RESPONSE", "input_tokens": 2438, "cache_read_tokens": 489697, "output_tokens": 36}) + "\n"
            + json.dumps({"step_index": 614, "type": "USER_INPUT", "content": "/compact"}) + "\n"
            + json.dumps({"step_index": 615, "type": "CHECKPOINT", "input_tokens": 2604, "cache_read_tokens": 490477, "output_tokens": 4452}) + "\n",
            encoding="utf-8",
        )

        # Right after /compact, agy still reports stale 97.8% -> statusline drops to ~0.9%/1M (green).
        stale_payload = {
            "session_id": cid,
            "context_window": {"used_percentage": 97.8, "context_window_size": 1_000_000},
        }
        with mock.patch.dict(os.environ, {"ANTIGRAVITY_CLI_DIR": str(self.tmp / "antigravity-cli")}):
            seg = status_mod.build_context_segment(stale_payload["context_window"], compact=False, data=stale_payload)
            self.assertIn("~0.9%", seg)
            self.assertIn(status_mod.GREEN, seg)
            self.assertNotIn("97.8%", seg)

            # If a future agy release resets used_percentage itself (e.g. 2.5%), pass it through untouched.
            fresh_payload = {
                "session_id": cid,
                "context_window": {"used_percentage": 2.5, "context_window_size": 1_000_000},
            }
            seg_fresh = status_mod.build_context_segment(fresh_payload["context_window"], compact=False, data=fresh_payload)
            self.assertIn("2.5%", seg_fresh)
            self.assertNotIn("~", seg_fresh)

            # After the next PLANNER_RESPONSE runs, trust agy's live used_percentage directly.
            with t_path.open("a", encoding="utf-8") as f:
                f.write(json.dumps({"step_index": 618, "type": "PLANNER_RESPONSE", "input_tokens": 19213, "cache_read_tokens": 0, "output_tokens": 567}) + "\n")
            post_turn_payload = {
                "transcript_path": str(t_path),
                "context_window": {"used_percentage": 42.0, "context_window_size": 1_000_000},
            }
            seg_post = status_mod.build_context_segment(post_turn_payload["context_window"], compact=False, data=post_turn_payload)
            self.assertIn("42.0%", seg_post)
            self.assertNotIn("~", seg_post)


if __name__ == "__main__":
    unittest.main()
