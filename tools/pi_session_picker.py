"""Local Pi session picker with a reversible archive."""

import argparse
from contextlib import closing
from dataclasses import dataclass
from datetime import datetime, timezone
import json
import math
import os
from pathlib import Path
import re
import sqlite3
import subprocess
import sys
import time
import unicodedata

MAX_LINE = 1024 * 1024
CANCELLED = 1
UNAVAILABLE = 2
COLUMN_GAP = "  "
SUMMARY_TYPE = "workspace-summary"
PICKER_LABELS = ("SESSION", "SUMMARY", "LAST MESSAGE", "WORKED ON")
ANSI = re.compile(r"\x1b(?:\[[0-?]*[ -/]*[@-~]|\][^\x07\x1b]*(?:\x07|\x1b\\))")


@dataclass(frozen=True)
class Session:
    path: Path
    cwd: str
    name: str
    summary: str
    last_message: str
    worked_at: float


def plain(text):
    # Do not let saved prompt text, names or paths inject terminal escapes,
    # control the bidi display, or add another fzf row/field.
    return "".join(" " if ch.isspace() else ch for ch in text
                   if ch.isspace() or unicodedata.category(ch) not in {"Cc", "Cf", "Cs"}).strip()


def display_width(ch):
    if unicodedata.category(ch) in {"Mn", "Me"}:
        return 0
    return 2 if unicodedata.east_asian_width(ch) in {"W", "F"} else 1


def fit_cell(text, width):
    size = sum(map(display_width, text))
    if size <= width:
        return text + " " * (width - size)
    end, size = 0, 0
    for ch in text:
        step = display_width(ch)
        if size + step > width - 1:
            break
        size += step
        end += 1
    return text[:end] + "…" + " " * (width - size - 1)


