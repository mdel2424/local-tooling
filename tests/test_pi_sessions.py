import contextlib
import importlib.machinery
import importlib.util
import io
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

TOOLS = Path(__file__).resolve().parents[1] / "tools"


def load(name, path):
    loader = importlib.machinery.SourceFileLoader(name, str(path))
    module = importlib.util.module_from_spec(importlib.util.spec_from_loader(name, loader))
    loader.exec_module(module)
    return module


psync = load("psync", TOOLS / "psync")
picker = load("pi_session_picker", TOOLS / "pi_session_picker.py")


class SyncTests(unittest.TestCase):
    def setUp(self):
        tmp = self.enterContext(tempfile.TemporaryDirectory())
        self.root = Path(tmp)
        self.enterContext(patch.dict(os.environ, {"GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": "/dev/null",
                                                  "GIT_AUTHOR_NAME": "test", "GIT_AUTHOR_EMAIL": "test@example.test",
                                                  "GIT_COMMITTER_NAME": "test", "GIT_COMMITTER_EMAIL": "test@example.test"}))
        remote = self.root / "remote.git"
        subprocess.run(["git", "init", "--bare", "-b", "main", str(remote)], check=True, capture_output=True)
        self.enterContext(patch.object(psync, "private_url", return_value=str(remote)))
        self.a, self.b = (psync.Sync(self.root / name / "sessions") for name in ("a", "b"))
        with contextlib.redirect_stdout(io.StringIO()):
            for repo in (self.a, self.b):
                repo.setup("test/private-pi-sessions")
                repo.verify_repo()

    def session(self, repo, id, marker="fixture", folder="--project--"):
        file = repo.root / folder / f"2026-12-04T12-00-00-123Z_{id}.jsonl"
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(json.dumps(dict(type="session", version=3, id=id, cwd="/project")) + "\n"
                        + json.dumps({"type": "custom", "data": marker}) + "\n")
        return file.relative_to(repo.root)

    def test_push_and_initial_pull_keep_unrelated_local_files(self):
        path = self.session(self.a, "alpha")
        with (self.a.root / path).open("a") as stream:
            stream.write(json.dumps({"type": "custom", "customType": "workspace-summary",
                                     "data": {"text": "Consolidated the workspace setup."}}) + "\n")
        unrelated = self.a.root / "auth.json"
        unrelated.write_text("do not sync")
        beta = self.session(self.b, "beta")
        self.a.push()
        self.b.pull()
        self.assertEqual(picker.session_info(self.b.root / path).summary, "Consolidated the workspace setup.")
        self.assertTrue((self.b.root / beta).is_file())
        self.assertFalse((self.b.root / unrelated.name).exists())
        self.b.push()
        self.a.pull()
        self.assertTrue((self.a.root / beta).is_file())

    def test_nonoverlap_rebases_same_session_divergence_does_not(self):
        self.session(self.a, "initial")
        self.a.push()
        self.b.pull()
        self.session(self.a, "alpha")
        self.session(self.b, "beta")
        self.a.push()
        self.b.push()
        self.a.pull()
        self.session(self.a, "initial", "first device")
        local = self.session(self.b, "initial", "second device")
        self.a.push()
        with self.assertRaisesRegex(psync.SyncError, "changed on both devices: initial"):
            self.b.push()
        self.assertIn("second device", (self.b.root / local).read_text())
        self.assertIn("first device", self.b.text("show", f"origin/main:{local}"))

    def test_stash_only_transcripts_before_fast_forward(self):
        path = self.session(self.a, "initial")
        self.a.push()
        self.b.pull()
        self.session(self.a, "initial", "incoming")
        self.a.push()
        self.session(self.b, "initial", "local")
        extra = self.session(self.b, "untracked")
        note = self.b.root / "notes.txt"
        note.write_text("leave alone")
        self.b.pull(stash=True)
        self.assertIn("incoming", (self.b.root / path).read_text())
        self.assertFalse((self.b.root / extra).exists())
        self.assertTrue(note.is_file())
        self.assertIn("local", self.b.text("show", f"stash@{{0}}:{path}"))

    def test_rejects_manual_bad_commits_and_pending_index(self):
        path = self.session(self.a, "alpha")
        (self.a.root / path).write_text("not a Pi transcript\n")
        with self.assertRaisesRegex(psync.SyncError, "Not a complete native Pi transcript"):
            self.a.push()
        self.a.git("add", "--", str(path))
        with self.assertRaisesRegex(psync.SyncError, "contains staged paths"):
            self.a.push()
        self.a.git("commit", "-m", "bad manual commit")
        with self.assertRaisesRegex(psync.SyncError, "non-Pi blob"):
            self.a.push()
        self.assertFalse(self.a.rev("origin/main"))

    def test_rejects_non_pi_remote(self):
        (self.a.root / "README.md").write_text("wrong repo")
        self.a.git("add", "README.md")
        self.a.git("commit", "-m", "wrong repo")
        self.a.git("push", "origin", "main")
        with self.assertRaisesRegex(psync.SyncError, "remote contains non-Pi paths"):
            self.b.pull()
        self.assertFalse((self.b.root / "README.md").exists())

    @contextlib.contextmanager
    def fake_picker(self, script):
        picker_file = self.root / "pi_session_picker.py"
        picker_file.write_text(script)
        with contextlib.ExitStack() as stack:
            stack.enter_context(patch.object(psync, "__file__", str(self.root / "psync")))
            stack.enter_context(patch.object(psync.shutil, "which", return_value="/fake/fzf"))
            for stream in (psync.sys.stdin, psync.sys.stdout, psync.sys.stderr):
                stack.enter_context(patch.object(stream, "isatty", return_value=True))
            yield

    def test_resume_pulls_before_picker_and_does_not_hold_writer_lock(self):
        path = self.session(self.a, "picker")
        self.a.push()
        script = f"""
import fcntl, os, sys
from pathlib import Path
root = Path(sys.argv[1])
assert sys.argv[2:] == ['--cwd-only', '--archived']
selected = root / {str(path)!r}
assert selected.is_file(), 'pull must precede the chooser'
with (root / '.git/psync-active.lock').open('ab') as lock:
    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
sys.stdout.buffer.write(os.fsencode(selected))
"""
        with self.fake_picker(script):
            args, prepared = self.b.pick_resume(["--resume", "--cwd-only", "--archived", "--thinking", "high"])
        self.assertEqual(args, ["--session", str(self.b.root / path), "--thinking", "high"])
        self.assertTrue(prepared)

    def test_resume_cancel_never_launches_pi_or_pushes_sessions(self):
        with self.fake_picker("raise SystemExit(1)\n"), patch.object(self.a, "push") as push:
            self.assertEqual(self.a.launch(["--resume"], "/not-started", picker=True), 0)
            push.assert_not_called()

    def test_resume_native_opt_out_strips_wrapper_flag(self):
        self.assertEqual(self.a.pick_resume(["--resume", "--native", "--offline"]),
                         (["--resume", "--offline"], False))

    def test_manual_sync_refuses_active_wrapper(self):
        with self.a.lock("active", shared=True):
            with self.assertRaises(BlockingIOError):
                with self.a.lock("active", nonblocking=True):
                    self.fail("lock acquired during a session")


