#!/usr/bin/env python3
"""Extract initial or incremental context from local Pi (and Codex) sessions for a CWD."""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import sys
from typing import Any


PI_SESSIONS_ROOT = Path.home() / ".pi" / "agent" / "sessions"
CODEX_SESSIONS_ROOT = Path.home() / ".codex" / "sessions"


def normalize_cwd(raw: str) -> str:
    try:
        return str(Path(raw).expanduser().resolve())
    except OSError:
        return os.path.abspath(os.path.expanduser(raw))


def encode_pi_dir(cwd: str) -> str:
    stripped = cwd.strip("/")
    return f"--{stripped.replace('/', '-')}--"


def parse_iso(ts: str | None) -> datetime | None:
    if not ts or not isinstance(ts, str):
        return None
    try:
        return datetime.fromisoformat(ts.replace("Z", "+00:00"))
    except ValueError:
        return None


def fmt_ts(ts: str | None) -> str:
    dt = parse_iso(ts)
    if not dt:
        return ts or "unknown"
    local_dt = dt.astimezone()
    return f"{local_dt.strftime('%Y-%m-%d %H:%M:%S %Z')} ({ts})"


def read_pi_header(path: Path) -> dict[str, Any]:
    info: dict[str, Any] = {
        "source": "pi",
        "path": str(path),
        "cwd": None,
        "session_id": None,
        "name": None,
        "timestamp": None,
        "mtime": path.stat().st_mtime,
    }
    try:
        with path.open("r", encoding="utf-8", errors="replace") as f:
            for idx in range(25):
                line = f.readline()
                if not line:
                    break
                try:
                    obj = json.loads(line)
                except json.JSONDecodeError:
                    continue
                t = obj.get("type")
                if t == "session" and info["cwd"] is None:
                    info["cwd"] = normalize_cwd(obj["cwd"]) if obj.get("cwd") else None
                    info["session_id"] = obj.get("id")
                    info["timestamp"] = obj.get("timestamp")
                elif t == "session_info" and obj.get("name"):
                    info["name"] = obj.get("name")
    except OSError:
        pass
    return info


def find_pi_sessions(target_cwd: str, include_parents: bool = False) -> list[dict[str, Any]]:
    if not PI_SESSIONS_ROOT.is_dir():
        return []

    candidates: list[Path] = []
    exact_dir = PI_SESSIONS_ROOT / encode_pi_dir(target_cwd)
    if exact_dir.is_dir():
        candidates.extend(exact_dir.glob("*.jsonl"))

    # Also scan other session folders in case cwd encoding differed (e.g. hyphens in path).
    seen = set(candidates)
    for sub in PI_SESSIONS_ROOT.iterdir():
        if not sub.is_dir() or sub.name.startswith(".") or sub == exact_dir:
            continue
        for p in sub.glob("*.jsonl"):
            if p not in seen:
                candidates.append(p)
                seen.add(p)

    exact_matches: list[dict[str, Any]] = []
    parent_matches: list[dict[str, Any]] = []
    target_path = Path(target_cwd)

    for path in candidates:
        meta = read_pi_header(path)
        sess_cwd = meta.get("cwd")
        if sess_cwd == target_cwd:
            exact_matches.append(meta)
        elif include_parents and sess_cwd:
            try:
                target_path.relative_to(Path(sess_cwd))
                parent_matches.append(meta)
            except ValueError:
                pass

    exact_matches.sort(key=lambda m: m["mtime"], reverse=True)
    if exact_matches:
        return exact_matches
    parent_matches.sort(key=lambda m: m["mtime"], reverse=True)
    return parent_matches


def read_codex_header(path: Path) -> dict[str, Any]:
    info: dict[str, Any] = {
        "source": "codex",
        "path": str(path),
        "cwd": None,
        "session_id": None,
        "name": None,
        "timestamp": None,
        "mtime": path.stat().st_mtime,
    }
    try:
        with path.open("r", encoding="utf-8", errors="replace") as f:
            for _ in range(25):
                line = f.readline()
                if not line:
                    break
                try:
                    obj = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if obj.get("type") == "session_meta":
                    payload = obj.get("payload") or {}
                    if payload.get("cwd"):
                        info["cwd"] = normalize_cwd(payload["cwd"])
                    info["session_id"] = payload.get("id")
                    info["timestamp"] = payload.get("timestamp") or obj.get("timestamp")
                    break
    except OSError:
        pass
    return info


