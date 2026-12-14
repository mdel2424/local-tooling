#!/usr/bin/env python3
"""Antigravity CLI statusline script that keeps usage metrics always visible.

Usage in Antigravity CLI:
  Standalone (replaces built-in statusline):
    /statusline ~/.local/bin/agy-statusline.py

  Stacked below built-in statusline (in ~/.gemini/antigravity-cli/settings.json):
    "statusLine": {
      "type": "command",
      "command": "~/.local/bin/agy-statusline.py --metrics-only",
      "enabled": true,
      "stack_with_default": true
    }
"""

from __future__ import annotations

import json
import os
from pathlib import Path
import re
import sys
from typing import Any

ANSI_RE = re.compile(r"\x1b\[[0-9;]*m")

RESET = "\033[0m"
BOLD = "\033[1m"
DIM = "\033[2m"
RED = "\033[31m"
GREEN = "\033[32m"
YELLOW = "\033[33m"
BLUE = "\033[34m"
MAGENTA = "\033[35m"
CYAN = "\033[36m"


def visible_len(text: str) -> int:
    return len(ANSI_RE.sub("", text))


def fmt_compact_tokens(value: Any) -> str:
    try:
        n = float(value)
    except (TypeError, ValueError):
        return "0"
    if n < 0:
        n = 0
    if n >= 1_000_000:
        s = f"{n / 1_000_000:.1f}"
        return f"{s[:-2] if s.endswith('.0') else s}M"
    if n >= 1_000:
        s = f"{n / 1_000:.1f}"
        return f"{s[:-2] if s.endswith('.0') else s}k"
    return str(int(n))


def fmt_duration(seconds: Any) -> str:
    try:
        sec = int(float(seconds))
    except (TypeError, ValueError):
        return ""
    if sec <= 0:
        return "now"
    days, rem = divmod(sec, 86400)
    hours, rem = divmod(rem, 3600)
    mins, secs = divmod(rem, 60)
    if days > 0:
        return f"{days}d{hours}h" if hours else f"{days}d"
    if hours > 0:
        return f"{hours}h{mins}m" if mins else f"{hours}h"
    if mins > 0:
        return f"{mins}m"
    return f"{secs}s"


def fmt_cost(cost: dict[str, Any]) -> str:
    total = cost.get("total_usd")
    if not isinstance(total, (int, float)):
        return ""
    prefix = "~" if cost.get("estimated") else ""
    if 0 < total < 0.01:
        amount = f"{prefix}${total:.4f}"
    else:
        amount = f"{prefix}${total:.2f}"
    return f"{DIM}cost{RESET} {CYAN}{amount}{RESET}"


def make_bar(pct: float, width: int = 10) -> str:
    pct = max(0.0, min(100.0, pct))
    filled_exact = (pct / 100.0) * width
    filled = int(filled_exact)
    frac = filled_exact - filled

    if pct >= 85:
        color = RED
    elif pct >= 60:
        color = YELLOW
    else:
        color = GREEN

    chars = []
    for i in range(width):
        if i < filled:
            chars.append("█")
        elif i == filled and frac >= 0.5:
            chars.append("▓")
        elif i == filled and frac >= 0.25:
            chars.append("▒")
        else:
            chars.append("░")
    return f"{color}{''.join(chars)}{RESET}"


SAFE_ID_RE = re.compile(r"^[A-Za-z0-9._-]+$")
TRANSCRIPT_TAIL_BYTES = 262_144


def resolve_transcript_path(data: dict[str, Any]) -> Path | None:
    raw_path = data.get("transcript_path")
    if isinstance(raw_path, str) and raw_path.strip():
        candidate = Path(raw_path.strip()).expanduser()
        if candidate.is_file():
            return candidate

    candidates: list[str] = []
    for key in ("session_id", "conversation_id", "cascade_id"):
        val = data.get(key)
        if isinstance(val, str) and val.strip():
            candidates.append(val.strip())
    for nested_key in ("session", "conversation"):
        nested = data.get(nested_key)
        if isinstance(nested, dict):
            for key in ("id", "session_id", "conversation_id"):
                val = nested.get(key)
                if isinstance(val, str) and val.strip():
                    candidates.append(val.strip())

    base_dir = Path(os.environ.get("ANTIGRAVITY_CLI_DIR") or Path.home() / ".gemini/antigravity-cli").expanduser()
    for cid in candidates:
        if not SAFE_ID_RE.fullmatch(cid) or cid in (".", ".."):
            continue
        candidate = base_dir / "brain" / cid / ".system_generated" / "logs" / "transcript.jsonl"
        if candidate.is_file():
            return candidate
    return None