class PickerTests(unittest.TestCase):
    def test_archive_and_restore_do_not_open_or_modify_the_transcript(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "sessions"
            path = root / "--project--/2026-12-04T12-00-00-123Z_archivable.jsonl"
            path.parent.mkdir(parents=True)
            path.write_text('{"type":"session","id":"archivable","cwd":"/project"}\n')
            original = path.read_bytes()
            sessions = picker.list_sessions(root)
            accept = subprocess.CompletedProcess([], 0, b"\0ctrl-x\0" + b"0\tfixture\0")
            with patch.object(picker, "choose", return_value=accept) as choose, \
                    patch.object(picker.sys.stdout.buffer, "write") as stdout, contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(picker.select_session(root, sessions), picker.CANCELLED)
                self.assertEqual(choose.call_count, 1)
                self.assertEqual(picker.archive_state(root), {path.name})
                self.assertEqual(picker.select_session(root, sessions), picker.CANCELLED)
                self.assertEqual(choose.call_count, 1)
                self.assertEqual(picker.select_session(root, sessions, archived=True), picker.CANCELLED)
                self.assertEqual(picker.archive_state(root), set())
                stdout.assert_not_called()
            self.assertTrue((root.parent / "presume-archive.sqlite3").is_file())
            self.assertEqual(path.read_bytes(), original)

    def test_name_summary_last_message_and_work_time(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)

            def make(id, cwd, entries):
                directory = root / f"--{id}--"
                directory.mkdir()
                path = directory / f"2026-12-04T12-00-00-123Z_{id}.jsonl"
                header = dict(type="session", version=3, id=id, cwd=cwd, timestamp="2026-12-04T00:00:00Z")
                path.write_text("".join(json.dumps(value) + "\n" for value in [header, *entries]))
                return path

            old = make("old", "/workspace/api", [
                {"type": "message", "timestamp": "2026-12-04T07:00:00Z", "message": {"role": "user", "content": "First prompt"}},
                {"type": "message", "timestamp": "2026-12-04T08:00:00Z", "message": {"role": "user", "content": [
                    {"type": "image", "data": "not for the picker"}, {"type": "text", "text": "Last prompt\nprivate body"},
                ]}},
                {"type": "message", "timestamp": "2026-12-04T09:50:00Z", "message": {"role": "assistant", "content": "Do not put in picker"}},
                {"type": "session_info", "name": "Cleared title"}, {"type": "session_info"},
                {"type": "custom", "customType": "workspace-summary", "timestamp": "2026-12-04T10:55:00Z",
                 "data": {"text": "Prepare the API update."}},
                {"type": "custom", "customType": "workspace-summary", "timestamp": "2026-12-04T10:56:00Z",
                 "data": {"text": "Reviewed the API\x1b[31m\u202e\t changes. Extra text."}},
            ])
            new = make("new", "/workspace/ui", [
                {"type": "session_info", "name": "Earlier title"},
                {"type": "session_info", "name": "東京\x1b[31m\u202e\0 renewed"},
                {"type": "message", "timestamp": "2026-12-04T10:20:00Z", "message": {"role": "user", "content": "Please verify this"}},
            ])
            newest = make("newest", "/other/api", [
                {"type": "message", "timestamp": "2026-12-04T10:00:00Z", "message": {"role": "user", "content": [{"type": "image"}]}},
            ])
            os.utime(old, None)  # Neither the file mtime nor the summary save time counts as work.
            (new.parent / "not-a-session.jsonl").write_text("{}")
            (new.parent / "linked.jsonl").symlink_to(old)
            sessions = picker.list_sessions(root)
            self.assertEqual([item.path for item in sessions], [new, newest, old])
            self.assertEqual([item.name for item in sessions], ["東京 renewed", "api", "api"])
            self.assertEqual([item.summary for item in sessions], ["Please verify this", "", "Reviewed the API  changes."])
            self.assertEqual(sessions[2].worked_at, picker.timestamp("2026-12-04T09:50:00Z"))
            self.assertEqual([item.path for item in picker.list_sessions(root, "/workspace/api")], [old])
            widths = picker.table_widths(80)
            rows = list(picker.picker_rows(sessions, picker.timestamp("2026-12-04T11:00:00Z"), widths))
            self.assertTrue(rows[0].startswith("0\t\x1b[1m東京 renewed".encode()))
            self.assertNotIn(b"\x1b[31m", rows[0])
            self.assertNotIn("\u202e".encode(), rows[0])
            self.assertEqual(rows[0].count(b"\0"), 1)
            self.assertNotIn(b"/workspace/ui", rows[0])
            self.assertIn(b"40m ago", rows[0])
            self.assertIn(b"[Image]", rows[1])
            self.assertIn(b"Last prompt", rows[2])
            self.assertIn(b"1h ago", rows[2])
            self.assertTrue(rows[2].endswith(b"\tReviewed the API  changes.\0"))
            self.assertNotIn(b"Extra text", rows[2])
            for hidden in (b"First prompt", b"private body", b"Do not put in picker"):
                self.assertNotIn(hidden, rows[2])
            for row in rows:
                self.assertNotIn(b"\n", row)
                text = picker.ANSI.sub("", row.decode().split("\t")[1])
                self.assertEqual(sum(map(picker.display_width, text)), sum(widths) + 3 * len(picker.COLUMN_GAP))

    def test_fixed_columns_fit_wide_and_narrow_terminals_with_unicode(self):
        for columns in (30, 50, 80, 120):
            widths = picker.table_widths(columns)
            names = ("a", "東京夜景" * 30, "e\u0301")
            for name in names:
                for message in ("ok", "明日の予定" * 100):
                    row = picker.table_row((name, "Updated the tests.", message, "10m ago"), widths)
                    before_time = row.index("10") if "10" in row else row.index("1…")
                    self.assertEqual(sum(map(picker.display_width, row[:before_time])),
                                     sum(widths[:-1]) + 3 * len(picker.COLUMN_GAP))
                    self.assertLessEqual(sum(map(picker.display_width, row)), columns - 5)


class PrivacyTests(unittest.TestCase):
    def test_declines_public_repo_and_renamed_target(self):
        for visibility, name in [("public", "test/pi"), ("private", "test/different")]:
            with patch.object(psync.subprocess, "run", return_value=subprocess.CompletedProcess(
                [], 0, json.dumps({"visibility": visibility, "full_name": name})
            )):
                with self.assertRaises(psync.SyncError):
                    psync.private_url("test/pi")


if __name__ == "__main__":
    unittest.main()