def find_codex_sessions(target_cwd: str, max_scan: int = 120) -> list[dict[str, Any]]:
    if not CODEX_SESSIONS_ROOT.is_dir():
        return []
    files = sorted(
        (p for p in CODEX_SESSIONS_ROOT.rglob("*.jsonl") if ".git" not in p.parts),
        key=lambda p: p.stat().st_mtime,
        reverse=True,
    )[:max_scan]
    matches = []
    for p in files:
        meta = read_codex_header(p)
        if meta.get("cwd") == target_cwd:
            matches.append(meta)
    return matches


def extract_text_content(content: Any) -> str:
    if isinstance(content, str):
        return content.strip()
    if isinstance(content, list):
        parts = []
        for item in content:
            if isinstance(item, dict) and item.get("type") in ("text", "input_text", "output_text"):
                txt = item.get("text", "")
                if txt:
                    parts.append(txt)
        return "\n".join(parts).strip()
    return ""


def summarize_tool_call(name: str, args: Any) -> str:
    if not isinstance(args, dict):
        return name
    if name in ("edit", "read", "write"):
        return f"{name}({args.get('path', '')})"
    if name == "bash":
        cmd = str(args.get("command", "")).replace("\n", " ").strip()
        if len(cmd) > 120:
            cmd = cmd[:117] + "..."
        return f"bash({cmd})"
    if name.startswith("mcp__"):
        short = str(args)
        if len(short) > 120:
            short = short[:117] + "..."
        return f"{name}({short})"
    return name


def parse_pi_session(
    path: Path,
    turns: int,
    after_line: int | None,
    after_ts: datetime | None,
    max_chars: int,
    include_tool_errors: bool = True,
) -> dict[str, Any]:
    with path.open("r", encoding="utf-8", errors="replace") as f:
        raw_lines = f.readlines()

    total_lines = len(raw_lines)
    entries: list[tuple[int, dict[str, Any]]] = []
    session_name = None
    session_id = None
    session_cwd = None
    last_model = None
    last_ts = None
    latest_compaction = None

    for idx, line in enumerate(raw_lines, start=1):
        try:
            obj = json.loads(line)
        except json.JSONDecodeError:
            continue
        ts = obj.get("timestamp")
        if ts:
            last_ts = ts
        t = obj.get("type")
        if t == "session":
            session_id = obj.get("id")
            session_cwd = obj.get("cwd")
        elif t == "session_info" and obj.get("name"):
            session_name = obj.get("name")
        elif t == "model_change":
            prov = obj.get("provider", "")
            mid = obj.get("modelId", "")
            if mid:
                last_model = f"{prov}/{mid}" if prov else mid
        elif t == "compaction":
            summary = obj.get("summary") or obj.get("content") or ""
            if isinstance(summary, str) and summary.strip():
                latest_compaction = (idx, ts, summary.strip())
        elif t == "message":
            msg = obj.get("message") or {}
            prov = msg.get("provider", "")
            mid = msg.get("model", "")
            if mid:
                last_model = f"{prov}/{mid}" if prov else mid
        entries.append((idx, obj))

    incremental = after_line is not None or after_ts is not None
    filtered: list[tuple[int, dict[str, Any]]] = []
    if incremental:
        for idx, obj in entries:
            if after_line is not None and idx <= after_line:
                continue
            if after_ts is not None:
                dt = parse_iso(obj.get("timestamp"))
                if dt is not None and dt <= after_ts:
                    continue
            filtered.append((idx, obj))
    else:
        user_positions = [
            pos
            for pos, (_, obj) in enumerate(entries)
            if obj.get("type") == "message" and (obj.get("message") or {}).get("role") == "user"
        ]
        if len(user_positions) > turns:
            start_pos = user_positions[-turns]
            filtered = entries[start_pos:]
        else:
            filtered = entries

    events: list[dict[str, Any]] = []
    edited_files: list[str] = []
    seen_files: set[str] = set()
    last_stop_reason = None

    for idx, obj in filtered:
        if obj.get("type") != "message":
            continue
        msg = obj.get("message") or {}
        role = msg.get("role")
        ts = obj.get("timestamp")
        content = msg.get("content")

        if role == "user":
            text = extract_text_content(content)
            if text:
                events.append({"line": idx, "ts": ts, "role": "user", "text": text[:max_chars]})
        elif role == "assistant":
            text = extract_text_content(content)
            tool_calls = []
            if isinstance(content, list):
                for item in content:
                    if isinstance(item, dict) and item.get("type") == "toolCall":
                        name = item.get("name", "unknown")
                        args = item.get("arguments") or {}
                        tool_calls.append(summarize_tool_call(name, args))
                        if name in ("edit", "write") and isinstance(args, dict):
                            p = args.get("path")
                            if p and p not in seen_files:
                                seen_files.add(p)
                                edited_files.append(p)
            sr = msg.get("stopReason")
            if sr:
                last_stop_reason = sr
            if text or tool_calls or sr in ("aborted", "error"):
                events.append(
                    {
                        "line": idx,
                        "ts": ts,
                        "role": "assistant",
                        "text": text[:max_chars],
                        "tool_calls": tool_calls,
                        "stop_reason": sr,
                    }
                )
        elif role == "toolResult" and include_tool_errors and msg.get("isError"):
            text = extract_text_content(content)
            events.append(
                {
                    "line": idx,
                    "ts": ts,
                    "role": "tool_error",
                    "tool": msg.get("toolName", "unknown"),
                    "text": text[:500],
                }
            )

    return {
        "source": "pi",
        "path": str(path),
        "session_id": session_id,
        "name": session_name,
        "cwd": session_cwd,
        "model": last_model,
        "total_lines": total_lines,
        "last_timestamp": last_ts,
        "incremental": incremental,
        "after_line": after_line,
        "edited_files": edited_files,
        "last_stop_reason": last_stop_reason,
        "latest_compaction": latest_compaction if not incremental else None,
        "events": events,
    }


