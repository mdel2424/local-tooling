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
EXTENSION = Path(__file__).resolve().parents[1] / "pi/transcript-view.ts"
READER = EXTENSION.with_name("reading-view.ts")
PINNED = re.compile("│ You: Test prompt (\\d+)\\b".encode())
PROMPT = re.compile(rb"Test prompt (\d+)\b")
SGR = re.compile(rb"\x1b\[[0-9;:]*m")


@unittest.skipUnless(os.access(PI, os.X_OK), "needs a managed Pi installation")
class TranscriptNavigationTests(unittest.TestCase):
    def test_each_page_key_steps_from_the_pinned_prompt(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        agent = root / "agent"
        agent.mkdir()
        (agent / "keybindings.json").write_text(json.dumps({
            "tui.altScreen.pageUp": ["alt+pageUp"], "tui.altScreen.pageDown": ["alt+pageDown"],
            "tui.altScreen.previousPrompt": ["pageUp"], "tui.altScreen.nextPrompt": ["pageDown"],
        }))
        stamp = "2026-03-01T00:00:00.000Z"
        entries = [dict(type="session", version=3, id="fixture", timestamp=stamp, cwd=str(root))]

        def append(**message):
            entries.append(dict(type="message", id=f"{len(entries):08x}", timestamp=stamp,
                                parentId=entries[-1]["id"] if len(entries) > 1 else None,
                                message=dict(timestamp=1772323200000, **message)))

        # Several prompts share the end of the viewport; the early ones have tall responses.
        for number, size in enumerate((32, 35, 32, 35, 32), start=1):
            append(role="user", content=f"Test prompt {number}\n\n" + "A prompt that reflows when the terminal narrows. " * 3)
            append(role="assistant", provider="openai", api="openai-responses", model="fixture", stopReason="stop",
                   content=[dict(type="text", text="\n".join(f"Paragraph {number}.{i}" for i in range(size)))],
                   usage=dict(input=1, output=1, cacheRead=0, cacheWrite=0, totalTokens=2, cost=dict(total=0)))
        session = root / "fixture.jsonl"
        session.write_text("".join(json.dumps(entry) + "\n" for entry in entries))
        env = {key: value for key, value in os.environ.items() if not key.startswith("PI_SESSION_")
               and key not in {"PI_CODING_AGENT_SESSION_DIR", "PI_TUI_WRITE_LOG"}}
        env.update(TERM="xterm-256color", PI_CODING_AGENT_DIR=str(agent), PI_NO_SESSION_SUMMARY="1", PSYNC_DISABLE="1")
        pid, fd = pty.fork()
        if not pid:
            os.chdir(root)
            os.execve(PI, [str(PI), "--offline", "--no-approve", "--tui-mode", "fullscreen", "--use-theme", "dark",
                           "-e", str(EXTENSION), "-e", str(READER), "--session", str(session)], env)

        def wait_for(pattern, expected, *, no_pin=False):
            output = bytearray()
            deadline = time.monotonic() + 5
            while time.monotonic() < deadline:
                if select.select([fd], [], [], 0.05)[0]:
                    try:
                        output.extend(os.read(fd, 16384))
                    except OSError as exc:
                        if exc.errno != errno.EIO:
                            raise
                        break
                    plain = SGR.sub(b"", output)
                    if expected in pattern.findall(plain):
                        if no_pin:
                            self.assertNotIn(expected, PINNED.findall(plain))
                        return
            self.fail(f"Expected {expected!r}; saw {pattern.findall(SGR.sub(b'', output))}")

        def press(key, expected):
            os.write(fd, key)
            wait_for(PROMPT, str(expected).encode(), no_pin=True)

        try:
            fcntl.ioctl(fd, termios.TIOCSWINSZ, struct.pack("HHHH", 25, 75, 0, 0))
            wait_for(PINNED, b"5")
            os.write(fd, b"/read\r")
            wait_for(re.compile(rb"(Reading view)"), b"Reading view")
            os.write(fd, b"q")
            wait_for(PINNED, b"5")
            fcntl.ioctl(fd, termios.TIOCSWINSZ, struct.pack("HHHH", 25, 52, 0, 0))
            wait_for(PINNED, b"5")
            for key, order in ((b"\x1b[5~", (4, 3, 2, 1)), (b"\x1b[6~", (2, 3, 4, 5))):
                for expected in order:
                    press(key, expected)
            os.write(fd, b"\x1b[6~")  # Page Down again jumps to the live end.
            wait_for(re.compile(rb"(Paragraph 5\.31)"), b"Paragraph 5.31")
            press(b"\x1b[5~", 4)
            os.write(fd, b"\x1b[6;3~")  # Scroll into prompt 4's reply, where the header is useful.
            wait_for(PINNED, b"4")
            press(b"\x1b[6~", 5)
        finally:
            with contextlib.suppress(ProcessLookupError):
                os.kill(pid, signal.SIGKILL)
            os.close(fd)
            os.waitpid(pid, 0)

    def test_ctrl_t_toggles_edit_panels_only_and_keeps_bash_collapsed(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        agent = root / "agent"
        agent.mkdir()
        (agent / "keybindings.json").write_text(json.dumps({
            "app.thinking.toggle": [],
            "app.tools.expand": ["ctrl+o"],
        }))
        stamp = "2026-03-01T00:00:00.000Z"
        entries = [dict(type="session", version=3, id="fixture-tools", timestamp=stamp, cwd=str(root))]

        def append(**message):
            entries.append(dict(type="message", id=f"{len(entries):08x}", timestamp=stamp,
                                parentId=entries[-1]["id"] if len(entries) > 1 else None,
                                message=dict(timestamp=1772323200000, **message)))

        append(role="user", content="Apply one edit and run one bash check")
        append(
            role="assistant", provider="openai", api="openai-responses", model="fixture", stopReason="toolUse",
            content=[
                dict(type="toolCall", id="call_edit_1", name="edit",
                     arguments=dict(path="demo.txt", edits=[dict(oldText="before_sentinel", newText="after_sentinel")])),
                dict(type="toolCall", id="call_bash_1", name="bash",
                     arguments=dict(command="echo bash_verbose_marker")),
            ],
            usage=dict(input=1, output=1, cacheRead=0, cacheWrite=0, totalTokens=2, cost=dict(total=0)),
        )
        append(
            role="toolResult", toolCallId="call_edit_1", toolName="edit", isError=False,
            content=[dict(type="text", text="Successfully replaced 1 block(s) in demo.txt.")],
            details=dict(diff="-1 before_sentinel\n+1 after_sentinel", firstChangedLine=1),
        )
        append(
            role="toolResult", toolCallId="call_bash_1", toolName="bash", isError=False,
            content=[dict(type="text", text="BASH_OUTPUT_ONLY_WHEN_EXPANDED")],
        )
        append(
            role="assistant", provider="openai", api="openai-responses", model="fixture", stopReason="stop",
            content=[dict(type="text", text="All finished.")],
            usage=dict(input=1, output=1, cacheRead=0, cacheWrite=0, totalTokens=2, cost=dict(total=0)),
        )
        session = root / "fixture-tools.jsonl"
        session.write_text("".join(json.dumps(entry) + "\n" for entry in entries))
        env = {key: value for key, value in os.environ.items() if not key.startswith("PI_SESSION_")
               and key not in {"PI_CODING_AGENT_SESSION_DIR", "PI_TUI_WRITE_LOG"}}
        env.update(TERM="xterm-256color", PI_CODING_AGENT_DIR=str(agent), PI_NO_SESSION_SUMMARY="1", PSYNC_DISABLE="1")
        pid, fd = pty.fork()
        if not pid:
            os.chdir(root)
            os.execve(PI, [str(PI), "--offline", "--no-approve", "--tui-mode", "fullscreen", "--use-theme", "dark",
                           "-e", str(EXTENSION), "--session", str(session)], env)

        def read_until(marker, timeout=5.0):
            output = bytearray()
            deadline = time.monotonic() + timeout
            while time.monotonic() < deadline:
                if select.select([fd], [], [], 0.05)[0]:
                    try:
                        output.extend(os.read(fd, 16384))
                    except OSError as exc:
                        if exc.errno != errno.EIO:
                            raise
                        break
                    plain = SGR.sub(b"", output)
                    if marker in plain:
                        return plain
            self.fail(f"Timed out waiting for {marker!r}; saw tail: {SGR.sub(b'', output)[-600:]!r}")

        try:
            fcntl.ioctl(fd, termios.TIOCSWINSZ, struct.pack("HHHH", 30, 90, 0, 0))
            initial = read_until(b"All finished.")
            self.assertIn(b"demo.txt", initial)
            self.assertNotIn(b"after_sentinel", initial)
            self.assertNotIn(b"BASH_OUTPUT_ONLY_WHEN_EXPANDED", initial)

            os.write(fd, b"\x14")  # Ctrl+T expands edit panels only.
            expanded = read_until(b"after_sentinel")
            self.assertIn(b"before_sentinel", expanded)
            self.assertNotIn(b"BASH_OUTPUT_ONLY_WHEN_EXPANDED", expanded)

            os.write(fd, b"\x14")  # Ctrl+T collapses edit panels again.
            collapsed = read_until(b"demo.txt")
            self.assertNotIn(b"after_sentinel", collapsed)
            self.assertNotIn(b"BASH_OUTPUT_ONLY_WHEN_EXPANDED", collapsed)
        finally:
            with contextlib.suppress(ProcessLookupError):
                os.kill(pid, signal.SIGKILL)
            os.close(fd)
            os.waitpid(pid, 0)
