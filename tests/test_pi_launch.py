import contextlib
import errno
import fcntl
import json
import os
from pathlib import Path
import pty
import select
import shutil
import signal
import subprocess
import tempfile
import time
import unittest

PSYNC = Path(__file__).resolve().parents[1] / "tools/psync"


class LaunchTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.remote = self.root / "remote.git"
        self.bin = self.root / "bin"
        self.bin.mkdir()
        self.repo = self.root / "agent/sessions"
        self.path = "--project--/2026-12-04T12-00-00-123Z_exit-test.jsonl"
        self.git = shutil.which("git")
        self.env = dict(os.environ, HOME=str(self.root), PATH=f"{self.bin}:{os.environ['PATH']}",
                        PI_CODING_AGENT_DIR=str(self.repo.parent), PI_CODING_AGENT_SESSION_DIR="", PSYNC_DISABLE="",
                        PSYNC_PI_BIN=str(self.bin / "raw-pi"), MOCK_REMOTE=str(self.remote), REAL_GIT=self.git,
                        TEST_ROOT=str(self.root), TEST_PATH=self.path, LC_ALL="C",
                        GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL="/dev/null",
                        GIT_AUTHOR_NAME="test", GIT_AUTHOR_EMAIL="test@example.test",
                        GIT_COMMITTER_NAME="test", GIT_COMMITTER_EMAIL="test@example.test")
        self.git_run("init", "--bare", "-b", "main", str(self.remote))
        for name in ("pi", "presume", "psync"):
            (self.bin / name).symlink_to(PSYNC)
        self.executable("gh", '''#!/bin/sh
printf '%s\n' '{"visibility":"private","full_name":"test/pi-sessions"}'
''')
        self.executable("git", '''#!/bin/sh
case " $* " in
    *" push "*)
        if [ -f "$TEST_ROOT/offline" ]; then
            echo "fixture network failure" >&2
            exit 1
        fi
        if [ -f "$TEST_ROOT/pause-push" ]; then
            printf 'Writing fixture objects: 50%%\\r' >&2
            while [ -f "$TEST_ROOT/pause-push" ]; do sleep 0.05; done
        fi ;;
esac
case " $* " in
    *" fetch "*|*" push "*)
        exec "$REAL_GIT" -c "url.$MOCK_REMOTE.insteadOf=https://github.com/test/pi-sessions.git" "$@" ;;
esac
exec "$REAL_GIT" "$@"
''')
        self.executable("raw-pi", '''#!/usr/bin/env python3
import json, os, signal, sys, time
from pathlib import Path
root = Path(os.environ['TEST_ROOT'])
(root / 'argv').write_text(json.dumps([os.getcwd(), *sys.argv[1:]]))
if '--version' in sys.argv or '--mode' in sys.argv:
    sys.exit(0)
path = Path(os.environ['PI_CODING_AGENT_DIR'], 'sessions', os.environ['TEST_PATH'])
if '-c' in sys.argv:
    assert path.is_file(), 'must pull before Pi starts'
path.parent.mkdir(exist_ok=True)
path.write_text(json.dumps(dict(type='session', version=3, id='exit-test', cwd=os.getcwd())) + '\\n')
def finish(signum=None, frame=None):
    signal.signal(signal.SIGHUP, signal.SIG_IGN)
    signal.signal(signal.SIGTERM, signal.SIG_IGN)
    time.sleep(0.15)
    with path.open('a') as stream:
        stream.write('"flushed"}\\n')
    sys.exit(128 + signum if signum else 0)
signal.signal(signal.SIGHUP, finish)
signal.signal(signal.SIGTERM, finish)
with path.open('a') as stream:
    stream.write('{"marker":')
(root / 'ready').touch()
if os.environ.get('WAIT_FOR_EXIT') == '1':
    while not (root / 'release').exists():
        time.sleep(0.02)
finish()
''')
        self.run_cli("psync", "init", "test/pi-sessions")

    def executable(self, name, body):
        script = self.bin / name
        script.write_text(body)
        script.chmod(0o700)

    def run_cli(self, name, *args, env=None):
        return subprocess.run([self.bin / name, *args], cwd=self.root, env=env or self.env,
                              check=True, capture_output=True, text=True, timeout=10)

    def git_run(self, *args, check=True):
        return subprocess.run([self.git, *args], env=self.env, check=check, capture_output=True, text=True, timeout=10)

    def remote_content(self):
        return self.git_run("-C", str(self.remote), "show", f"main:{self.path}", check=False).stdout

    def await_true(self, predicate):
        limit = time.monotonic() + 10
        while time.monotonic() < limit:
            if value := predicate():
                return value
            time.sleep(0.04)
        log = self.repo / ".git/psync-terminal-close.log"
        self.fail(log.read_text() if log.exists() else "timed out waiting for Pi or its sync worker")

    def run_terminal(self, name, *args, event=None):
        self.terminal_output = ""
        pid, master = pty.fork()
        if not pid:
            os.chdir(self.root)
            wait = event in ("hangup", "kill-wrapper")
            os.execve(self.bin / name, [name, *args], {**self.env, "WAIT_FOR_EXIT": "1" if wait else "0"})
        status = None
        try:
            self.await_true((self.root / "ready").exists)
            if event in ("hangup", "kill-wrapper"):
                self.assertNotIn('"flushed"', self.remote_content(), "must not push before Pi flushes the file")
            if event == "hangup":
                os.close(master)
                master = None
            elif event == "kill-wrapper":
                os.kill(pid, signal.SIGKILL)
                (self.root / "release").touch()
            elif event == "hangup-during-push":
                output = bytearray()

                def transfer_visible():
                    if select.select([master], [], [], 0)[0]:
                        output.extend(os.read(master, 4096))
                    return b"Writing fixture objects: 50%\r" in output

                self.await_true(transfer_visible)
                self.assertFalse(self.remote_content(), "progress must appear before Git finishes")
                os.close(master)
                master = None
                (self.root / "pause-push").unlink()
            _, status = self.await_true(lambda: (r := os.waitpid(pid, os.WNOHANG))[0] and r)
            if event is None:
                output = bytearray()
                try:
                    while chunk := os.read(master, 4096):
                        output.extend(chunk)
                except OSError as exc:
                    if exc.errno != errno.EIO:  # Linux PTYs signal EOF with EIO.
                        raise
                self.terminal_output = output.decode()
            return os.waitstatus_to_exitcode(status)
        finally:
            if event == "hangup-during-push":
                (self.root / "pause-push").unlink(missing_ok=True)
            if master is not None:
                os.close(master)
            if status is None:
                with contextlib.suppress(ProcessLookupError):
                    os.kill(pid, signal.SIGKILL)
                os.waitpid(pid, 0)

    def test_plain_pi_pushes_before_returning(self):
        self.assertEqual(self.run_terminal("pi"), 0)
        self.assertEqual(json.loads((self.root / "argv").read_text()), [str(self.root)])
        self.assertIn('"flushed"', self.remote_content())
        for message in ("Pulling sessions", "No remote updates", "Syncing sessions on exit", "Pushed session updates"):
            self.assertIn(f"psync: {message}", self.terminal_output)
        self.assertEqual(self.run_terminal("pi"), 0)
        self.assertIn("psync: Nothing to push.", self.terminal_output)

    def test_pi_reports_sync_deferred_to_another_session(self):
        with (self.repo / ".git/psync-active.lock").open("ab") as lock:
            fcntl.flock(lock, fcntl.LOCK_SH)
            self.assertEqual(self.run_terminal("pi"), 0)
            self.assertIn("skipping pull", self.terminal_output)
            self.assertIn("leaving sync to it", self.terminal_output)
            self.assertFalse(self.remote_content())

    def seed_remote(self):
        clone = self.root / "other"
        self.git_run("clone", str(self.remote), str(clone))
        seed = clone / self.path
        seed.parent.mkdir()
        seed.write_text(json.dumps(dict(type="session", version=3, id="exit-test", cwd=str(self.root))) + "\n")
        for args in (("add", "."), ("commit", "-m", "seed"), ("push", "origin", "main")):
            self.git_run("-C", str(clone), *args)

    def test_manual_pull_and_push_report_updates_and_noops(self):
        self.seed_remote()
        output = self.run_cli("psync", "pull").stderr
        self.assertIn("psync: Pulling sessions...", output)
        self.assertRegex(output, r"main\s+-> origin/main")
        self.assertIn("Counting objects:", output)
        self.assertIn("psync: Pulled session updates.", output)
        self.assertIn("psync: No remote updates.", self.run_cli("psync", "pull").stderr)
        with (self.repo / self.path).open("a") as stream:
            stream.write('"flushed"\n')
        output = self.run_cli("psync", "push").stderr
        self.assertIn("psync: Pushing sessions...", output)
        self.assertIn("Pushing to ", output)
        self.assertIn("Writing objects:", output)
        self.assertIn("psync: Pushed session updates.", output)
        self.assertIn('"flushed"', self.remote_content())
        self.assertIn("psync: Nothing to push.", self.run_cli("psync", "push").stderr)

    def test_manual_push_reports_pull_when_only_remote_has_updates(self):
        self.seed_remote()
        self.assertIn("psync: Nothing to push; pulled session updates instead.", self.run_cli("psync", "push").stderr)
        self.assertTrue((self.repo / self.path).is_file())

    def test_continue_pulls_first_and_pushes_after_terminal_hangup(self):
        self.seed_remote()
        self.run_terminal("pi", "-c", event="hangup")
        self.assertEqual(json.loads((self.root / "argv").read_text()), [str(self.root), "-c"])
        log = self.repo / ".git/psync-terminal-close.log"
        self.await_true(lambda: log.exists() and "Pushed session updates." in log.read_text())
        self.assertIn('"flushed"', self.remote_content())

    def test_live_git_progress_survives_closing_terminal_mid_push(self):
        (self.root / "pause-push").touch()
        self.run_terminal("pi", event="hangup-during-push")
        log = self.repo / ".git/psync-terminal-close.log"
        self.await_true(lambda: log.exists() and "Pushed session updates." in log.read_text())
        self.assertIn("Writing fixture objects: 50%", log.read_text())
        self.assertIn('"flushed"', self.remote_content())

    def test_detached_worker_survives_wrapper_death(self):
        self.assertEqual(self.run_terminal("psync", "pi", event="kill-wrapper"), -signal.SIGKILL)
        self.await_true(lambda: '"flushed"' in self.remote_content())

    def test_presume_dispatches_picker_result(self):
        selected = self.repo / "--project--/2026-12-04T12-00-00-123Z_selected.jsonl"
        selected.parent.mkdir()
        selected.write_text(json.dumps(dict(type="session", version=3, id="selected", cwd=str(self.root))) + "\n")
        self.executable("fzf", "#!/bin/sh\nprintf '\\0\\0%s\\tselected\\0' 0\n")
        self.assertEqual(self.run_terminal("presume", "--cwd-only"), 0)
        self.assertEqual(json.loads((self.root / "argv").read_text()),
                         [str(self.root), "--session", str(selected)])
        self.assertIn("psync: No remote updates.", self.terminal_output)
        self.assertIn("psync: Pushed session updates.", self.terminal_output)
        self.assertIn('"flushed"', self.remote_content())

    def test_failed_exit_push_is_logged_and_recoverable(self):
        marker = self.root / "offline"
        marker.touch()
        self.assertEqual(self.run_terminal("pi"), 0)
        self.assertIn("psync: automatic sync failed", self.terminal_output)
        self.assertFalse(self.remote_content())
        self.assertIn('"flushed"', self.git_run("-C", str(self.repo), "show", f"HEAD:{self.path}").stdout)
        log = self.repo / ".git/psync-terminal-close.log"
        self.assertIn("fixture network failure", log.read_text())
        marker.unlink()
        self.run_cli("psync", "push")
        self.assertIn('"flushed"', self.remote_content())

    def test_passthrough_uses_real_pi_without_sync(self):
        managed = self.root / ".pi/agent/bin/pi"
        managed.parent.mkdir(parents=True)
        managed.symlink_to(self.bin / "raw-pi")
        for args in [("--version",), ("--mode", "rpc")]:
            self.run_cli("pi", *args, env={**self.env, "PSYNC_PI_BIN": ""})
            self.assertEqual(json.loads((self.root / "argv").read_text()), [str(self.root), *args])
        self.assertFalse((self.repo / ".git/psync-terminal-close.log").exists())
