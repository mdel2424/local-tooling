import contextlib
import errno
import fcntl
import json
import os
from pathlib import Path
import pty
import re
import select
import signal
import struct
import tempfile
import termios
import time
import unittest

PI = Path.home() / ".pi/agent/bin/pi"
EXTENSION = Path(__file__).resolve().parents[1] / "pi/reading-view.ts"
ANSI = re.compile(rb"\x1b(?:\[[0-?]*[ -/]*[@-~]|\][^\x07\x1b]*(?:\x07|\x1b\\))")


@unittest.skipUnless(os.access(PI, os.X_OK), "needs a managed Pi installation")
class ReadingViewTests(unittest.TestCase):
    def open_pi(self, theme, mode):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        agent = root / "agent"
        agent.mkdir()
        (agent / "settings.json").write_text(json.dumps({"terminal": {"trueColor": True}}))
        stamp = "2026-03-01T00:00:00.000Z"
        entries = [dict(type="session", version=3, id="reader", timestamp=stamp, cwd=str(root))]

        def append(entry_id, parent, **message):
            entries.append(dict(type="message", id=entry_id, parentId=parent, timestamp=stamp,
                                message=dict(timestamp=1772323200000, **message)))

        def answer(entry_id, blocks, *, stop="stop"):
            append(entry_id, "00000002" if stop == "error" else "00000000", role="assistant",
                   provider="openai", api="openai-responses", model="fixture", stopReason=stop,
                   content=blocks, usage=dict(input=1, output=1, cacheRead=0, cacheWrite=0,
                                              totalTokens=2, cost=dict(total=0)))

        append("00000000", None, role="user", content="Reader test prompt")
        answer("00000001", [dict(type="text", text="ABANDONED_BRANCH")])
        paragraph = "MEASURE_START " + "alpha " * 10 + "MEASURE_NEXT " + "bravo " * 12
        reply = ["# Reader beginning", paragraph,
                 "Research with `inline code`, **bold text**, and [a source](https://example.com/source).",
                 "| Detail | Note | Number | Source |\n|---|---|---|---|\n| Wide table | Narrow pane | 42 | A citation |",
                 "```sh\n" + "echo " + "x" * 140 + "\n```",
                 *[f"## Section {i:02}\n\nA paragraph with Unicode: 東京, café, and 👋." for i in range(20)],
                 "Reader final marker"]
        answer("00000002", [dict(type="text", text="\n\n".join(reply))])
        answer("00000003", [dict(type="thinking", thinking="NOT_READER_TEXT")], stop="error")
        session = root / "fixture.jsonl"
        session.write_text("".join(json.dumps(e) + "\n" for e in entries))
        env = {key: value for key, value in os.environ.items() if not key.startswith("PI_SESSION_")
               and key not in {"PI_CODING_AGENT_SESSION_DIR", "PI_TUI_WRITE_LOG", "NO_COLOR"}}
        env.update(TERM="xterm-256color", COLORTERM="truecolor", PI_CODING_AGENT_DIR=str(agent), PSYNC_DISABLE="1")
        pid, fd = pty.fork()
        if not pid:
            self.resize(0, 34, 132)
            os.chdir(root)
            os.execve(PI, [str(PI), "--offline", "--no-approve", "--tui-mode", mode, "--use-theme", theme,
                           "-e", str(EXTENSION), "--session", str(session)], env)

        def cleanup():
            with contextlib.suppress(ProcessLookupError):
                os.kill(pid, signal.SIGKILL)
            os.close(fd)
            os.waitpid(pid, 0)

        self.addCleanup(cleanup)
        self.read_until(fd, b"Reader final marker")
        return fd

    @staticmethod
    def resize(fd, rows, cols):
        fcntl.ioctl(fd, termios.TIOCSWINSZ, struct.pack("HHHH", rows, cols, 0, 0))

    def read_until(self, fd, marker):
        out = bytearray()
        deadline = time.monotonic() + 6
        while time.monotonic() < deadline:
            if select.select([fd], [], [], 0.05)[0]:
                try:
                    out.extend(os.read(fd, 65536))
                except OSError as exc:
                    if exc.errno != errno.EIO:
                        raise
                    break
                if marker in ANSI.sub(b"", out):
                    return bytes(out)
        self.fail(f"Timed out waiting for {marker!r}; last output: {ANSI.sub(b'', out)[-1000:]!r}")

    def test_fullscreen_reading_measure_keys_resize_and_close(self):
        fd = self.open_pi("dark", "fullscreen")
        os.write(fd, b"/read\r")
        raw = self.read_until(fd, b"PgUp/PgDn Page")
        painted = re.findall(rb"\x1b\[48;2;36;36;36m(.*?)\x1b\[(?:0|49)m", raw, re.S)
        panel = [ANSI.sub(b"", row) for row in painted]
        self.assertTrue(any(b"Reading view" in row for row in panel))
        self.assertTrue(any(b"MEASURE_START" in row for row in panel))
        self.assertTrue(any(b"MEASURE_NEXT" in row for row in panel))
        self.assertFalse(any(b"MEASURE_START" in row and b"MEASURE_NEXT" in row for row in panel))
        self.assertNotIn(b"ABANDONED_BRANCH", b"\n".join(panel))
        self.assertNotIn(b"NOT_READER_TEXT", b"\n".join(panel))
        self.assertIn(b"inline code", b"\n".join(panel))
        self.assertIn(b"\x1b[38;2;210;210;210m", raw)

        def progress(frame):
            return int(re.search(rb"Esc Close\s+(\d+)%", ANSI.sub(b"", frame))[1])

        os.write(fd, b"\x1b[6~")
        forward = self.read_until(fd, b"PgUp/PgDn Page")
        self.assertGreater(progress(forward), progress(raw))
        os.write(fd, b"\x1b[<65;62;20M")  # Mouse wheel down inside the reader.
        wheel = self.read_until(fd, b"PgUp/PgDn Page")
        self.assertGreater(progress(wheel), progress(forward))
        os.write(fd, b"\x1b[F")
        self.read_until(fd, b"100%")
        self.resize(fd, 8, 38)
        self.read_until(fd, b"Esc Close")
        os.write(fd, b"\x1b[H")
        self.read_until(fd, b"Reader beginning")
        os.write(fd, b"q")
        os.write(fd, b"/read wide\r")
        self.read_until(fd, b"Esc Close")
        self.resize(fd, 34, 132)
        raw = self.read_until(fd, b"PgUp/PgDn Page")
        self.assertIn(b"MEASURE_START " + b"alpha " * 10 + b"MEASURE_NEXT", ANSI.sub(b"", raw))

    def test_light_palette_in_regular_mode(self):
        fd = self.open_pi("light", "regular")
        os.write(fd, b"/read\r")
        raw = self.read_until(fd, b"PgUp/PgDn Page")
        self.assertIn(b"\x1b[48;2;239;239;239m", raw)
        self.assertIn(b"\x1b[38;2;49;49;49m", raw)
        os.write(fd, b"\x1b")
        self.read_until(fd, b"Reader final marker")
