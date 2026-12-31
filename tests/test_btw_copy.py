import contextlib
import errno
import fcntl
import json
import os
from pathlib import Path
import pty
import re
import select
import shutil
import signal
import struct
import subprocess
import sys
import tempfile
import termios
import time
import unittest

ROOT = Path(__file__).resolve().parents[1]
PI = Path.home() / ".pi/agent/bin/pi"
PACKAGE = Path.home() / ".pi/agent/npm/node_modules/@luxass/pi-btw"
PATCH = ROOT / "patches/pi-btw-0.2.3-copy.patch"
ANSI = re.compile(rb"\x1b(?:\[[0-?]*[ -/]*[@-~]|\][^\x07\x1b]*(?:\x07|\x1b\\))")
REPLY = "Side **reply**: 界🙂 tail\n\nsecond line"


@unittest.skipUnless(os.access(PI, os.X_OK) and (PACKAGE / "package.json").is_file(),
                     "needs Pi and the optional /btw package")
class BtwClipboardTests(unittest.TestCase):
    def open_popup(self, mode, *, auto_copy=True):
        if json.loads((PACKAGE / "package.json").read_text()).get("version") != "0.2.3":
            self.skipTest("clipboard patch targets the pinned 0.2.3 package")
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        package = root / "btw"
        shutil.copytree(PACKAGE, package)
        cmd = ["git", "-C", str(package), "apply"]
        if subprocess.run([*cmd, "--check", "--reverse", str(PATCH)], capture_output=True).returncode:
            subprocess.run([*cmd, str(PATCH)], check=True, capture_output=True)

        agent = root / "agent"
        agent.mkdir()
        (agent / "settings.json").write_text(json.dumps({"fullscreenCopyOnSelect": auto_copy}))
        (agent / "keybindings.json").write_text(json.dumps({"app.message.copy": ["ctrl+o"]}))
        clipboard = root / "clipboard"
        wlcopy = root / "wl-copy"
        wlcopy.write_text(f"#!{sys.executable}\nimport sys\nfrom pathlib import Path\n"
                          f"Path({str(clipboard)!r}).write_bytes(sys.stdin.buffer.read())\n")
        wlcopy.chmod(0o700)
        stamp = "2026-03-01T00:00:00.000Z"
        reply = dict(role="assistant", api="openai-responses", provider="openai-codex", model="gpt-6.2-sol",
                     timestamp=1772323200000, stopReason="stop", content=[dict(type="text", text=REPLY)],
                     usage=dict(input=1, output=1, cacheRead=0, cacheWrite=0, totalTokens=2, cost=dict(total=0)))
        session = root / "fixture.jsonl"
        entries = [dict(type="session", version=3, id="btw-copy", timestamp=stamp, cwd=str(root)),
                   dict(type="message", id="12345678", parentId=None, timestamp=stamp,
                        message=dict(role="user", timestamp=1772323200000, content="Main transcript only")),
                   dict(type="custom", customType="btw-exchange", id="23456789", parentId="12345678",
                        timestamp=stamp, data=dict(question="Side question", answer=reply))]
        session.write_text("".join(json.dumps(e) + "\n" for e in entries))
        env = {key: val for key, val in os.environ.items() if not key.startswith("PI_SESSION_")
               and key not in {"PI_CODING_AGENT_SESSION_DIR", "PI_TUI_WRITE_LOG"}}
        env.update(PI_CODING_AGENT_DIR=str(agent), TERM="xterm-256color", WAYLAND_DISPLAY="fixture",
                   PATH=f"{root}:{os.environ['PATH']}", PSYNC_DISABLE="1")
        pid, fd = pty.fork()
        if not pid:
            fcntl.ioctl(0, termios.TIOCSWINSZ, struct.pack("HHHH", 30, 100, 0, 0))
            os.chdir(root)
            os.execve(PI, [str(PI), "--offline", "--no-approve", "--no-skills", "--no-context-files",
                           "--tui-mode", mode, "--use-theme", "dark", "-e", str(package / "src/index.ts"),
                           "--session", str(session)], env)

        def cleanup():
            with contextlib.suppress(ProcessLookupError):
                os.kill(pid, signal.SIGKILL)
            os.close(fd)
            os.waitpid(pid, 0)
        self.addCleanup(cleanup)

        self.wait(fd, b"Main transcript only")
        os.write(fd, b"/btw\r")
        self.wait(fd, b"Continue side thread")
        os.write(fd, b"\r")
        frame = self.wait(fd, b"/copy")
        return fd, clipboard, frame, session

    def wait(self, fd, marker):
        output = bytearray()
        deadline = time.monotonic() + 7
        while time.monotonic() < deadline:
            if select.select([fd], [], [], .05)[0]:
                try:
                    output.extend(os.read(fd, 65536))
                except OSError as exc:
                    if exc.errno != errno.EIO:
                        raise
                    break
                if marker in ANSI.sub(b"", output):
                    return bytes(output)
        self.fail(f"Did not see {marker!r}; output: {ANSI.sub(b'', output)[-750:]!r}")

    def select_reply(self, fd, frame):
        lines = re.split(rb"\x1b\[(\d+);1H", frame)
        row = next(int(y) for y, line in zip(lines[1::2], lines[2::2]) if b"Side reply:" in ANSI.sub(b"", line))
        # Column 28 hits the second cell of 界; release outside both edges of the popup.
        os.write(fd, f"\x1b[<0;28;{row}M\x1b[<32;99;29M\x1b[<0;99;29m".encode())

    def test_mouse_copy_stays_in_popup_and_preserves_wide_graphemes(self):
        fd, clipboard, frame, _ = self.open_popup("fullscreen")
        self.select_reply(fd, frame)
        self.wait(fd, b"Copied")
        self.assertEqual(clipboard.read_text(), "界🙂 tail\n\nsecond line")

    def test_copy_command_prefers_selection_when_auto_copy_is_off(self):
        fd, clipboard, frame, _ = self.open_popup("fullscreen", auto_copy=False)
        self.select_reply(fd, frame)
        self.wait(fd, b"tail")
        self.assertFalse(clipboard.exists())
        os.write(fd, b"/copy\r")
        self.wait(fd, b"Copied")
        self.assertEqual(clipboard.read_text(), "界🙂 tail\n\nsecond line")

    def test_copy_command_and_shortcut_copy_latest_markdown_without_submitting(self):
        fd, clipboard, _, session = self.open_popup("regular")
        before = session.read_bytes()
        os.write(fd, b"/copy\r")
        self.wait(fd, b"Copied")
        self.assertEqual(clipboard.read_text(), REPLY)
        clipboard.unlink()
        os.write(fd, b"Unsaved side draft\x0f")
        frame = self.wait(fd, b"Copied")
        self.assertIn(b"Unsaved side draft", ANSI.sub(b"", frame))
        self.assertEqual(clipboard.read_text(), REPLY)
        self.assertEqual(session.read_bytes(), before)
