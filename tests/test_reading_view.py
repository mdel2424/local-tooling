import contextlib
import errno
import fcntl
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import pty
import re
import select
import signal
import struct
import subprocess
import tempfile
import termios
import threading
import time
import unittest

PI = Path.home() / ".pi/agent/bin/pi"
EXTENSION = Path(__file__).resolve().parents[1] / "pi/reading-view.ts"
ANSI = re.compile(rb"\x1b(?:\[[0-?]*[ -/]*[@-~]|\][^\x07\x1b]*(?:\x07|\x1b\\))")
PROGRESS = re.compile(rb"Esc Close\s+(\d+)%")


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

        def answer(entry_id, parent, blocks, *, stop="stop"):
            append(entry_id, parent, role="assistant",
                   provider="openai", api="openai-responses", model="fixture", stopReason=stop,
                   content=blocks, usage=dict(input=1, output=1, cacheRead=0, cacheWrite=0,
                                              totalTokens=2, cost=dict(total=0)))

        append("00000000", None, role="user", content="Previous test prompt")
        answer("00000001", "00000000", [dict(type="text", text="Earlier reply marker")])
        append("00000002", "00000001", role="user", content="Reader test prompt")
        answer("00000003", "00000002", [dict(type="text", text="ABANDONED_BRANCH")])
        answer("00000004", "00000002", [dict(type="text", text="TOOL_PREAMBLE")], stop="toolUse")
        paragraph = "MEASURE_START " + "alpha " * 10 + "MEASURE_NEXT " + "bravo " * 12
        reply = ["# Reader beginning", paragraph,
                 "Research with `inline code`, **bold text**, and [a source](https://example.com/source).",
                 "```text\nVERBATIM sample\n```", r"Inline math: \(a^2+b^2=c^2\).",
                 "\n".join(("$$", r"\frac{1+x}{x^2+1} = \sqrt{y}", "$$")),
                 r"\[A = \begin{bmatrix}1 & 2 \\ 3 & 4\end{bmatrix}\]",
                 "| Detail | Note | Number | Source |\n|---|---|---|---|\n| Wide table | Narrow pane | 42 | A citation |",
                 "```sh\n" + "echo " + "x" * 140 + "\n```",
                 *[f"## Section {i:02}\n\nA paragraph with Unicode: 東京, café, and 👋." for i in range(20)],
                 "Reader final marker"]
        answer("00000005", "00000004", [dict(type="text", text="\n\n".join(reply))])
        answer("00000006", "00000005", [dict(type="thinking", thinking="NOT_READER_TEXT")], stop="error")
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
                plain = ANSI.sub(b"", out)
                found = marker in plain if isinstance(marker, bytes) else marker.search(plain)
                if found:
                    return bytes(out)
        self.fail(f"Timed out waiting for {marker!r}; last output: {ANSI.sub(b'', out)[-1000:]!r}")

    def test_fullscreen_reading_measure_keys_resize_and_close(self):
        fd = self.open_pi("dark", "fullscreen")
        os.write(fd, b"/read\r")
        raw = self.read_until(fd, PROGRESS)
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
        plain = ANSI.sub(b"", raw)
        self.assertIn(b"Plain text", plain)
        self.assertIn("‹ 2/2 ›".encode(), plain)
        self.assertIn("┃".encode(), plain)
        code_rows = re.findall(rb"\x1b\[48;2;49;49;49m(.*?)\x1b\[(?:0|49)m", raw, re.S)
        self.assertTrue(any(b"VERBATIM sample" in ANSI.sub(b"", s) for s in code_rows))
        self.assertNotIn(b"```text", plain)
        for rendered in ("a²+b² = c²", "──── = √y", "x²+1", "⎡ 1 │ 2 ⎤"):
            self.assertIn(rendered.encode(), plain)
        self.assertNotIn(rb"\frac{1+x}", plain)

        os.write(fd, b"w")
        wide = ANSI.sub(b"", self.read_until(fd, PROGRESS))
        self.assertIn("Wide · 104 cols".encode(), wide)
        self.assertIn(b"MEASURE_START " + b"alpha " * 10 + b"MEASURE_NEXT", wide)
        os.write(fd, b"w")
        self.read_until(fd, PROGRESS)

        def progress(frame):
            return int(PROGRESS.search(ANSI.sub(b"", frame))[1])

        os.write(fd, b"\x1b[D")
        previous = ANSI.sub(b"", self.read_until(fd, PROGRESS))
        self.assertIn("‹ 1/2 ›".encode(), previous)
        self.assertIn(b"Earlier reply marker", previous)
        self.assertNotIn(b"TOOL_PREAMBLE", previous)
        self.assertNotIn("┃".encode(), previous)
        os.write(fd, b"\x1b[C")
        self.assertIn("‹ 2/2 ›".encode(), ANSI.sub(b"", self.read_until(fd, PROGRESS)))

        os.write(fd, b"\x1b[<0;92;3M\x1b[<0;92;3m")  # Click the previous-reply button.
        self.assertIn(b"Earlier reply marker", ANSI.sub(b"", self.read_until(fd, PROGRESS)))
        os.write(fd, b"\x1b[C")
        self.read_until(fd, PROGRESS)

        os.write(fd, b"\x1b[6~")  # Page Down moves inside the same reply.
        forward = self.read_until(fd, PROGRESS)
        self.assertGreater(progress(forward), progress(raw))
        os.write(fd, b"\x1b[<65;62;20M")  # Mouse wheel down inside the reader.
        wheel = self.read_until(fd, PROGRESS)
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
        raw = self.read_until(fd, PROGRESS)
        self.assertIn(b"MEASURE_START " + b"alpha " * 10 + b"MEASURE_NEXT", ANSI.sub(b"", raw))

    def test_light_palette_in_regular_mode(self):
        fd = self.open_pi("light", "regular")
        os.write(fd, b"/read\r")
        raw = self.read_until(fd, PROGRESS)
        self.assertIn(b"\x1b[48;2;239;239;239m", raw)
        self.assertIn(b"\x1b[38;2;49;49;49m", raw)
        self.assertIn(b"\x1b[48;2;212;212;212m", raw)
        os.write(fd, b"\x1b")
        self.read_until(fd, b"Reader final marker")

    def test_global_guideline_is_added_without_replacing_existing_prompt(self):
        requests = []

        class FakeProvider(BaseHTTPRequestHandler):
            def log_message(self, *_args):
                pass

            def do_POST(self):
                requests.append(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream")
                self.end_headers()
                for delta, finish in (({"role": "assistant", "content": "Fixture reply."}, None), ({}, "stop")):
                    chunk = dict(id="fixture", object="chat.completion.chunk", created=1, model="fake",
                                 choices=[dict(index=0, delta=delta, finish_reason=finish)])
                    self.wfile.write(f"data: {json.dumps(chunk)}\n\n".encode())
                self.wfile.write(b"data: [DONE]\n\n")

        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        agent = root / "agent"
        agent.mkdir()
        (agent / "APPEND_SYSTEM.md").write_text("EXISTING_SYSTEM_MARKER\n")
        with ThreadingHTTPServer(("127.0.0.1", 0), FakeProvider) as server:
            provider = dict(api="openai-completions", baseUrl=f"http://127.0.0.1:{server.server_address[1]}/v1",
                            apiKey="fixture", models=[dict(id="fake", contextWindow=8192, maxTokens=512)])
            (agent / "models.json").write_text(json.dumps({"providers": {"reader-test": provider}}))
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                env = dict(os.environ, PI_CODING_AGENT_DIR=str(agent), PSYNC_DISABLE="1", NO_PROXY="127.0.0.1")
                result = subprocess.run([str(PI), "--offline", "--no-session", "--no-approve", "-e", str(EXTENSION),
                                         "--model", "reader-test/fake", "-p", "Formatting test"], cwd=root, env=env,
                                        capture_output=True, text=True, timeout=12)
            finally:
                server.shutdown()
                thread.join()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Fixture reply.", result.stdout)
        self.assertEqual(len(requests), 1)
        prompt = "\n".join(m["content"] for m in requests[0]["messages"] if m["role"] in {"system", "developer"})
        self.assertIn("EXISTING_SYSTEM_MARKER", prompt)
        self.assertEqual(prompt.count("For longer explanatory replies"), 1)
        self.assertIn(r"\(...\)", prompt)
        self.assertIn("$$", prompt)