def parse_codex_session(
    path: Path,
    turns: int,
    after_line: int | None,
    after_ts: datetime | None,
    max_chars: int,
) -> dict[str, Any]:
    with path.open("r", encoding="utf-8", errors="replace") as f:
        raw_lines = f.readlines()

    total_lines = len(raw_lines)
    session_id = None
    session_cwd = None
    last_model = None
    last_ts = None
    parsed: list[tuple[int, dict[str, Any]]] = []

    for idx, line in enumerate(raw_lines, start=1):
        try:
            obj = json.loads(line)
        except json.JSONDecodeError:
            continue
        ts = obj.get("timestamp")
        if ts:
            last_ts = ts
        t = obj.get("type")
        payload = obj.get("payload") or {}
        if t == "session_meta":
            session_id = payload.get("id")
            session_cwd = payload.get("cwd")
        elif t == "turn_context" and payload.get("model"):
            last_model = payload.get("model")
        parsed.append((idx, obj))

    incremental = after_line is not None or after_ts is not None
    events: list[dict[str, Any]] = []
    for idx, obj in parsed:
        if incremental:
            if after_line is not None and idx <= after_line:
                continue
            if after_ts is not None:
                dt = parse_iso(obj.get("timestamp"))
                if dt is not None and dt <= after_ts:
                    continue
        if obj.get("type") != "response_item":
            continue
        payload = obj.get("payload") or {}
        ptype = payload.get("type")
        if ptype == "message" and payload.get("role") in ("user", "assistant"):
            text = extract_text_content(payload.get("content"))
            if not text:
                continue
            if text.startswith("<environment_context>") or text.startswith("# AGENTS.md"):
                continue
            events.append(
                {
                    "line": idx,
                    "ts": obj.get("timestamp"),
                    "role": payload["role"],
                    "text": text[:max_chars],
                }
            )

    if not incremental:
        user_positions = [i for i, e in enumerate(events) if e["role"] == "user"]
        if len(user_positions) > turns:
            events = events[user_positions[-turns] :]

    return {
        "source": "codex",
        "path": str(path),
        "session_id": session_id,
        "name": None,
        "cwd": session_cwd,
        "model": last_model,
        "total_lines": total_lines,
        "last_timestamp": last_ts,
        "incremental": incremental,
        "after_line": after_line,
        "edited_files": [],
        "last_stop_reason": None,
        "latest_compaction": None,
        "events": events,
    }


