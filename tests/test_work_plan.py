import contextlib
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
import tempfile
import termios
import threading
import time
import unittest

PI = Path.home() / ".pi/agent/bin/pi"
EXTENSION = Path(__file__).resolve().parents[1] / "pi/work-plan.ts"
ANSI = re.compile(rb"\x1b\[[0-?]*[ -/]*[@-~]")


@unittest.skipUnless(os.access(PI, os.X_OK), "needs a managed Pi installation")
class WorkPlanSteeringTests(unittest.TestCase):
    def test_delivered_steering_revisits_plan_without_rewriting_input_or_turns(self):
        initial = "Draft an implementation and test it."
        cancelled = "Ignore this cancelled instruction."
        major = "Change scope: document the behavior instead of implementing it."
        minor = "Keep the wording brief."
        requests = []
        gates = [threading.Event() for _ in range(3)]

        class Provider(BaseHTTPRequestHandler):
            def log_message(self, *_args):
                pass

            def do_POST(self):
                requests.append(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
                number = len(requests)
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream")
                self.end_headers()

                def chunk(delta, finish=None):
                    data = dict(id=f"fixture-{number}", object="chat.completion.chunk", created=1, model="plan-fixture",
                                choices=[dict(index=0, delta=delta, finish_reason=finish)])
                    self.wfile.write(f"data: {json.dumps(data)}\n\n".encode())

                if number in {2, 3, 4}:
                    marker = {2: "Working on original scope.", 3: "Checking the revised scope.", 4: "Drafting the note."}
                    chunk(dict(role="assistant", content=marker[number]))
                    gates[number - 2].wait(10)
                if number in {1, 3}:
                    step = "Implement original change" if number == 1 else "Write documentation instead"
                    plan = [dict(step="Verified existing behavior", status="completed"),
                            dict(step=step, status="in_progress")]
                    call = dict(index=0, id=f"plan-{number}", type="function",
                                function=dict(name="update_plan", arguments=json.dumps(dict(plan=plan))))
                    chunk(dict(role="assistant", tool_calls=[call]))
                    chunk({}, "tool_calls")
                else:
                    if number >= 5:
                        chunk(dict(role="assistant", content="Finished the brief note."))
                    chunk({}, "stop")
                self.wfile.write(b"data: [DONE]\n\n")

        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        agent = root / "agent"
        agent.mkdir()
        (agent / "keybindings.json").write_text('{"app.message.dequeue":["alt+up"]}')
        server = self.enterContext(ThreadingHTTPServer(("127.0.0.1", 0), Provider))
        provider = dict(api="openai-completions", baseUrl=f"http://127.0.0.1:{server.server_address[1]}/v1",
                        apiKey="fixture", models=[dict(id="plan-fixture", contextWindow=8192, maxTokens=512)])
        (agent / "models.json").write_text(json.dumps({"providers": {"plan-test": provider}}))
        env = {key: value for key, value in os.environ.items()
               if not key.startswith("PI_SESSION_") and key not in {"PI_CODING_AGENT_SESSION_DIR", "PI_TUI_WRITE_LOG"}}
        env.update(TERM="xterm-256color", PI_CODING_AGENT_DIR=str(agent), PSYNC_DISABLE="1", NO_PROXY="127.0.0.1")
        pid, fd = pty.fork()
        if not pid:
            fcntl.ioctl(0, termios.TIOCSWINSZ, struct.pack("HHHH", 34, 120, 0, 0))
            os.chdir(root)
            os.execve(PI, [str(PI), "--offline", "--no-session", "--no-approve", "--no-skills", "--no-context-files",
                           "--tui-mode", "fullscreen", "--use-theme", "dark", "--model", "plan-test/plan-fixture",
                           "-e", str(EXTENSION), initial], env)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()

        def cleanup():
            for gate in gates:
                gate.set()
            with contextlib.suppress(ProcessLookupError):
                os.kill(pid, signal.SIGKILL)
            os.close(fd)
            os.waitpid(pid, 0)
            server.shutdown()
            thread.join()

        self.addCleanup(cleanup)

        def wait(marker):
            data = bytearray()
            deadline = time.monotonic() + 6
            while time.monotonic() < deadline:
                if not select.select([fd], [], [], .05)[0]:
                    continue
                data.extend(os.read(fd, 65536))
                plain = ANSI.sub(b"", data)
                if marker.encode() in plain:
                    return plain
            self.fail(f"Did not see {marker!r}; tail: {ANSI.sub(b'', data)[-500:]!r}")

        def send(text):
            os.write(fd, text.encode() + b"\r")

        wait("Working on original scope.")
        send(cancelled)
        self.assertNotIn(b"Reviewing scope", wait(f"Steering: {cancelled}"))
        os.write(fd, b"\x1b[1;3A")  # Dequeue the pending steer and put it back in the editor.
        wait(cancelled)
        os.write(fd, b"\x15")  # Clear the editor, not the running turn.
        send(major)
        self.assertNotIn(b"Reviewing scope", wait(f"Steering: {major}"))
        gates[0].set()
        wait("Reviewing scope")
        gates[1].set()
        wait("Write documentation instead")
        send(minor)
        wait(f"Steering: {minor}")
        gates[2].set()
        final = wait("Finished the brief note.")
        if b"Paused" not in final:
            wait("Paused")

        self.assertEqual(len(requests), 5)
        for index, text in ((0, initial), (2, major), (4, minor)):
            messages = requests[index]["messages"]
            user_messages = [m for m in messages if m["role"] == "user"]
            last = user_messages[-1]["content"]
            self.assertEqual(last if isinstance(last, str) else last[0]["text"], text)
        running = "A new user instruction arrived during this run."
        for request, should_revisit in zip(requests, (False, False, True, False, True)):
            messages = request["messages"]
            self.assertNotIn(cancelled, json.dumps(messages))
            self.assertEqual(any(running in str(m["content"]) for m in messages if m["role"] == "system"), should_revisit)
