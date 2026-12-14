#!/usr/bin/env python3
"""Antigravity CLI terminal title script matching Pi's idle/working tab style.

Outputs plain text (no ANSI):
  - Working (`working`, `tool_use`, `thinking`, `reviewing`): AGY(<session or folder>)
  - Idle / other:                                             agy(<session or folder>)
"""

from __future__ import annotations

import json
import os
from pathlib import Path
import sys
from typing import Any

WORKING_STATES = {"working", "tool_use", "thinking", "reviewing"}
MAX_LABEL_LEN = 28


def clean_label(text: str, limit: int = MAX_LABEL_LEN) -> str:
    compact = "".join(ch if (ord(ch) >= 32 and ord(ch) != 127) else " " for ch in text)
    compact = " ".join(compact.split())
    if len(compact) > limit:
        return compact[: limit - 1].rstrip() + "…"
    return compact


def workspace_folder(data: dict[str, Any]) -> str:
    raw = ""
    workspace = data.get("workspace")
    if isinstance(workspace, dict):
        for key in ("current_dir", "project_dir"):
            val = workspace.get(key)
            if isinstance(val, str) and val.strip():
                raw = val.strip()
                break
    if not raw:
        cwd = data.get("cwd")
        if isinstance(cwd, str) and cwd.strip():
            raw = cwd.strip()
    if not raw:
        try:
            raw = os.getcwd()
        except OSError:
            return "antigravity"

    norm = os.path.normpath(raw)
    home = os.path.normpath(os.path.expanduser("~"))
    if norm == home:
        return Path(home).name or "~"
    return Path(norm).name or "/"


def format_title(data: dict[str, Any]) -> str:
    state = str(data.get("agent_state") or "idle").strip().lower()
    prefix = "AGY" if state in WORKING_STATES else "agy"

    title = data.get("conversation_title")
    if isinstance(title, str) and title.strip():
        label = clean_label(title.strip())
    else:
        label = clean_label(workspace_folder(data))
    return f"{prefix}({label})"


def main() -> int:
    raw = sys.stdin.read().strip()
    data: dict[str, Any] = {}
    if raw:
        try:
            parsed = json.loads(raw)
            if isinstance(parsed, dict):
                data = parsed
        except ValueError:
            data = {}
    print(format_title(data))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
