import fcntl
import importlib.machinery
import importlib.util
import json
import os
from pathlib import Path
import pty
import select
import shutil
import struct
import subprocess
import sys
import tempfile
import termios
import threading
import time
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

    def test_pi_loads_first_and_agy_buffers_until_background_load_finishes(self):
        gate = threading.Event()
        started = threading.Event()
        real_load = self.amod.load_sessions

        def slow_agy_load(*args, **kwargs):
            started.set()
            gate.wait(timeout=5)
            return real_load(*args, **kwargs)

        with mock.patch.object(self.amod, "load_sessions", side_effect=slow_agy_load):
            ctrl = self.xmod.UnifiedPickerController(
                pi_root=self.pi_sessions,
                agy_data_dir=self.agy_dir,
                agy_archive_db=self.agy_db,
                aresume_mod=self.amod,
                async_sync=None,
                client_cmd="client",
            )
            ctrl.load_initial_and_start_background()
            self.assertEqual(ctrl.pi_state, "ready")
            self.assertTrue(started.wait(timeout=2), "Antigravity background loader did not start")
            self.assertEqual(ctrl.agy_state, "loading")

            prompt, label, header, rows = ctrl.initial_view()
            self.assertIn("Pi session", prompt)
            self.assertEqual(label, " Summary ")
            self.assertIn("Pi", header)
            self.assertIn(b"1:0\t", rows)
            self.assertEqual(ctrl.handle_action("left"), "backward-char")

            # Switch to Antigravity while background index is still loading.
            right_act = ctrl.handle_action("right")
            self.assertIn("change-prompt(Antigravity › )", right_act)
            self.assertIn("reload(true)", right_act)
            self.assertIn("Loading Antigravity sessions", right_act)
            self.assertEqual(ctrl.handle_action("right"), "forward-char")
            # Pressing Enter on stale Pi token or empty token while buffering is ignored.
            self.assertEqual(ctrl.handle_action("enter", "1:0"), "")
            self.assertEqual(ctrl.handle_action("enter", ""), "")

            # First load event after reload(true) starts the blocking rows reload.
            load_1 = ctrl.handle_action("load")
            self.assertEqual(load_1, "reload(client rows 2)")

            fetched = []
            def do_fetch():
                fetched.append(ctrl.fetch_rows(2))

            t = threading.Thread(target=do_fetch)
            t.start()
            time.sleep(0.05)
            self.assertTrue(t.is_alive(), "fetch_rows should wait while Antigravity is still loading")

            # Release background loader -> rows arrive and second load replaces loading header.
            gate.set()
            t.join(timeout=3)
            self.assertFalse(t.is_alive())
            self.assertEqual(len(fetched), 1)
            self.assertIn(b"2:0\t", fetched[0])
            self.assertIn(b"Agy Work", fetched[0])

            load_2 = ctrl.handle_action("load")
            self.assertTrue(load_2.startswith("change-header:"))
            self.assertNotIn("Loading Antigravity sessions", load_2)
            self.assertEqual(ctrl.handle_action("enter", "2:0"), "accept")

            picked = ctrl.resolve_selection(fetched[0])
            self.assertIsNotNone(picked)
            self.assertEqual(picked[0], "agy")
            self.assertEqual(picked[1].session_id, "11111111-1111-1111-1111-111111111111")
            ctrl.close()

    def test_left_arrow_during_agy_buffering_cancels_wait_and_subsequent_right_is_instant(self):
        gate = threading.Event()
        started = threading.Event()
        real_load = self.amod.load_sessions

        def slow_agy_load(*args, **kwargs):
            started.set()
            gate.wait(timeout=5)
            return real_load(*args, **kwargs)

        with mock.patch.object(self.amod, "load_sessions", side_effect=slow_agy_load):
            ctrl = self.xmod.UnifiedPickerController(
                pi_root=self.pi_sessions,
                agy_data_dir=self.agy_dir,
                agy_archive_db=self.agy_db,
                aresume_mod=self.amod,
                async_sync=None,
                client_cmd="client",
            )
            ctrl.load_initial_and_start_background()
            ctrl.initial_view()
            self.assertTrue(started.wait(timeout=2))

            ctrl.handle_action("right")
            ctrl.handle_action("load")  # enters wait phase for gen 2

            fetched = []
            t = threading.Thread(target=lambda: fetched.append(ctrl.fetch_rows(2)))
            t.start()
            time.sleep(0.05)
            self.assertTrue(t.is_alive())

            # Press Left arrow while still buffering -> switches immediately to Pi and unblocks old fetch!
            left_act = ctrl.handle_action("left")
            self.assertIn("change-prompt(Pi session › )", left_act)
            self.assertIn("reload(client rows 3)", left_act)
            t.join(timeout=2)
            self.assertFalse(t.is_alive())
            self.assertEqual(fetched, [b""])

            pi_rows = ctrl.fetch_rows(3)
            self.assertIn(b"3:0\t", pi_rows)
            self.assertIn(b"pi-proj", pi_rows)

            # Finish Antigravity background load -> next Right arrow is instant (no reload(true) or loading header).
            gate.set()
            deadline = time.monotonic() + 3
            while ctrl.agy_state != "ready" and time.monotonic() < deadline:
                time.sleep(0.02)
            self.assertEqual(ctrl.agy_state, "ready")

            right_again = ctrl.handle_action("right")
            self.assertNotIn("reload(true)", right_again)
            self.assertNotIn("Loading Antigravity sessions", right_again)
            self.assertIn("reload(client rows 4)", right_again)
            agy_rows = ctrl.fetch_rows(4)
            self.assertIn(b"4:0\t", agy_rows)
            self.assertIn(b"Agy Work", agy_rows)
            ctrl.close()

    def test_ctrl_x_archives_in_place_without_exiting(self):
        ctrl = self.xmod.UnifiedPickerController(
            pi_root=self.pi_sessions,
            agy_data_dir=self.agy_dir,
            agy_archive_db=self.agy_db,
            aresume_mod=self.amod,
            async_sync=None,
            client_cmd="client",
        )
        ctrl.load_initial_and_start_background()
        ctrl.initial_view()

        act = ctrl.handle_action("ctrl-x", "1:0")
        self.assertIn("Archived.", act)
        self.assertIn("No active Pi sessions.", act)
        self.assertTrue(ctrl.pi_archive_dirty)
        self.assertEqual(ctrl.fetch_rows(2), b"")

        # Alt+A shows archived session, Ctrl+X restores it.
        alt_a = ctrl.handle_action("alt-a")
        self.assertIn("Pi archived › ", alt_a)
        ctrl.handle_action("load")
        # Wait for codex loader if triggered
        deadline = time.monotonic() + 3
        while ctrl.pi_codex_state == "loading" and time.monotonic() < deadline:
            time.sleep(0.02)
        archived_rows = ctrl.fetch_rows(ctrl.gen)
        self.assertIn(b"pi-proj", archived_rows)
        ctrl.close()

    @unittest.skipUnless(shutil.which("fzf"), "fzf is required for PTY picker test")
    def test_live_fzf_single_process_buffering_and_tab_switch_pty(self):
        gate_file = self.tmp / "release_agy"
        out_file = self.tmp / "picked.json"
        runner = self.tmp / "run_picker.py"
        runner.write_text(f"""import importlib.machinery, importlib.util, json, sys, time
from pathlib import Path

def load_mod(name, path):
    loader = importlib.machinery.SourceFileLoader(name, str(path))
    spec = importlib.util.spec_from_loader(name, loader)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    loader.exec_module(mod)
    return mod

xmod = load_mod("xresume_live", {str(SCRIPT)!r})
amod = load_mod("aresume_live", {str(ROOT / "tools" / "aresume")!r})
real_load = amod.load_sessions
gate = Path({str(gate_file)!r})

def gated_load(*args, **kwargs):
    deadline = time.monotonic() + 10
    while not gate.exists() and time.monotonic() < deadline:
        time.sleep(0.02)
    return real_load(*args, **kwargs)

amod.load_sessions = gated_load
picked = xmod.select_unified(
    pi_root=Path({str(self.pi_sessions)!r}),
    agy_data_dir=Path({str(self.agy_dir)!r}),
    agy_archive_db=Path({str(self.agy_db)!r}),
    aresume_mod=amod,
    async_sync=None,
)
Path({str(out_file)!r}).write_text(json.dumps(
    None if picked is None else [picked[0], getattr(picked[1], "session_id", getattr(picked[1], "name", ""))]
))
""", encoding="utf-8")

        master, slave = pty.openpty()
        fcntl.ioctl(slave, termios.TIOCSWINSZ, struct.pack("HHHH", 24, 110, 0, 0))

        def set_ctty():
            os.setsid()
            fcntl.ioctl(slave, termios.TIOCSCTTY, 0)

        proc = subprocess.Popen(
            [sys.executable, str(runner)],
            stdin=slave,
            stdout=slave,
            stderr=slave,
            preexec_fn=set_ctty,
            close_fds=True,
        )
        os.close(slave)

        def drain(dur: float) -> bytes:
            buf = b""
            end = time.monotonic() + dur
            while time.monotonic() < end:
                r, _, _ = select.select([master], [], [], 0.03)
                if r:
                    try:
                        buf += os.read(master, 65536)
                    except OSError:
                        break
            return buf

        try:
            boot = drain(0.45)
            self.assertIn(b"pi-proj", boot)
            self.assertIsNone(proc.poll())

            # Press Right arrow while Antigravity is still gated -> stays in fzf, shows buffering banner + spinner!
            os.write(master, b"\x1b[C")
            loading = drain(0.35)
            self.assertIn(b"Loading Antigravity sessions", loading)
            self.assertTrue(any(ch.encode("utf-8") in loading for ch in "⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏"), "expected fzf spinner while buffering")

            # Pressing Enter while buffering must NOT exit or select Pi.
            os.write(master, b"\r")
            time.sleep(0.15)
            self.assertIsNone(proc.poll())

            # Release Antigravity loader -> Antigravity session appears automatically!
            gate_file.write_text("go")
            loaded = drain(0.6)
            self.assertIn(b"Agy Work", loaded)

            # Flip Left to Pi and back Right to Antigravity (now instant!) then press Enter.
            os.write(master, b"\x1b[D")
            back_pi = drain(0.25)
            self.assertIn(b"pi-proj", back_pi)

            os.write(master, b"\x1b[C")
            back_agy = drain(0.25)
            self.assertIn(b"Agy Work", back_agy)
            self.assertNotIn(b"Loading Antigravity sessions", back_agy)

            os.write(master, b"\r")
            proc.wait(timeout=5)
        finally:
            if proc.poll() is None:
                proc.terminate()
                proc.wait(timeout=3)
            os.close(master)

        self.assertEqual(proc.returncode, 0)
        self.assertEqual(json.loads(out_file.read_text()), ["agy", "11111111-1111-1111-1111-111111111111"])

    @unittest.skipUnless(shutil.which("fzf"), "fzf is required for PTY picker test")
    def test_live_fzf_esc_while_buffering_exits_cleanly(self):
        gate_file = self.tmp / "never_released"
        runner = self.tmp / "run_esc.py"
        runner.write_text(f"""import importlib.machinery, importlib.util, sys, time
from pathlib import Path

def load_mod(name, path):
    loader = importlib.machinery.SourceFileLoader(name, str(path))
    spec = importlib.util.spec_from_loader(name, loader)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    loader.exec_module(mod)
    return mod

xmod = load_mod("xresume_esc", {str(SCRIPT)!r})
amod = load_mod("aresume_esc", {str(ROOT / "tools" / "aresume")!r})
gate = Path({str(gate_file)!r})

def slow_load(*args, **kwargs):
    deadline = time.monotonic() + 10
    while not gate.exists() and time.monotonic() < deadline:
        time.sleep(0.05)
    return []

amod.load_sessions = slow_load
picked = xmod.select_unified(
    pi_root=Path({str(self.pi_sessions)!r}),
    agy_data_dir=Path({str(self.agy_dir)!r}),
    agy_archive_db=Path({str(self.agy_db)!r}),
    aresume_mod=amod,
    async_sync=None,
)
assert picked is None, picked
""", encoding="utf-8")

        master, slave = pty.openpty()
        fcntl.ioctl(slave, termios.TIOCSWINSZ, struct.pack("HHHH", 24, 110, 0, 0))

        def set_ctty():
            os.setsid()
            fcntl.ioctl(slave, termios.TIOCSCTTY, 0)

        proc = subprocess.Popen(
            [sys.executable, str(runner)],
            stdin=slave,
            stdout=slave,
            stderr=slave,
            preexec_fn=set_ctty,
            close_fds=True,
        )
        os.close(slave)

        try:
            time.sleep(0.35)
            os.write(master, b"\x1b[C")  # Switch to Antigravity (buffering)
            time.sleep(0.2)
            os.write(master, b"\x1b")    # Esc while buffering
            proc.wait(timeout=3)
        finally:
            if proc.poll() is None:
                proc.terminate()
                proc.wait(timeout=3)
            os.close(master)

        self.assertEqual(proc.returncode, 0)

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
