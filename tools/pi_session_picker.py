"""Local Pi session picker with a reversible archive."""

import argparse
from dataclasses import dataclass
from datetime import datetime, timezone
import os
from pathlib import Path
import re
import sqlite3
import subprocess
import sys
import time
import unicodedata

import pi_session_archive as archive
import pi_codex_archive as codex_archive
from pi_codex_archive import ANSI, MAX_LINE, plain, read_object, records, short_title, summary_preview, timestamp

CANCELLED = 1
UNAVAILABLE = 2
CODEX_HANDOFF = b"codex-handoff\0"
COLUMN_GAP = "  "
SUMMARY_TYPE = "workspace-summary"
PI_RECORD_LIMIT = 8 * MAX_LINE
WORK_ROLES = ("user", "assistant", "toolResult", "bashExecution")
PICKER_LABELS = ("SESSION", "SUMMARY", "LAST MESSAGE", "WORKED ON")


@dataclass(frozen=True)
class Session:
    path: Path
    cwd: str
    name: str
    summary: str
    last_message: str
    worked_at: float
    codex: bool = False
    session_id: str = ""
    source_id: str = ""
    source_label: str = ""
    cached: bool = False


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


def inspect_session(stream, path):
    """Return the picker row and a content-derived sync rank (no filesystem timestamps)."""
    lines = records(stream, max_line=PI_RECORD_LIMIT)
    header = read_object(next(lines, b""))
    cwd = header.get("cwd")
    if header.get("type") != "session" or not isinstance(cwd, str) or not cwd.startswith("/") or "\0" in cwd:
        return None
    name = summary = topic = last_message = ""
    worked_at = timestamp(header.get("timestamp"))
    work_entries = 0
    last_by_id = {}
    for raw in lines:
        entry = read_object(raw)
        kind = entry.get("type")
        entry_id, parent = entry.get("id"), entry.get("parentId")
        if isinstance(entry_id, str) and "parentId" in entry:
            if parent is None:
                last_message = ""
            elif isinstance(parent, str):
                last_message = last_by_id.get(parent, last_message)
        if kind == "session_info":
            name = short_title(entry.get("name"))
        elif kind == "custom" and entry.get("customType") == SUMMARY_TYPE:
            if isinstance(data := entry.get("data"), dict):
                summary = summary_preview(data.get("text")) or summary
        elif kind == "message" and isinstance(message := entry.get("message"), dict):
            role = message.get("role")
            if role in WORK_ROLES:
                worked_at = max(worked_at, timestamp(entry.get("timestamp")), timestamp(message.get("timestamp")))
                work_entries += 1
            if role == "user" and (preview := message_preview(message.get("content"))):
                last_message = preview
                if preview != "[Image]" and len(preview) > len(topic) and len(topic) < 16:
                    topic = summary_preview(preview)
        if isinstance(entry_id, str):
            last_by_id[entry_id] = last_message
    return Session(path, cwd, name or short_title(Path(cwd).name) or "/", summary or topic,
                   last_message, worked_at), (worked_at, work_entries)


def session_info(path):
    try:
        with path.open("rb") as stream:
            result = inspect_session(stream, path)
            return result[0] if result else None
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


def codex_sessions(current=None):
    sessions = []
    for rollout in codex_archive.discover_rollouts(current):
        cached = codex_archive.read_handoff(rollout)
        if cached is not None:
            summary = summary_preview(cached["summary"]) or f"{rollout.source_label} · {rollout.session_id[:8]}"
            last_message = short_title(cached["last_message"])
            worked_at = max(rollout.worked_at, cached["worked_at"])
        else:
            summary = f"{rollout.source_label} · {rollout.session_id[:8]}"
            last_message = short_title(rollout.cwd)
            worked_at = rollout.worked_at
        sessions.append(Session(
            rollout.path, rollout.cwd, rollout.name, summary, last_message, worked_at,
            codex=True, session_id=rollout.session_id, source_id=rollout.source_id,
            source_label=rollout.source_label, cached=cached is not None,
        ))
    return sorted(sessions, key=lambda session: (-session.worked_at, session.name.casefold(), str(session.path)))


def codex_handoff(session, *, pi_root=None):
    return codex_archive.codex_handoff(
        session.path,
        name=session.name,
        cwd=session.cwd,
        session_id=session.session_id,
        source_id=session.source_id,
        source_label=session.source_label,
        worked_at=session.worked_at,
        pi_root=pi_root,
    )


def archive_state(root, *, change=None):
    return {key for key, (_, hidden) in archive.state(root, change=change).items() if hidden}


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
    return datetime.fromtimestamp(activity, timezone.utc).strftime("%Y-%m-%d")


def table_row(values, widths, *, style=False):
    cells = [fit_cell(text, width) for text, width in zip(values, widths)]
    if style:
        cells[0] = f"\x1b[1m{cells[0]}\x1b[0m"
        cells[-1] = f"\x1b[2m{cells[-1]}\x1b[0m"
    return COLUMN_GAP.join(cells)


def picker_rows(sessions, now, widths, *, mixed=False):
    for index, session in enumerate(sessions):
        ago = relative_age(session.worked_at, now) if session.worked_at else "—"
        summary = session.summary or "—"
        kind = "Codex" if session.codex else "Pi"
        name = f"[{kind}] {session.name}" if mixed else session.name
        row = table_row((name, summary, session.last_message or "—", ago), widths, style=True)
        if session.codex:
            details = [part for part in (session.source_label, short_title(session.cwd)) if part]
            meta = f" ({' · '.join(details)})" if details else ""
            preview = f"Enter: send Pi handoff{meta} · {summary}"
        else:
            preview = summary
        yield f"{index}\t{row}\t{preview}\0".encode("utf-8")