def latest_checkpoint_if_unfollowed(transcript_path: Path) -> dict[str, Any] | None:
    try:
        size = transcript_path.stat().st_size
        start = max(0, size - TRANSCRIPT_TAIL_BYTES)
        with transcript_path.open("rb") as f:
            if start:
                f.seek(start)
            raw = f.read()
    except OSError:
        return None

    lines = raw.splitlines()
    if start > 0 and lines:
        lines = lines[1:]

    for line in reversed(lines):
        if not line.strip():
            continue
        try:
            obj = json.loads(line)
        except ValueError:
            continue
        if not isinstance(obj, dict):
            continue
        step_type = obj.get("type")
        if step_type == "PLANNER_RESPONSE":
            return None
        if step_type == "CHECKPOINT":
            return obj
    return None


def effective_context_pct(data: dict[str, Any], ctx: dict[str, Any]) -> tuple[float, bool]:
    raw_pct = ctx.get("used_percentage")
    used_pct = float(raw_pct) if isinstance(raw_pct, (int, float)) else 0.0
    used_pct = max(0.0, min(100.0, used_pct))

    transcript_path = resolve_transcript_path(data)
    if transcript_path is None:
        return used_pct, False

    checkpoint = latest_checkpoint_if_unfollowed(transcript_path)
    if checkpoint is None:
        return used_pct, False

    out_tok = checkpoint.get("output_tokens")
    in_tok = checkpoint.get("input_tokens")
    cache_tok = checkpoint.get("cache_read_tokens")
    out_val = float(out_tok) if isinstance(out_tok, (int, float)) and out_tok > 0 else 0.0
    pre_val = (
        (float(in_tok) if isinstance(in_tok, (int, float)) and in_tok > 0 else 0.0)
        + (float(cache_tok) if isinstance(cache_tok, (int, float)) and cache_tok > 0 else 0.0)
    )
    win_size = ctx.get("context_window_size")
    win_val = float(win_size) if isinstance(win_size, (int, float)) and win_size > 0 else 0.0

    # Derive the same ceiling scale agy used for used_percentage when available
    # (e.g. auto-compaction ceiling ~500k on a 1M model), falling back to window size.
    if pre_val > 0 and used_pct > 0:
        ceiling = pre_val / (used_pct / 100.0)
    else:
        ceiling = win_val

    est_pct = max(0.0, min(100.0, (out_val / ceiling) * 100.0)) if (ceiling > 0 and out_val > 0) else 0.0

    # Only override if agy's reported used_percentage still looks stale (pre-compaction).
    if used_pct > max(est_pct * 2.0, 10.0):
        return est_pct, True
    return used_pct, False


def build_context_segment(ctx: dict[str, Any], compact: bool, *, data: dict[str, Any] | None = None) -> str:
    used_pct, estimated = effective_context_pct(data or {}, ctx)

    if used_pct >= 85:
        pct_color = RED
    elif used_pct >= 60:
        pct_color = YELLOW
    else:
        pct_color = GREEN

    win_size = ctx.get("context_window_size")
    size_suffix = ""
    if not compact and isinstance(win_size, (int, float)) and win_size > 0:
        size_suffix = f"{DIM}/{fmt_compact_tokens(win_size)}{RESET}"

    bar_width = 6 if compact else 10
    bar = make_bar(used_pct, width=bar_width)
    tilde = "~" if estimated else ""
    return f"{DIM}ctx{RESET} {bar} {pct_color}{BOLD}{tilde}{used_pct:.1f}%{RESET}{size_suffix}"


def build_tokens_segment(ctx: dict[str, Any]) -> str:
    in_tok = ctx.get("total_input_tokens")
    out_tok = ctx.get("total_output_tokens")
    if not isinstance(in_tok, (int, float)) and not isinstance(out_tok, (int, float)):
        return ""
    in_s = fmt_compact_tokens(in_tok or 0)
    out_s = fmt_compact_tokens(out_tok or 0)
    return f"{DIM}tok{RESET} ↑{in_s} ↓{out_s}"