def print_summary(result: dict[str, Any]) -> None:
    mode_label = "INCREMENTAL DELTA" if result["incremental"] else "RECENT CONTEXT"
    print(f"=== {result['source'].upper()} SESSION ({mode_label}) ===")
    print(f"Session file:   {result['path']}")
    print(f"CWD:            {result['cwd']}")
    if result.get("name"):
        print(f"Session name:   {result['name']}")
    if result.get("session_id"):
        print(f"Session ID:     {result['session_id']}")
    if result.get("model"):
        print(f"Model:          {result['model']}")
    print(f"Last activity:  {fmt_ts(result.get('last_timestamp'))}")
    print(f"Watermark:      --session {result['path']} --after-line {result['total_lines']}")
    if result.get("last_stop_reason") in ("aborted", "error"):
        print(f"Status note:    Latest assistant turn ended with stopReason={result['last_stop_reason']}")
    if result.get("edited_files"):
        print("Files edited/written in window:")
        for p in result["edited_files"]:
            print(f"  - {p}")
    comp = result.get("latest_compaction")
    if comp:
        print(f"\n--- Latest Compaction (L{comp[0]}, {fmt_ts(comp[1])}) ---")
        print(comp[2][:1500])

    events = result.get("events") or []
    if not events:
        print("\n(No new user/assistant events in this window.)")
        return

    print("")
    for ev in events:
        role = ev["role"]
        line = ev["line"]
        ts = fmt_ts(ev.get("ts"))
        if role == "user":
            print(f"[L{line} | {ts}] USER:")
            print(ev["text"])
            print("")
        elif role == "assistant":
            sr = ev.get("stop_reason")
            suffix = f" [stopReason={sr}]" if sr in ("aborted", "error") else ""
            print(f"[L{line} | {ts}] ASSISTANT{suffix}:")
            if ev.get("tool_calls"):
                print("  Tools: " + ", ".join(ev["tool_calls"]))
            if ev.get("text"):
                print(ev["text"])
            print("")
        elif role == "tool_error":
            print(f"[L{line} | {ts}] TOOL ERROR ({ev.get('tool')}):")
            print(ev["text"])
            print("")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cwd", default=os.getcwd(), help="Target working directory (defaults to current CWD)")
    parser.add_argument("--source", choices=("auto", "pi", "codex"), default="auto", help="Which harness logs to inspect")
    parser.add_argument("--session", type=Path, help="Explicit session JSONL path to inspect")
    parser.add_argument("--turns", type=int, default=6, help="Number of recent user turns for initial load (default: 6)")
    parser.add_argument("--after-line", type=int, help="Only include entries strictly after this 1-based line number")
    parser.add_argument("--after-ts", help="Only include entries strictly after this ISO-8601 timestamp")
    parser.add_argument("--max-chars", type=int, default=1200, help="Max characters per message excerpt")
    parser.add_argument("--include-parents", action="store_true", help="Fallback to ancestor-directory Pi sessions if no exact CWD match exists")
    parser.add_argument("--list", action="store_true", help="List matching sessions instead of extracting one")
    parser.add_argument("--json", action="store_true", help="Emit JSON instead of human-readable text")
    args = parser.parse_args()

    target_cwd = normalize_cwd(args.cwd)
    after_ts = parse_iso(args.after_ts) if args.after_ts else None

    if args.session:
        sess_path = args.session.expanduser().resolve()
        if not sess_path.is_file():
            print(f"Session file not found: {sess_path}", file=sys.stderr)
            return 1
        src = args.source
        if src == "auto":
            src = "codex" if ".codex" in sess_path.parts else "pi"
        result = (
            parse_codex_session(sess_path, args.turns, args.after_line, after_ts, args.max_chars)
            if src == "codex"
            else parse_pi_session(sess_path, args.turns, args.after_line, after_ts, args.max_chars)
        )
        if args.json:
            print(json.dumps(result, indent=2))
        else:
            print_summary(result)
        return 0

    sessions: list[dict[str, Any]] = []
    if args.source in ("auto", "pi"):
        sessions.extend(find_pi_sessions(target_cwd, include_parents=args.include_parents))
    if args.source == "codex" or (args.source == "auto" and not sessions):
        sessions.extend(find_codex_sessions(target_cwd))
    sessions.sort(key=lambda s: s["mtime"], reverse=True)

    if args.list:
        if args.json:
            print(json.dumps(sessions, indent=2))
        elif not sessions:
            print(f"No matching sessions found for {target_cwd}")
        else:
            for s in sessions[:15]:
                mtime = datetime.fromtimestamp(s["mtime"]).astimezone().strftime("%Y-%m-%d %H:%M:%S %Z")
                label = f" ({s['name']})" if s.get("name") else ""
                print(f"[{s['source']}] {mtime}{label} | cwd={s['cwd']} | {s['path']}")
        return 0

    if not sessions:
        print(f"No Pi/Codex sessions found for {target_cwd}. Try --include-parents or --list.", file=sys.stderr)
        return 1

    chosen = sessions[0]
    sess_path = Path(chosen["path"])
    result = (
        parse_codex_session(sess_path, args.turns, args.after_line, after_ts, args.max_chars)
        if chosen["source"] == "codex"
        else parse_pi_session(sess_path, args.turns, args.after_line, after_ts, args.max_chars)
    )
    if args.json:
        print(json.dumps(result, indent=2))
    else:
        print_summary(result)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
