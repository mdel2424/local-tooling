import contextlib
import importlib.machinery
import importlib.util
import io
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

TOOLS = Path(__file__).resolve().parents[1] / "tools"


def load(name, path):
    loader = importlib.machinery.SourceFileLoader(name, str(path))
    module = importlib.util.module_from_spec(importlib.util.spec_from_loader(name, loader))
    loader.exec_module(module)
    return module


with patch.object(sys, "path", [str(TOOLS), *sys.path]):
    psync = load("psync", TOOLS / "psync")
    picker = load("pi_session_picker", TOOLS / "pi_session_picker.py")
archive = psync.archive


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
        self.enterContext(patch.object(psync, "show_progress"))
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

    def test_nonoverlap_rebases(self):
        self.session(self.a, "initial")
        self.a.push()
        self.b.pull()
        self.session(self.a, "alpha")
        self.session(self.b, "beta")
        self.a.push()
        self.b.push()
        self.a.pull()
        self.assertEqual(self.a.rev("HEAD"), self.b.rev("HEAD"))
        self.assertEqual(len(picker.list_sessions(self.a.root)), 3)

    def test_divergence_keeps_newest_work_and_archives_both_losers(self):
        local_wins = self.session(self.a, "local-wins")
        remote_wins = self.session(self.a, "remote-wins")
        self.a.push()
        self.b.pull()

        def work(repo, path, hour, prompt):
            with (repo.root / path).open("a") as stream:
                stamp = f"2026-12-05T{hour:02}:00:00Z"
                stream.write(json.dumps({"type": "message", "timestamp": stamp,
                                         "message": {"role": "user", "content": prompt}}) + "\n")

        work(self.a, local_wins, 10, "Older remote")
        with (self.a.root / local_wins).open("a") as stream:
            stream.write(json.dumps({"type": "custom", "customType": "workspace-summary",
                                     "timestamp": "2026-12-05T23:00:00Z"}) + "\n")
            stream.write(json.dumps({"type": "compaction", "timestamp": "2026-12-05T23:01:00Z"}) + "\n")
        work(self.a, remote_wins, 12, "Newer remote")
        work(self.b, local_wins, 11, "Newer local")
        work(self.b, remote_wins, 9, "Older local")
        old = {(self.a.root / local_wins).read_bytes(), (self.b.root / remote_wins).read_bytes()}
        nonlocal_path = self.session(self.a, "only-remote")
        local_path = self.session(self.b, "only-local")
        self.a.push()
        self.assertEqual(self.b.push(), psync.PushResult.PUSHED)
        self.a.pull()
        self.assertEqual(self.a.rev("HEAD"), self.b.rev("HEAD"))
        for repo in (self.a, self.b):
            self.assertEqual(picker.session_info(repo.root / local_wins).last_message, "Newer local")
            self.assertEqual(picker.session_info(repo.root / remote_wins).last_message, "Newer remote")
            self.assertTrue((repo.root / local_path).is_file())
            self.assertTrue((repo.root / nonlocal_path).is_file())
        backups = list(self.b.conflict_dir.rglob("*.jsonl"))
        self.assertEqual({p.read_bytes() for p in backups}, old)
        self.assertTrue(all(p.stat().st_mode & 0o077 == 0 for p in backups))
        self.assertEqual(self.b.push(), psync.PushResult.CURRENT)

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

    def test_existing_hidden_sessions_and_restores_sync_on_a_separate_branch(self):
        path = self.session(self.a, "hidden")
        key = archive.session_key(path.name)
        with contextlib.closing(sqlite3.connect(self.a.root.parent / "presume-archive.sqlite3")) as db, db:
            db.execute("CREATE TABLE archive (session TEXT PRIMARY KEY)")
            db.execute("INSERT INTO archive VALUES (?)", (path.name,))
        self.a.push()
        self.b.pull()
        original = (self.b.root / path).read_bytes()
        main = self.b.rev("HEAD")
        self.assertEqual(picker.archive_state(self.b.root), {key})
        self.assertEqual(self.b.text("ls-tree", "--name-only", psync.ARCHIVE_TRACKING), archive.BLOB)
        self.assertNotIn(path.name, self.b.text("show", f"{psync.ARCHIVE_TRACKING}:{archive.BLOB}"))
        (self.b.root / "local-only").write_text("not an archive flag")
        self.b.git("add", "local-only")
        index = self.b.rev(":local-only")
        with self.b.lock("active", shared=True):
            archive.state(self.b.root, change=(path.name, False))
            self.b.sync_archive_remote()
        self.a.pull()
        self.assertEqual(archive.state(self.a.root), {key: (2, False)})
        self.assertEqual(self.b.rev("HEAD"), main)
        self.assertEqual((self.b.root / path).read_bytes(), original)
        self.assertEqual(self.b.text("status", "--porcelain"), "A  local-only")
        self.assertEqual(self.b.rev(":local-only"), index)
        self.assertEqual(self.b.git("merge-base", main, psync.ARCHIVE_TRACKING, check=False).returncode, 1)

    def test_archive_push_retries_race_and_merges_both_offline_changes(self):
        first, second = (self.session(self.a, name) for name in ("one", "two"))
        self.a.push()
        self.b.pull()
        archive.state(self.a.root, change=(first.name, True))
        archive.state(self.b.root, change=(second.name, True))
        real_git = self.a.git
        pushed = False

        def race(*args, **kwargs):
            nonlocal pushed
            if not pushed and "push" in args and args[-1].endswith(psync.ARCHIVE_DEST):
                pushed = True
                self.b.sync_archive_remote()
            return real_git(*args, **kwargs)

        with patch.object(self.a, "git", side_effect=race):
            self.a.sync_archive_remote()
        self.assertTrue(pushed)
        self.b.pull()
        expected = {archive.session_key(p.name): (1, True) for p in (first, second)}
        self.assertEqual(archive.state(self.a.root), archive.state(self.b.root))
        self.assertEqual(archive.state(self.b.root), expected)
        self.assertEqual(self.b.text("rev-list", "--count", psync.ARCHIVE_TRACKING), "2")

    def test_archive_rejects_unrelated_branch_files_and_keeps_flags(self):
        path = self.session(self.a, "alpha")
        self.a.push()
        self.a.git("push", "origin", f"HEAD:{psync.ARCHIVE_DEST}")
        archive.state(self.b.root, change=(path.name, True))
        with self.assertRaisesRegex(psync.SyncError, "archive branch must contain only archive.json"):
            self.b.sync_archive_remote()
        self.assertEqual(picker.archive_state(self.b.root), {archive.session_key(path.name)})
        self.assertEqual(self.b.rev(psync.ARCHIVE_TRACKING), self.a.rev("HEAD"))

    def test_conflicting_flags_prefer_restore_at_same_version(self):
        filename = "session.jsonl"
        key = archive.session_key(filename)
        archive.state(self.a.root, change=(filename, True))
        self.assertEqual(archive.state(self.a.root, remote={key: (1, False)}), {key: (1, False)})
        self.assertEqual(archive.state(self.a.root, remote={key: (1, True)}), {key: (1, False)})
        self.assertEqual(archive.state(self.a.root, change=(filename, True)), {key: (2, True)})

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

    def test_archive_only_picker_exit_publishes_flags_without_launching_pi(self):
        path = self.session(self.a, "picker")
        self.a.push()
        script = f'''
import sys
from pathlib import Path
sys.path.insert(0, {str(TOOLS)!r})
import pi_session_archive as archive
archive.state(Path(sys.argv[1]), change=({path.name!r}, True))
raise SystemExit(archive.ARCHIVED_CANCEL)
'''
        with self.fake_picker(script), \
                patch.object(self.a, "sync_archive_remote", wraps=self.a.sync_archive_remote) as sync_flags:
            self.assertEqual(self.a.launch(["--resume"], "/not-started", picker=True), 0)
            sync_flags.assert_called_once_with()
        self.b.pull()
        self.assertEqual(picker.archive_state(self.b.root), {archive.session_key(path.name)})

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
            esc = subprocess.CompletedProcess([], 130, b"")
            with patch.object(picker, "choose", side_effect=[accept, esc, esc, accept, esc]) as choose, \
                    patch.object(picker, "codex_sessions", return_value=[]), \
                    patch.object(picker.sys.stdout.buffer, "write") as stdout, contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(picker.select_session(root, sessions), archive.ARCHIVED_CANCEL)
                self.assertEqual(choose.call_count, 2)
                self.assertEqual(picker.archive_state(root), {archive.session_key(path.name)})
                self.assertEqual(picker.select_session(root, sessions), picker.CANCELLED)
                self.assertEqual(choose.call_count, 3)
                self.assertEqual(picker.select_session(root, sessions, archived=True), archive.ARCHIVED_CANCEL)
                self.assertEqual(picker.archive_state(root), set())
                stdout.assert_not_called()
            self.assertTrue((root.parent / "presume-archive.sqlite3").is_file())
            self.assertEqual(path.read_bytes(), original)

    def test_alt_a_switches_views_without_a_selected_row_or_changing_archive_flags(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "sessions"
            path = root / "--project--/2026-12-04T12-00-00-123Z_hidden.jsonl"
            path.parent.mkdir(parents=True)
            path.write_text('{"type":"session","id":"hidden","cwd":"/project"}\n')
            hidden = picker.archive_state(root, change=(path.name, True))
            sessions = picker.list_sessions(root)
            empty_toggle = subprocess.CompletedProcess([], 1, b"find\0alt-a\0")
            row_toggle = subprocess.CompletedProcess([], 0, b"\0alt-a\0" + b"0\tfixture\0")
            esc = subprocess.CompletedProcess([], 130, b"")
            with patch.object(picker, "choose", side_effect=[empty_toggle, row_toggle, esc]) as choose, \
                    patch.object(picker, "codex_sessions", return_value=[]), \
                    patch.object(picker.sys.stdout.buffer, "write") as stdout:
                self.assertEqual(picker.select_session(root, sessions), picker.CANCELLED)
                stdout.assert_not_called()
            self.assertEqual([c.args[0] for c in choose.call_args_list], [[], sessions, []])
            self.assertEqual([c.kwargs["archived"] for c in choose.call_args_list], [False, True, False])
            self.assertEqual([c.kwargs["query"] for c in choose.call_args_list], ["", "find", ""])
            self.assertEqual(picker.archive_state(root), hidden)

    def test_codex_view_deduplicates_backups_and_caches_handoff_on_selection(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            local = home / ".codex/sessions"
            backup = home / "dev/codex-sessions"
            for folder in (local, backup):
                folder.mkdir(parents=True)
            def rollout(directory, key, cwd, extra=()):
                path = directory / f"rollout-2026-12-04T12-00-00-{key}.jsonl"
                records = [dict(type="session_meta", payload=dict(cwd=cwd, timestamp="2026-12-04T12:00:00Z")), *extra]
                path.write_text("".join(json.dumps(row) + "\n" for row in records))
                return path
            def message(role, text, phase=None):
                return dict(type="response_item", payload=dict(type="message", role=role, phase=phase,
                    content=[dict(type="input_text" if role == "user" else "output_text", text=text)]))
            rollout(local, "11111111-1111-1111-1111-111111111111", "/local")
            rollout(backup, "11111111-1111-1111-1111-111111111111", "/duplicate")
            old_id = "22222222-2222-2222-2222-222222222222"
            old = rollout(backup, old_id, "/archived", [
                message("user", "<environment_context>Do not copy</environment_context>"),
                message("user", "Original task"), message("assistant", "Private commentary", "commentary"),
                message("developer", "Private instructions"), message("assistant", "Tests passed", "final_answer"),
                message("user", "Next request"), {"type": "response_item", "payload": {"type": "function_call_output", "output": "Tool logs"}},
            ])
            original = old.read_bytes()
            with patch.object(Path, "home", return_value=home), patch.dict(os.environ, {"CODEX_HOME": "", "PRESUME_CODEX_DIR": ""}):
                rows = picker.codex_sessions()
                self.assertEqual({row.cwd for row in rows}, {"/local", "/archived"})
                archive_only = picker.codex_sessions("/archived")
                self.assertEqual([row.path for row in archive_only], [old])
                self.assertFalse(archive_only[0].cached)
                result = subprocess.CompletedProcess([], 0, b"\0\0" + b"0\tfixture\0")
                with patch.object(picker, "choose", return_value=result), patch.object(picker.sys.stdout.buffer, "write") as stdout:
                    self.assertEqual(picker.select_session(home / "pi", [], codex=True, current="/archived"), 0)
                payload = stdout.call_args.args[0]
                self.assertTrue(payload.startswith(picker.CODEX_HANDOFF))
                for expected in (b"Original task", b"Tests passed", b"Next request", b"Do not run tools or edit files yet."):
                    self.assertIn(expected, payload)
                for forbidden in (b"Tool logs", b"Do not copy", b"Private commentary", b"Private instructions", b"What I want to do next: "):
                    self.assertNotIn(forbidden, payload)
                # Selection generated and cached the missing private handoff outside Pi's repo.
                handoff_file = picker.codex_archive.handoff_path(old_id)
                self.assertTrue(handoff_file.is_file())
                self.assertEqual(handoff_file.stat().st_mode & 0o777, 0o600)
                self.assertEqual(handoff_file.parent.stat().st_mode & 0o777, 0o700)
                cached_rows = picker.codex_sessions("/archived")
                self.assertTrue(cached_rows[0].cached)
                self.assertEqual(cached_rows[0].summary, "Original task")
                self.assertEqual(cached_rows[0].last_message, "Next request")
                self.assertEqual(old.read_bytes(), original)
                self.assertEqual(picker.codex_archive.import_local(), {"copied": 3, "unchanged": 0, "skipped": 0})
                self.assertEqual(picker.codex_archive.import_local(), {"copied": 0, "unchanged": 3, "skipped": 0})
                saved = picker.codex_archive.vault() / "git" / old.name
                self.assertEqual(saved.read_bytes(), original)
                self.assertEqual(saved.stat().st_mode & 0o777, 0o600)
                old.unlink()  # A checkout may drop a rollout after the first import.
                self.assertEqual([row.path for row in picker.codex_sessions("/archived")], [saved])

                root = home / "pi"
                pi_file = root / "--project--/2026-12-03T12-00-00-123Z_hidden.jsonl"
                pi_file.parent.mkdir(parents=True)
                pi_file.write_text('{"type":"session","id":"hidden","cwd":"/archived","timestamp":"2026-12-03T12:00:00Z"}\n')
                hidden = picker.archive_state(root, change=(pi_file.name, True))
                pi_rows = picker.list_sessions(root)
                restore = subprocess.CompletedProcess([], 0, b"\0ctrl-x\0" + b"0\tfixture\0")
                with patch.object(picker, "choose", side_effect=[restore, result]) as choose, \
                        patch.object(picker.sys.stdout.buffer, "write") as stdout:
                    self.assertEqual(picker.select_session(root, pi_rows, archived=True, current="/archived"), 0)
                shown = choose.call_args.args[0]
                self.assertEqual([row.path for row in shown], [saved, pi_file])
                columns = list(picker.picker_rows(shown, 0, picker.table_widths(100), mixed=True))
                self.assertIn(b"[Codex]", columns[0]); self.assertIn(b"[Pi]", columns[1])
                self.assertIn(b"Enter: send Pi handoff", columns[0])
                self.assertEqual(picker.archive_state(root), hidden)
                self.assertTrue(stdout.call_args.args[0].startswith(picker.CODEX_HANDOFF))

    def test_codex_handoffs_bulk_schemas_privacy_and_stale_refresh(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            codex = home / ".codex"
            sessions_dir = codex / "sessions"
            archived_dir = codex / "archived_sessions"
            backup_dir = home / "dev/codex-sessions"
            for folder in (sessions_dir, archived_dir, backup_dir):
                folder.mkdir(parents=True)

            def write_jsonl(path, rows):
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text("".join(json.dumps(row) + "\n" for row in rows))
                return path

            ids = {
                "modern": "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa",
                "event_only": "bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb",
                "legacy": "cccccccc-cccc-cccc-cccc-cccccccccccc",
                "item_tagged": "dddddddd-dddd-dddd-dddd-dddddddddddd",
                "compacted": "eeeeeeee-eeee-eeee-eeee-eeeeeeeeeeee",
                "image_only": "ffffffff-ffff-ffff-ffff-ffffffffffff",
                "tool_only": "12345678-1234-1234-1234-1234567890ab",
                "oversized": "87654321-4321-4321-4321-ba0987654321",
            }
            write_jsonl(codex / "session_index.jsonl", [
                {"id": ids["modern"], "thread_name": "Modern refactor", "updated_at": "2026-12-05T10:00:00Z"},
            ])

            # 1. Modern schema with wrappers, IDE preamble, developer/system/commentary/tools, and final answer.
            modern = write_jsonl(sessions_dir / f"2026/12/05/rollout-2026-12-05T09-00-00-{ids['modern']}.jsonl", [
                {"timestamp": "2026-12-05T09:00:00Z", "type": "session_meta", "payload": {"cwd": "/work/modern"}},
                {"timestamp": "2026-12-05T09:00:01Z", "type": "response_item", "payload": {
                    "type": "message", "role": "system", "content": [{"type": "input_text", "text": "System prompt secret"}],
                }},
                {"timestamp": "2026-12-05T09:00:02Z", "type": "response_item", "payload": {
                    "type": "message", "role": "developer", "content": [{"type": "input_text", "text": "Developer secret"}],
                }},
                {"timestamp": "2026-12-05T09:00:03Z", "type": "response_item", "payload": {
                    "type": "message", "role": "user", "content": [
                        {"type": "input_text", "text": "# AGENTS.md instructions for /work\n<INSTRUCTIONS>Hidden rules</INSTRUCTIONS>\n<permissions instructions>Hidden perms</permissions instructions>\n# Context from my IDE setup:\nOpen files: secret.py\n## My request for Codex:\nFix the login redirect loop.<system-reminder>Hidden reminder</system-reminder>"},
                    ],
                }},
                {"timestamp": "2026-12-05T09:00:04Z", "type": "response_item", "payload": {
                    "type": "function_call", "name": "shell", "arguments": "{\"cmd\":\"cat .env\"}",
                }},
                {"timestamp": "2026-12-05T09:00:05Z", "type": "response_item", "payload": {
                    "type": "function_call_output", "output": "API_KEY=do-not-leak",
                }},
                {"timestamp": "2026-12-05T09:00:06Z", "type": "response_item", "payload": {
                    "type": "reasoning", "summary": [{"type": "summary_text", "text": "Internal reasoning secret"}],
                }},
                {"timestamp": "2026-12-05T09:00:07Z", "type": "response_item", "payload": {
                    "type": "message", "role": "assistant", "phase": "commentary",
                    "content": [{"type": "output_text", "text": "Intermediate commentary secret"}],
                }},
                {"timestamp": "2026-12-05T09:00:08Z", "type": "response_item", "payload": {
                    "type": "message", "role": "assistant", "phase": "final_answer",
                    "content": [{"type": "output_text", "text": "Fixed the redirect loop in auth.py and passed tests."}],
                }},
                {"timestamp": "2026-12-05T09:01:00Z", "type": "response_item", "payload": {
                    "type": "message", "role": "user",
                    "content": [{"type": "input_text", "text": "Now add a regression test for expired cookies."}],
                }},
            ])
            # Older duplicate copy of modern in the same source must lose to the newer dated path.
            write_jsonl(sessions_dir / f"2026/12/04/rollout-2026-12-04T09-00-00-{ids['modern']}.jsonl", [
                {"timestamp": "2026-12-04T09:00:00Z", "type": "session_meta", "payload": {"cwd": "/work/stale"}},
                {"timestamp": "2026-12-04T09:00:01Z", "type": "response_item", "payload": {
                    "type": "message", "role": "user", "content": [{"type": "input_text", "text": "Stale copy prompt"}],
                }},
            ])

            # 2. Older event_msg-only schema with task_complete.
            write_jsonl(archived_dir / f"rollout-2026-11-01T10-00-00-{ids['event_only']}.jsonl", [
                {"timestamp": "2026-11-01T10:00:00Z", "type": "session_meta", "payload": {"cwd": "/work/events"}},
                {"timestamp": "2026-11-01T10:00:01Z", "type": "event_msg", "payload": {"type": "user_message", "message": "Audit the backup scripts."}},
                {"timestamp": "2026-11-01T10:00:02Z", "type": "event_msg", "payload": {"type": "agent_message", "phase": "commentary", "message": "Scanning files..."}},
                {"timestamp": "2026-11-01T10:00:03Z", "type": "event_msg", "payload": {"type": "task_complete", "last_agent_message": "All backup scripts verified cleanly."}},
            ])

            # 3. Legacy pre-envelope unwrapped schema (no type: session_meta, top-level message items, env cwd).
            write_jsonl(backup_dir / f"rollout-2025-09-01T10-00-00-{ids['legacy']}.jsonl", [
                {"id": ids["legacy"], "timestamp": "2025-09-01T10:00:00Z", "instructions": "Legacy system secret"},
                {"record_type": "state"},
                {"type": "message", "role": "user", "content": [{"type": "input_text", "text": "<environment_context>\n  <cwd>/work/legacy</cwd>\n</environment_context>"}]},
                {"type": "message", "role": "user", "content": [{"type": "input_text", "text": "Migrate the legacy CLI parser."}]},
                {"type": "function_call_output", "output": "LEGACY_TOOL_SECRET"},
                {"type": "message", "role": "assistant", "content": [{"type": "output_text", "text": "Migrated parser and updated unit tests."}]},
            ])

            # 4. Externally-tagged RolloutLine item schema.
            write_jsonl(backup_dir / f"rollout-2026-12-06T10-00-00-{ids['item_tagged']}.jsonl", [
                {"timestamp": "2026-12-06T10:00:00Z", "item": {"SessionMeta": {"cwd": "/work/tagged"}}},
                {"timestamp": "2026-12-06T10:00:01Z", "item": {"EventMsg": {"UserMessage": {"message": "Check externally tagged events."}}}},
                {"timestamp": "2026-12-06T10:00:02Z", "item": {"EventMsg": {"AgentMessage": {"message": "Externally tagged events look good."}}}},
            ])

            # 5. Compacted rollout.
            write_jsonl(backup_dir / f"rollout-2026-12-02T10-00-00-{ids['compacted']}.jsonl", [
                {"timestamp": "2026-12-02T10:00:00Z", "type": "session_meta", "payload": {"cwd": "/work/compacted"}},
                {"timestamp": "2026-12-02T10:05:00Z", "type": "compacted", "payload": {
                    "message": "Built the storage layer and verified SQLite WAL locks.",
                    "replacement_history": [
                        {"type": "message", "role": "user", "content": [{"type": "input_text", "text": "Implement storage layer"}]},
                        {"type": "message", "role": "assistant", "content": [{"type": "output_text", "text": "Storage layer passes."}]},
                    ],
                }},
            ])

            # 6. Image-only, tool-only, and oversized-only fallbacks.
            write_jsonl(backup_dir / f"rollout-2026-12-01T10-00-00-{ids['image_only']}.jsonl", [
                {"timestamp": "2026-12-01T10:00:00Z", "type": "session_meta", "payload": {"cwd": "/work/image"}},
                {"timestamp": "2026-12-01T10:00:01Z", "type": "response_item", "payload": {
                    "type": "message", "role": "user", "content": [{"type": "input_image", "image_url": "data:image/png;base64,AAA"}],
                }},
            ])
            write_jsonl(backup_dir / f"rollout-2026-12-01T11-00-00-{ids['tool_only']}.jsonl", [
                {"timestamp": "2026-12-01T11:00:00Z", "type": "session_meta", "payload": {"cwd": "/work/tools"}},
                {"timestamp": "2026-12-01T11:00:01Z", "type": "response_item", "payload": {
                    "type": "message", "role": "user", "content": [{"type": "input_text", "text": "<turn_aborted>Interrupted</turn_aborted>"}],
                }},
                {"timestamp": "2026-12-01T11:00:02Z", "type": "response_item", "payload": {
                    "type": "function_call_output", "output": "ONLY_TOOL_PAYLOAD",
                }},
            ])
            oversized_path = backup_dir / f"rollout-2026-12-01T12-00-00-{ids['oversized']}.jsonl"
            oversized_path.write_text(
                json.dumps({"timestamp": "2026-12-01T12:00:00Z", "type": "session_meta", "payload": {"cwd": "/work/big"}}) + "\n"
                + json.dumps({"type": "response_item", "payload": {"type": "message", "role": "user",
                    "content": [{"type": "input_text", "text": "x" * (picker.codex_archive.MAX_LINE + 128)}]}}) + "\n"
            )

            with patch.object(Path, "home", return_value=home), patch.dict(os.environ, {"CODEX_HOME": "", "PRESUME_CODEX_DIR": ""}):
                first = picker.codex_archive.build_handoffs()
                self.assertEqual(first, {"written": 8, "unchanged": 0, "no_text": 3, "skipped": 0})
                second = picker.codex_archive.build_handoffs()
                self.assertEqual(second, {"written": 0, "unchanged": 8, "no_text": 3, "skipped": 0})
                forced = picker.codex_archive.build_handoffs(force=True)
                self.assertEqual(forced, {"written": 8, "unchanged": 0, "no_text": 3, "skipped": 0})

                root = picker.codex_archive.handoffs()
                self.assertEqual(root.stat().st_mode & 0o777, 0o700)
                docs = {}
                for label, sid in ids.items():
                    artifact = root / f"{sid}.json"
                    self.assertEqual(artifact.stat().st_mode & 0o777, 0o600)
                    docs[label] = json.loads(artifact.read_text())

                modern_doc = docs["modern"]
                self.assertEqual(modern_doc["version"], picker.codex_archive.HANDOFF_VERSION)
                self.assertEqual(modern_doc["summary"], "Fix the login redirect loop.")
                self.assertEqual(modern_doc["last_message"], "Now add a regression test for expired cookies.")
                self.assertIn("Last answer (before the latest request):", modern_doc["handoff"])
                for expected in ("Fix the login redirect loop.", "Fixed the redirect loop in auth.py",
                                 "Now add a regression test for expired cookies."):
                    self.assertIn(expected, modern_doc["handoff"])
                for secret in ("System prompt secret", "Developer secret", "Hidden rules", "Hidden perms",
                               "secret.py", "Hidden reminder", "API_KEY=do-not-leak", "Internal reasoning secret",
                               "Intermediate commentary secret", "Stale copy prompt"):
                    self.assertNotIn(secret, modern_doc["handoff"])

                self.assertEqual(docs["event_only"]["parser_source"], "event_msg")
                self.assertIn("All backup scripts verified cleanly.", docs["event_only"]["handoff"])
                self.assertNotIn("Scanning files...", docs["event_only"]["handoff"])

                self.assertEqual(docs["legacy"]["cwd"], "/work/legacy")
                self.assertEqual(docs["legacy"]["summary"], "Migrate the legacy CLI parser.")
                self.assertIn("Migrated parser and updated unit tests.", docs["legacy"]["handoff"])
                for secret in ("Legacy system secret", "LEGACY_TOOL_SECRET"):
                    self.assertNotIn(secret, docs["legacy"]["handoff"])

                self.assertEqual(docs["item_tagged"]["summary"], "Check externally tagged events.")
                self.assertIn("Externally tagged events look good.", docs["item_tagged"]["handoff"])

                self.assertEqual(docs["compacted"]["parser_source"], "compacted")
                self.assertIn("Built the storage layer and verified SQLite WAL locks.", docs["compacted"]["handoff"])

                self.assertEqual(docs["image_only"]["status"], "no_text")
                self.assertEqual(docs["image_only"]["summary"], "[No text · image only]")
                self.assertEqual(docs["image_only"]["last_message"], "[Image]")
                self.assertEqual(docs["tool_only"]["status"], "no_text")
                self.assertEqual(docs["tool_only"]["summary"], "[No conversation text]")
                self.assertNotIn("ONLY_TOOL_PAYLOAD", docs["tool_only"]["handoff"])
                self.assertEqual(docs["oversized"]["status"], "no_text")
                self.assertEqual(docs["oversized"]["summary"], "[No text · oversized lines skipped]")

                # Cached previews show up in the picker rows.
                by_id = {row.session_id: row for row in picker.codex_sessions()}
                self.assertEqual(by_id[ids["modern"]].summary, "Fix the login redirect loop.")
                self.assertEqual(by_id[ids["modern"]].last_message, "Now add a regression test for expired cookies.")
                self.assertEqual(by_id[ids["legacy"]].summary, "Migrate the legacy CLI parser.")
                self.assertEqual(by_id[ids["image_only"]].last_message, "[Image]")

                # Stale cache refreshes when rollout content changes or cache version is outdated.
                with modern.open("a") as stream:
                    stream.write(json.dumps({
                        "timestamp": "2026-12-05T09:05:00Z", "type": "response_item",
                        "payload": {"type": "message", "role": "user",
                                    "content": [{"type": "input_text", "text": "Ship the cookie fix."}]},
                    }) + "\n")
                event_artifact = root / f"{ids['event_only']}.json"
                stale_doc = json.loads(event_artifact.read_text())
                stale_doc["version"] = 1
                event_artifact.write_text(json.dumps(stale_doc))
                refreshed = picker.codex_archive.build_handoffs()
                self.assertEqual(refreshed, {"written": 2, "unchanged": 6, "no_text": 3, "skipped": 0})
                self.assertEqual(json.loads((root / f"{ids['modern']}.json").read_text())["last_message"],
                                 "Ship the cookie fix.")

                # World-readable handoff is ignored by reads and rejected by writes.
                target = root / f"{ids['legacy']}.json"
                target.chmod(0o644)
                legacy_row = next(r for r in picker.codex_archive.discover_rollouts() if r.session_id == ids["legacy"])
                self.assertIsNone(picker.codex_archive.read_handoff(legacy_row))
                with self.assertRaisesRegex(ValueError, "not a private file"):
                    picker.codex_archive.build_handoffs()
                target.chmod(0o600)

                # Guard against placing handoffs inside Pi's Git-synced sessions repository.
                with self.assertRaisesRegex(psync.SyncError, "outside the Pi transcript repository"):
                    psync.update_codex_handoffs(root.parent)

    def test_encrypted_codex_history_gets_an_explicit_fallback(self):
        from pi_codex_archive import parse_rollout_stream, render_handoff, summarize_parsed

        raw = b'{"type":"response_item","payload":{"type":"compaction","encrypted_content":"ciphertext"}}\n'
        parsed = parse_rollout_stream(io.BytesIO(raw))
        self.assertFalse(parsed.has_text)
        self.assertEqual(summarize_parsed(parsed), ("[Encrypted Codex history]", "[No readable message]"))
        handoff = render_handoff(parsed, name="Fixture", cwd="/fixture")
        self.assertIn("encrypted compaction", handoff)
        self.assertNotIn("ciphertext", handoff)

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

    def test_pi_last_message_follows_persisted_branch_not_last_raw_prompt(self):
        entries = [
            {"type": "session", "id": "tree", "cwd": "/work", "timestamp": "2026-12-05T08:00:00Z"},
            {"type": "message", "id": "one", "parentId": None, "timestamp": "2026-12-05T09:00:00Z",
             "message": {"role": "user", "content": "Active branch"}},
            {"type": "message", "id": "two", "parentId": "one", "timestamp": "2026-12-05T10:00:00Z",
             "message": {"role": "user", "content": "Other branch"}},
            {"type": "custom", "id": "three", "parentId": "one", "timestamp": "2026-12-05T11:00:00Z"},
        ]
        raw = "".join(json.dumps(e) + "\n" for e in entries).encode()
        row, activity = picker.inspect_session(io.BytesIO(raw), Path("fixture.jsonl"))
        self.assertEqual(row.last_message, "Active branch")
        self.assertEqual(row.worked_at, picker.timestamp("2026-12-05T10:00:00Z"))
        self.assertEqual(activity, (row.worked_at, 2))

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