def format_quota_bucket(bucket_id: str, info: dict[str, Any], compact: bool) -> str:
    label = bucket_id
    if compact:
        label = label.replace("-weekly", "-wk").replace("_weekly", "-wk")

    if isinstance(info.get("remaining_fraction"), (int, float)):
        frac = max(0.0, min(1.0, float(info["remaining_fraction"])))
        pct = frac * 100.0
        if pct <= 15:
            color = RED
        elif pct <= 40:
            color = YELLOW
        else:
            color = GREEN
        val_str = f"{color}{BOLD}{pct:.0f}%{RESET}"
    elif isinstance(info.get("remaining_amount"), (int, float)):
        amt = info["remaining_amount"]
        val_str = f"{CYAN}{amt:g}{RESET}"
    else:
        return ""

    reset_s = ""
    if not compact and info.get("reset_in_seconds") is not None:
        dur = fmt_duration(info.get("reset_in_seconds"))
        if dur:
            reset_s = f" {DIM}↻{dur}{RESET}"

    return f"{DIM}{label}{RESET} {val_str}{reset_s}"


def build_quota_segments(
    quota: Any, model_name: str, compact: bool
) -> list[str]:
    if not isinstance(quota, dict) or not quota:
        return []

    active: list[tuple[str, dict[str, Any]]] = [
        (k, v)
        for k, v in quota.items()
        if isinstance(v, dict) and not v.get("disabled")
    ]
    if not active:
        return []

    model_tokens = {
        tok
        for tok in re.split(r"[^a-z0-9]+", model_name.lower())
        if len(tok) >= 3
    }

    def sort_key(item: tuple[str, dict[str, Any]]) -> tuple[int, float, str]:
        bid, info = item
        bid_tokens = set(re.split(r"[^a-z0-9]+", bid.lower()))
        matches_model = 0 if (model_tokens & bid_tokens) else 1
        rem = info.get("remaining_fraction")
        rem_val = float(rem) if isinstance(rem, (int, float)) else 2.0
        return (matches_model, rem_val, bid)

    active.sort(key=sort_key)

    segments = []
    for bid, info in active:
        seg = format_quota_bucket(bid, info, compact=compact)
        if seg:
            segments.append(seg)
    return segments


def join_within_width(parts: list[str], sep: str, width: int) -> str:
    chosen: list[str] = []
    current_len = 0
    sep_len = visible_len(sep)

    for idx, part in enumerate(parts):
        part_len = visible_len(part)
        added = part_len if idx == 0 else sep_len + part_len
        if idx == 0 or current_len + added <= width:
            chosen.append(part)
            current_len += added
        else:
            break
    return sep.join(chosen)


def build_metrics_line(data: dict[str, Any], width: int) -> str:
    compact = width < 85
    sep = f" {DIM}│{RESET} "

    ctx = data.get("context_window")
    ctx_dict = ctx if isinstance(ctx, dict) else {}

    model_obj = data.get("model")
    model_name = ""
    if isinstance(model_obj, dict):
        model_name = str(model_obj.get("display_name") or model_obj.get("id") or "")

    def collect(is_compact: bool) -> list[str]:
        items: list[str] = [build_context_segment(ctx_dict, compact=is_compact, data=data)]
        items.extend(build_quota_segments(data.get("quota"), model_name, compact=is_compact))
        tok_seg = build_tokens_segment(ctx_dict)
        if tok_seg:
            items.append(tok_seg)
        cost = data.get("cost")
        if isinstance(cost, dict):
            cost_seg = fmt_cost(cost)
            if cost_seg:
                items.append(cost_seg)
        return items

    parts = collect(compact)
    full = sep.join(parts)
    if visible_len(full) <= width:
        return full

    if not compact:
        compact_parts = collect(True)
        compact_full = sep.join(compact_parts)
        if visible_len(compact_full) <= width:
            return compact_full
        return join_within_width(compact_parts, sep, width)

    return join_within_width(parts, sep, width)


