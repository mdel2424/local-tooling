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
PINNED = re.compile("│ You: Test prompt (\\d+)\\b".encode())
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
        for number, size in enumerate((32, 35, 1, 1, 1), start=1):
            append(role="user", content=f"Test prompt {number}")
            append(role="assistant", provider="openai", api="openai-responses", model="fixture", stopReason="stop",
                   content=[dict(type="text", text="\n".join(f"Paragraph {i}" for i in range(size)))],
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
                           "-e", str(EXTENSION), "--session", str(session)], env)

        def wait_for_prompt(expected):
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
                    if str(expected).encode() in PINNED.findall(SGR.sub(b"", output)):
                        return
            self.fail(f"Expected pinned prompt {expected}; received {PINNED.findall(SGR.sub(b'', output))}")

        def press(key, expected):
            os.write(fd, key)
            wait_for_prompt(expected)

        try:
            fcntl.ioctl(fd, termios.TIOCSWINSZ, struct.pack("HHHH", 25, 75, 0, 0))
            wait_for_prompt(5)
            for key, order in ((b"\x1b[5~", (4, 3, 2, 1)), (b"\x1b[6~", (2, 3, 4, 5))):
                for expected in order:
                    press(key, expected)
            press(b"\x1b[5~", 4)
            press(b"\x1b[5;3~", 2)  # Alt+Page Up moves the viewport normally.
            press(b"\x1b[6~", 3)    # The jump now starts from the new viewport position.
        finally:
            with contextlib.suppress(ProcessLookupError):
                os.kill(pid, signal.SIGKILL)
            os.close(fd)
            os.waitpid(pid, 0)