def choose(sessions, *, archived, query, notice, codex=False):
    try:
        columns = os.get_terminal_size(sys.stderr.fileno()).columns or 80
    except OSError:
        columns = 80
    widths = table_widths(columns)
    labels = table_row(("CODEX SESSION", "SUMMARY", "LAST MESSAGE", "WORKED ON") if codex else (
        ("ARCHIVE", "SUMMARY", "LAST MESSAGE", "WORKED ON") if archived else PICKER_LABELS), widths)
    kind = "Codex" if codex else "archived" if archived else "active"
    prompt = "Find session" if kind == "active" else f"Find {kind} session"
    empty = f"No {kind} sessions.\n" if not sessions else ""
    if codex:
        keys = "Enter send handoff  ·  Alt+C back  ·  Alt+A archive  ·  Esc cancel"
    elif archived:
        keys = "Enter resume Pi / send Codex handoff  ·  Ctrl+X restore Pi  ·  Alt+A active  ·  Alt+C Codex"
    else:
        keys = "Enter open  ·  Ctrl+X archive  ·  Alt+A archive view  ·  Alt+C Codex  ·  Esc cancel"
    # Use a predictable picker: personal fzf options may include custom output or shell bindings.
    env = {k: v for k, v in os.environ.items() if k not in {"FZF_DEFAULT_OPTS", "FZF_DEFAULT_OPTS_FILE"}}
    return subprocess.run(
        ["fzf", "--read0", "--print0", "--ansi", "--delimiter=\t", "--with-nth=2", "--no-sort",
         "--layout=reverse", "--no-hscroll", "--margin=0,1", "--info=inline", "--ellipsis=…", "--pointer=▸",
         # fzf single-quotes placeholders; printf uses a fixed format string.
         "--preview=printf '%s\\n' {3}", "--preview-window=down:3:wrap", "--preview-label= Summary ",
         "--expect=alt-a,alt-c" if codex else "--expect=ctrl-x,alt-a,alt-c",
         "--print-query", f"--query={query}", f"--prompt={prompt} › ", f"--header={notice}{empty}{keys}\n{labels}"],
        input=b"".join(picker_rows(sessions, time.time(), widths, mixed=archived and not codex)), stdout=subprocess.PIPE, env=env,
    )


def select_session(root, all_sessions, *, archived=False, codex=False, current=None):
    hidden = archive_state(root)
    query = notice = ""
    cancel = CANCELLED
    keys = {item.path: archive.session_key(item.path.name) for item in all_sessions}
    catalog = None
    while True:
        if (archived or codex) and catalog is None:
            catalog = codex_sessions(current)
        pi_rows = [item for item in all_sessions if (keys[item.path] in hidden) == archived]
        if codex:
            sessions = catalog or []
        elif archived:
            sessions = sorted([*pi_rows, *(catalog or [])], key=lambda item: (-item.worked_at, item.name.casefold()))
        else:
            sessions = pi_rows
        try:
            result = choose(sessions, archived=archived, query=query, notice=notice, codex=codex)
        except (OSError, subprocess.SubprocessError):
            return cancel if cancel == archive.ARCHIVED_CANCEL else UNAVAILABLE
        fields = result.stdout.split(b"\0", 3)
        # fzf exits 1 for a view shortcut with no selected row, but still prints the key.
        if result.returncode in (0, 1) and len(fields) >= 3:
            if fields[1] == b"alt-c":
                codex = not codex
                query = notice = ""
                continue
            if fields[1] == b"alt-a":
                archived = True if codex else not archived
                codex = False
                query = os.fsdecode(fields[0])
                notice = ""
                continue
        if result.returncode in (1, 130, -2):
            return cancel
        if result.returncode != 0 or len(fields) < 3 or fields[1] not in (b"", b"ctrl-x"):
            return cancel if cancel == archive.ARCHIVED_CANCEL else UNAVAILABLE
        search, key, row = fields[:3]
        match = re.match(rb"(0|[1-9][0-9]{0,9})\t", row)
        if not match or (index := int(match[1])) >= len(sessions):
            return cancel
        selected = sessions[index]
        if not key:
            payload = CODEX_HANDOFF + codex_handoff(selected, pi_root=root) if selected.codex else os.fsencode(selected.path)
            sys.stdout.buffer.write(payload)
            return archive.ARCHIVED_OPEN if cancel == archive.ARCHIVED_CANCEL else 0
        if selected.codex:
            notice = "Codex rows are read-only.\n"
            query = os.fsdecode(search)
            continue
        hidden = archive_state(root, change=(selected.path.name, not archived))
        cancel = archive.ARCHIVED_CANCEL
        notice = "Restored. " if archived else "Archived. "
        query = os.fsdecode(search)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("--cwd-only", action="store_true")
    views = parser.add_mutually_exclusive_group()
    views.add_argument("--archived", action="store_true")
    views.add_argument("--codex", action="store_true")
    args = parser.parse_args()
    current = os.path.realpath(os.getcwd()) if args.cwd_only else None
    try:
        return select_session(args.root, list_sessions(args.root, current), archived=args.archived,
                              codex=args.codex, current=current)
    except (OSError, ValueError, sqlite3.Error) as exc:
        print(f"psync: cannot read or update the local archive: {exc}", file=sys.stderr)
        return CANCELLED


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        sys.exit(CANCELLED)