def table_widths(columns):
    # Reserve the two margins, selection gutter, and scrollbar.
    usable = max(4, columns - 5 - 3 * len(COLUMN_GAP))
    clock = min(10, max(1, usable // 4))
    name = min(24, max(1, (usable - clock) // 4))
    remaining = usable - clock - name
    summary = (remaining + 1) // 2
    return name, summary, remaining - summary, clock


def short_title(text):
    title = plain(ANSI.sub("", text[:512])) if isinstance(text, str) else ""
    return title[:159].rstrip() + "…" if len(title) > 160 else title


def summary_preview(text):
    if not isinstance(text, str):
        return ""
    text = plain(ANSI.sub("", text[:768]))
    sentence = re.split(r"(?<=[.!?])\s+", text, maxsplit=1)[0]
    return sentence[:179].rstrip() + "…" if len(sentence) > 180 else sentence


def message_preview(content):
    if isinstance(content, str):
        content = [{"type": "text", "text": content}]
    if not isinstance(content, list):
        return ""
    image = False
    for block in content:
        if not isinstance(block, dict):
            continue
        if block.get("type") == "image":
            image = True
        if block.get("type") == "text" and isinstance(block.get("text"), str):
            for line in block["text"][:4096].splitlines():
                if preview := short_title(line):
                    return preview
    return "[Image]" if image else ""


def timestamp(value):
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        try:
            seconds = value / 1000
            return seconds if math.isfinite(seconds) and seconds > 0 else 0
        except OverflowError:
            return 0
    if isinstance(value, str):
        try:
            parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
            return (parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)).timestamp()
        except (ValueError, OverflowError, OSError):
            pass
    return 0


def records(stream):
    while raw := stream.readline(MAX_LINE + 1):
        if len(raw) <= MAX_LINE:
            yield raw
        else:
            while raw and not raw.endswith(b"\n"):
                raw = stream.readline(MAX_LINE + 1)
            yield b""  # An oversized first line is not a valid header.


def read_object(raw):
    try:
        value = json.loads(raw)
        return value if isinstance(value, dict) else {}
    except (ValueError, RecursionError):
        return {}


def session_info(path):
    try:
        with path.open("rb") as stream:
            lines = records(stream)
            header = read_object(next(lines, b""))
            cwd = header.get("cwd")
            if header.get("type") != "session" or not isinstance(cwd, str) or not cwd.startswith("/") or "\0" in cwd:
                return None
            name = summary = topic = last_message = ""
            worked_at = timestamp(header.get("timestamp"))
            for raw in lines:
                # The picker only shows the saved summary and user text, never raw assistant or tool output.
                if not any(key in raw for key in (b'"session_info"', b'"message"', b'"workspace-summary"', b'"compaction"')):
                    continue
                entry = read_object(raw)
                kind = entry.get("type")
                if kind == "session_info":
                    name = short_title(entry.get("name"))
                elif kind == "custom" and entry.get("customType") == SUMMARY_TYPE:
                    if isinstance(data := entry.get("data"), dict):
                        summary = summary_preview(data.get("text")) or summary
                elif kind == "message" and isinstance(message := entry.get("message"), dict):
                    role = message.get("role")
                    if role in ("user", "assistant", "toolResult", "bashExecution"):
                        worked_at = max(worked_at, timestamp(entry.get("timestamp")), timestamp(message.get("timestamp")))
                    if role == "user":
                        last_message = message_preview(message.get("content"))
                        if last_message != "[Image]" and len(last_message) > len(topic) and len(topic) < 16:
                            topic = summary_preview(last_message)
                elif kind == "compaction":
                    worked_at = max(worked_at, timestamp(entry.get("timestamp")))
            return Session(path, cwd, name or short_title(Path(cwd).name) or "/", summary or topic,
                           last_message, worked_at)
    except OSError:
        return None


def list_sessions(root, current=None):
    sessions = []
    for path in root.glob("--*--/*.jsonl"):
        if path.parent.is_symlink() or path.is_symlink() or not path.is_file():
            continue
        if (session := session_info(path)) and (current is None or os.path.realpath(session.cwd) == current):
            sessions.append(session)
    return sorted(sessions, key=lambda session: (-session.worked_at, session.name.casefold(), str(session.path)))


def archive_state(root, *, change=None):
    # The filename includes the session's creation time and ID; moving a workspace
    # does not usually change it. Keep the index outside the synced transcripts.
    path = root.parent / "presume-archive.sqlite3"
    if not path.exists():
        if change is None:
            return set()
        path.touch(mode=0o600, exist_ok=True)
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("CREATE TABLE IF NOT EXISTS archive (session TEXT PRIMARY KEY NOT NULL)")
        if change is not None:
            name, archived = change
            if archived:
                db.execute("INSERT OR IGNORE INTO archive VALUES (?)", (name,))
            else:
                db.execute("DELETE FROM archive WHERE session = ?", (name,))
        return {name for (name,) in db.execute("SELECT session FROM archive")}


def relative_age(activity, now):
    minutes = int(max(0, now - activity) // 60)
    if not minutes:
        return "just now"
    if minutes < 60:
        return f"{minutes}m ago"
    if minutes < 24 * 60:
        return f"{minutes // 60}h ago"
    if minutes < 30 * 24 * 60:
        return f"{minutes // (24 * 60)}d ago"
    return datetime.fromtimestamp(activity).strftime("%Y-%m-%d")


def table_row(values, widths, *, style=False):
    cells = [fit_cell(text, width) for text, width in zip(values, widths)]
    if style:
        cells[0] = f"\x1b[1m{cells[0]}\x1b[0m"
        cells[-1] = f"\x1b[2m{cells[-1]}\x1b[0m"
    return COLUMN_GAP.join(cells)


def picker_rows(sessions, now, widths):
    for index, session in enumerate(sessions):
        ago = relative_age(session.worked_at, now) if session.worked_at else "—"
        summary = session.summary or "—"
        row = table_row((session.name, summary, session.last_message or "—", ago), widths, style=True)
        yield f"{index}\t{row}\t{summary}\0".encode("utf-8")


def choose(sessions, *, archived, query, notice):
    try:
        columns = os.get_terminal_size(sys.stderr.fileno()).columns or 80
    except OSError:
        columns = 80
    widths = table_widths(columns)
    labels = table_row(PICKER_LABELS, widths)
    action = "restore" if archived else "archive"
    prompt = "Find archived session" if archived else "Find session"
    # Use a predictable picker: personal fzf options may include custom output or shell bindings.
    env = {k: v for k, v in os.environ.items() if k not in {"FZF_DEFAULT_OPTS", "FZF_DEFAULT_OPTS_FILE"}}
    return subprocess.run(
        ["fzf", "--read0", "--print0", "--ansi", "--delimiter=\t", "--with-nth=2", "--no-sort",
         "--layout=reverse", "--no-hscroll", "--margin=0,1", "--info=inline", "--ellipsis=…", "--pointer=▸",
         # fzf single-quotes placeholders; printf uses a fixed format string.
         "--preview=printf '%s\\n' {3}", "--preview-window=down:3:wrap", "--preview-label= Summary ",
         "--expect=ctrl-x,alt-a", "--print-query", f"--query={query}", f"--prompt={prompt} › ",
         f"--header={notice}Enter open  ·  Ctrl+X {action}  ·  Esc cancel\n{labels}"],
        input=b"".join(picker_rows(sessions, time.time(), widths)), stdout=subprocess.PIPE, env=env,
    )


def select_session(root, all_sessions, *, archived=False):
    hidden = archive_state(root)
    query = notice = ""
    while sessions := [item for item in all_sessions if (item.path.name in hidden) == archived]:
        try:
            result = choose(sessions, archived=archived, query=query, notice=notice)
        except (OSError, subprocess.SubprocessError):
            return UNAVAILABLE
        if result.returncode in (1, 130, -2):
            return CANCELLED
        if result.returncode != 0:
            return UNAVAILABLE
        fields = result.stdout.split(b"\0", 3)
        if len(fields) < 3:
            return UNAVAILABLE
        search, key, row = fields[:3]
        if key not in (b"", b"ctrl-x", b"alt-a"):
            return UNAVAILABLE
        match = re.match(rb"(0|[1-9][0-9]{0,9})\t", row)
        if not match or (index := int(match[1])) >= len(sessions):
            return CANCELLED
        selected = sessions[index]
        if not key:
            sys.stdout.buffer.write(os.fsencode(selected.path))
            return 0
        hidden = archive_state(root, change=(selected.path.name, not archived))
        notice = "Restored. " if archived else "Archived. "
        query = os.fsdecode(search)
    kind = "archived" if archived else "visible"
    hint = " Use `presume --archived` to restore hidden sessions." if not archived and hidden else ""
    print(f"psync: {notice}No {kind} Pi sessions found.{hint}", file=sys.stderr)
    return CANCELLED


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("--cwd-only", action="store_true")
    parser.add_argument("--archived", action="store_true")
    args = parser.parse_args()
    current = os.path.realpath(os.getcwd()) if args.cwd_only else None
    try:
        return select_session(args.root, list_sessions(args.root, current), archived=args.archived)
    except (OSError, sqlite3.Error) as exc:
        print(f"psync: cannot read or update the local archive: {exc}", file=sys.stderr)
        return CANCELLED


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        sys.exit(CANCELLED)