def format_working_dir(data: dict[str, Any], compact: bool) -> str:
    path = ""
    workspace = data.get("workspace")
    if isinstance(workspace, dict):
        for key in ("current_dir", "project_dir"):
            val = workspace.get(key)
            if isinstance(val, str) and val.strip():
                path = val.strip()
                break
    if not path:
        cwd = data.get("cwd")
        if isinstance(cwd, str) and cwd.strip():
            path = cwd.strip()
    if not path:
        try:
            path = os.getcwd()
        except OSError:
            return ""

    norm = os.path.normpath(path)
    home = os.path.expanduser("~")
    if norm == home:
        display = "~"
    elif norm.startswith(home + os.sep):
        display = "~" + norm[len(home) :]
    else:
        display = norm

    max_len = 18 if compact else 32
    if len(display) > max_len:
        parts = [p for p in display.split(os.sep) if p]
        if len(parts) >= 2:
            short = f"…/{parts[-2]}/{parts[-1]}"
            display = short if len(short) <= max_len else parts[-1]
        elif parts:
            display = parts[-1]

    if compact:
        return f"{YELLOW}{display}{RESET}"
    return f"{DIM}dir{RESET} {YELLOW}{display}{RESET}"


def build_header_line(data: dict[str, Any], width: int) -> str:
    compact = width < 85
    state = str(data.get("agent_state") or "idle").lower()
    state_map = {
        "idle": f"{GREEN}●{RESET}",
        "thinking": f"{YELLOW}◆{RESET}",
        "working": f"{CYAN}⚙{RESET}",
        "tool_use": f"{MAGENTA}⚙{RESET}",
        "reviewing": f"{YELLOW}◉{RESET}",
        "error": f"{RED}✖{RESET}",
    }
    icon = state_map.get(state, f"{DIM}◌{RESET}")

    parts: list[str] = []

    model_obj = data.get("model")
    model_name = ""
    if isinstance(model_obj, dict):
        model_name = str(model_obj.get("display_name") or model_obj.get("id") or "")
    if model_name:
        parts.append(f"{icon} {BOLD}{model_name}{RESET}")
    else:
        parts.append(f"{icon} {DIM}antigravity{RESET}")

    cycle_mode = data.get("cycle_mode")
    if isinstance(cycle_mode, str) and cycle_mode:
        parts.append(f"{CYAN}{cycle_mode}{RESET}")

    sandbox = data.get("sandbox")
    if isinstance(sandbox, dict) and sandbox.get("enabled"):
        parts.append(f"{GREEN}sandbox{RESET}")

    dir_seg = format_working_dir(data, compact=compact)
    if dir_seg:
        parts.append(dir_seg)

    vcs = data.get("vcs")
    if isinstance(vcs, dict):
        branch = vcs.get("branch")
        vcs_type = vcs.get("type")
        if isinstance(branch, str) and branch:
            dirty = f"{YELLOW}*{RESET}" if vcs.get("dirty") else ""
            parts.append(f"{BLUE}{branch}{RESET}{dirty}")
        elif isinstance(vcs_type, str) and vcs_type:
            parts.append(f"{DIM}{vcs_type}{RESET}")

    subagents = data.get("subagents")
    if isinstance(subagents, list):
        running = sum(1 for s in subagents if isinstance(s, dict) and s.get("status") == "running")
        if running > 0:
            parts.append(f"{DIM}subagents{RESET} {CYAN}{running}{RESET}")

    task_count = data.get("task_count")
    if isinstance(task_count, int) and task_count > 0:
        parts.append(f"{DIM}tasks{RESET} {CYAN}{task_count}{RESET}")

    sep = f" {DIM}·{RESET} "
    return join_within_width(parts, sep, width)


def render(data: dict[str, Any], metrics_only: bool) -> str:
    width = data.get("terminal_width")
    if not isinstance(width, int) or width <= 0:
        width = 100

    metrics = build_metrics_line(data, width)
    if metrics_only:
        return metrics

    header = build_header_line(data, width)
    divider = f"  {DIM}│{RESET}  "
    if visible_len(header) + visible_len(divider) + visible_len(metrics) <= width:
        return f"{header}{divider}{metrics}"
    return f"{header}\n{metrics}"


def main() -> int:
    metrics_only = "--metrics-only" in sys.argv[1:]
    raw = sys.stdin.read().strip()
    if not raw:
        data: dict[str, Any] = {}
    else:
        try:
            parsed = json.loads(raw)
            data = parsed if isinstance(parsed, dict) else {}
        except json.JSONDecodeError:
            data = {}

    print(render(data, metrics_only=metrics_only))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
