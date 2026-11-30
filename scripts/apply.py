#!/usr/bin/env python3
"""Check or apply portable local-tooling scripts, skills, and config snippets.

Safe and idempotent:
  - Never touches secrets, auth files, or ~/.codex/sessions.
  - Preserves unrelated keys in existing JSON/TOML configs and writes a .bak
    backup before modifying an existing config file.
  - Supports --check (audit only), --dry-run (preview), and --apply.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
from pathlib import Path
from typing import Any

try:
    import tomllib  # Python 3.11+
except ModuleNotFoundError:  # pragma: no cover
    tomllib = None  # type: ignore[assignment]


REPO_ROOT = Path(__file__).resolve().parent.parent

DESIRED_CODEX_TOP_LEVEL: dict[str, Any] = {
    "model_reasoning_effort": "high",
    "approvals_reviewer": "auto_review",
    "service_tier": "default",
}

DESIRED_CODEX_SECTIONS: dict[str, dict[str, Any]] = {
    "tui": {
        "terminal_title": ["project-name"],
        "status_line": [
            "model-with-reasoning",
            "current-dir",
            "five-hour-limit",
            "weekly-limit",
            "run-state",
        ],
        "status_line_use_colors": True,
        "resume_cwd": "session",
    },
    "notice": {
        "hide_rate_limit_model_nudge": True,
    },
    "features": {
        "prevent_idle_sleep": True,
    },
    "desktop": {
        "followUpQueueMode": "steer",
        "conversationDetailMode": "STEPS_PROSE",
    },
}


def format_toml_value(val: Any) -> str:
    if isinstance(val, bool):
        return "true" if val else "false"
    if isinstance(val, int):
        return str(val)
    if isinstance(val, str):
        return json.dumps(val)
    if isinstance(val, list):
        return "[" + ", ".join(format_toml_value(v) for v in val) + "]"
    raise TypeError(f"Unsupported TOML value type: {type(val).__name__}")


def backup_file(path: Path) -> Path:
    bak = path.with_name(path.name + ".bak")
    shutil.copy2(path, bak)
    return bak


def ensure_symlink(src: Path, dst: Path, *, mode: str, label: str) -> str:
    if dst.is_symlink() and dst.resolve() == src.resolve():
        return f"[ok]      {label}: {dst} -> {src}"
    if mode == "check":
        state = f"points to {os.readlink(dst)}" if dst.is_symlink() else ("exists (not symlink)" if dst.exists() else "missing")
        return f"[missing] {label}: {dst} ({state})"
    if mode == "dry-run":
        return f"[plan]    {label}: symlink {dst} -> {src}"

    dst.parent.mkdir(parents=True, exist_ok=True)
    if dst.is_symlink() or dst.is_file():
        dst.unlink()
    elif dst.is_dir():
        bak = dst.with_name(dst.name + ".bak")
        if bak.exists():
            shutil.rmtree(bak)
        dst.rename(bak)
    dst.symlink_to(src)
    return f"[applied] {label}: {dst} -> {src}"


def merge_inputrc(src: Path, dst: Path, *, mode: str) -> str:
    wanted_lines = [l.strip() for l in src.read_text(encoding="utf-8").splitlines() if l.strip()]
    existing_text = dst.read_text(encoding="utf-8") if dst.exists() else ""
    existing_lines = {l.strip() for l in existing_text.splitlines() if l.strip()}
    missing = [l for l in wanted_lines if l not in existing_lines]

    if not missing:
        return f"[ok]      inputrc: {dst} has all bindings"
    if mode == "check":
        return f"[missing] inputrc: {dst} missing {len(missing)} binding(s)"
    if mode == "dry-run":
        return f"[plan]    inputrc: append {len(missing)} binding(s) to {dst}"

    if dst.exists():
        backup_file(dst)
    prefix = "" if (not existing_text or existing_text.endswith("\n")) else "\n"
    with dst.open("a", encoding="utf-8") as fh:
        fh.write(prefix + "\n".join(missing) + "\n")
    return f"[applied] inputrc: appended {len(missing)} binding(s) to {dst}"


def merge_json_key(
    dst: Path,
    key_path: list[str],
    desired_value: Any,
    *,
    mode: str,
    label: str,
) -> str:
    data: dict[str, Any] = {}
    if dst.exists():
        try:
            loaded = json.loads(dst.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                data = loaded
            else:
                return f"[warn]    {label}: {dst} is not a JSON object; skipping"
        except json.JSONDecodeError as exc:
            return f"[warn]    {label}: invalid JSON in {dst} ({exc}); skipping"

    cur: Any = data
    for k in key_path[:-1]:
        if isinstance(cur, dict) and k in cur:
            cur = cur[k]
        else:
            cur = None
            break

    leaf = key_path[-1]
    if isinstance(cur, dict) and cur.get(leaf) == desired_value:
        return f"[ok]      {label}: {'.'.join(key_path)} matches in {dst}"
    if mode == "check":
        return f"[missing] {label}: {'.'.join(key_path)} not set/different in {dst}"
    if mode == "dry-run":
        return f"[plan]    {label}: set {'.'.join(key_path)} in {dst}"

    dst.parent.mkdir(parents=True, exist_ok=True)
    if dst.exists():
        backup_file(dst)

    node = data
    for k in key_path[:-1]:
        nxt = node.get(k)
        if not isinstance(nxt, dict):
            nxt = {}
            node[k] = nxt
        node = nxt
    node[leaf] = desired_value
    dst.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    return f"[applied] {label}: updated {'.'.join(key_path)} in {dst}"


def sync_codex_config(home: Path, *, mode: str) -> list[str]:
    cfg_path = home / ".codex" / "config.toml"
    partner_dir = str(home / "dev" / "partner-mcp")
    desired_sections: dict[str, dict[str, Any]] = {
        **DESIRED_CODEX_SECTIONS,
        "mcp_servers.agy-partner": {
            "command": "uv",
            "args": ["run", "--directory", partner_dir, "partner-mcp-agy"],
            "tool_timeout_sec": 600,
            "default_tools_approval_mode": "approve",
        },
    }

    if not cfg_path.exists():
        if mode == "check":
            return [f"[missing] codex config: {cfg_path} does not exist"]
        if mode == "dry-run":
            return [f"[plan]    codex config: create {cfg_path} from portable snippet"]
        cfg_path.parent.mkdir(parents=True, exist_ok=True)
        snippet = (REPO_ROOT / "configs" / "codex-config.snippet.toml").read_text(encoding="utf-8")
        cfg_path.write_text(snippet.replace("${HOME}", str(home)), encoding="utf-8")
        return [f"[applied] codex config: created {cfg_path}"]

    if tomllib is None:
        return [f"[warn]    codex config: Python 3.11+ tomllib unavailable; merge configs/codex-config.snippet.toml into {cfg_path} manually"]

    raw_text = cfg_path.read_text(encoding="utf-8")
    try:
        parsed = tomllib.loads(raw_text)
    except Exception as exc:
        return [f"[warn]    codex config: failed to parse {cfg_path} ({exc}); skipping"]

    messages: list[str] = []
    sections_to_append: list[str] = []

    def lookup_section(doc: dict[str, Any], dotted: str) -> dict[str, Any] | None:
        cur: Any = doc
        for part in dotted.split("."):
            if isinstance(cur, dict) and part in cur:
                cur = cur[part]
            else:
                return None
        return cur if isinstance(cur, dict) else None

    for sec_name, wanted_kv in desired_sections.items():
        existing = lookup_section(parsed, sec_name)
        if existing is None:
            if mode == "check":
                messages.append(f"[missing] codex config: [{sec_name}] missing from {cfg_path}")
            elif mode == "dry-run":
                messages.append(f"[plan]    codex config: append [{sec_name}] to {cfg_path}")
            else:
                lines = [f"[{sec_name}]"]
                for k, v in wanted_kv.items():
                    lines.append(f"{k} = {format_toml_value(v)}")
                sections_to_append.append("\n".join(lines))
                messages.append(f"[applied] codex config: appended [{sec_name}] to {cfg_path}")
        else:
            diffs = [k for k, v in wanted_kv.items() if existing.get(k) != v]
            if not diffs:
                messages.append(f"[ok]      codex config: [{sec_name}] matches")
            else:
                messages.append(
                    f"[manual]  codex config: [{sec_name}] exists in {cfg_path} but differs on {', '.join(diffs)} "
                    "(review configs/codex-config.snippet.toml to avoid overwriting existing keys)"
                )

    if sections_to_append and mode == "apply":
        backup_file(cfg_path)
        prefix = "" if (not raw_text or raw_text.endswith("\n")) else "\n"
        with cfg_path.open("a", encoding="utf-8") as fh:
            fh.write(prefix + "\n" + "\n\n".join(sections_to_append) + "\n")

    return messages


def check_companion_environment(home: Path) -> list[str]:
    lines: list[str] = ["\nCompanion repos & CLI tools:"]
    repos = [
        ("agent-context (csync)", home / ".agent-context"),
        ("cresume", home / "dev" / "cresume"),
        ("partner-mcp", home / "dev" / "partner-mcp"),
        ("codex-charge-send (optional)", home / "dev" / "codex-charge-send"),
        ("design-taste-frontend skill (optional)", home / ".agents" / "skills" / "design-taste-frontend"),
    ]
    for name, path in repos:
        tag = "[ok]     " if path.exists() else "[absent] "
        lines.append(f"  {tag} {name}: {path}")

    tools = ["agy", "codex", "csync", "cresume", "uv", "gh", "fzf", "zstd", "git-lfs", "git-filter-repo"]
    found = [t for t in tools if shutil.which(t)]
    missing = [t for t in tools if not shutil.which(t)]
    lines.append(f"  PATH tools present: {', '.join(found) if found else '(none)'}")
    if missing:
        lines.append(f"  PATH tools missing: {', '.join(missing)}")
    return lines


def run(home: Path, *, mode: str, include_desktop_launcher: bool) -> list[str]:
    out: list[str] = []

    # 1. Scripts in ~/.local/bin
    out.append(
        ensure_symlink(
            REPO_ROOT / "bin" / "agy-statusline.py",
            home / ".local" / "bin" / "agy-statusline.py",
            mode=mode,
            label="agy-statusline",
        )
    )
    if include_desktop_launcher or Path("/usr/bin/chatgpt").exists():
        out.append(
            ensure_symlink(
                REPO_ROOT / "bin" / "chatgpt-desktop-launcher",
                home / ".local" / "bin" / "chatgpt-desktop-launcher",
                mode=mode,
                label="chatgpt-desktop-launcher",
            )
        )

    # 2. Skills
    skill_links = [
        ("skill:agy-partner", REPO_ROOT / "skills" / "agy-partner", home / ".codex" / "skills" / "agy-partner"),
        ("skill:codex-partner", REPO_ROOT / "skills" / "codex-partner", home / ".gemini" / "config" / "skills" / "codex-partner"),
        ("skill:deep-research", REPO_ROOT / "skills" / "deep-research", home / ".agents" / "skills" / "deep-research"),
    ]
    for label, src, dst in skill_links:
        out.append(ensure_symlink(src, dst, mode=mode, label=label))

    # 3. Readline ~/.inputrc
    out.append(merge_inputrc(REPO_ROOT / "configs" / "inputrc", home / ".inputrc", mode=mode))

    # 4. Antigravity settings.json (statusLine)
    agy_status = json.loads((REPO_ROOT / "configs" / "agy-settings.snippet.json").read_text(encoding="utf-8"))["statusLine"]
    out.append(
        merge_json_key(
            home / ".gemini" / "antigravity-cli" / "settings.json",
            ["statusLine"],
            agy_status,
            mode=mode,
            label="agy settings",
        )
    )

    # 5. Antigravity MCP config (codex-partner)
    mcp_template = (REPO_ROOT / "configs" / "agy-mcp.template.json").read_text(encoding="utf-8")
    mcp_obj = json.loads(mcp_template.replace("${HOME}", str(home)))["mcpServers"]["codex-partner"]
    out.append(
        merge_json_key(
            home / ".gemini" / "config" / "mcp_config.json",
            ["mcpServers", "codex-partner"],
            mcp_obj,
            mode=mode,
            label="agy mcp_config",
        )
    )

    # 6. Codex config.toml
    out.extend(sync_codex_config(home, mode=mode))

    # 7. Companion environment status
    out.extend(check_companion_environment(home))
    return out


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Check or apply portable local-tooling configuration.")
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--check", action="store_true", help="Audit current machine without modifying files (default).")
    group.add_argument("--dry-run", action="store_true", help="Preview changes without modifying files.")
    group.add_argument("--apply", action="store_true", help="Install symlinks and merge portable config snippets.")
    parser.add_argument("--home", type=Path, default=Path.home(), help="Override target HOME directory (useful for testing).")
    parser.add_argument("--include-desktop-launcher", action="store_true", help="Also link chatgpt-desktop-launcher.")
    args = parser.parse_args(argv)

    mode = "apply" if args.apply else ("dry-run" if args.dry_run else "check")
    for line in run(args.home.resolve(), mode=mode, include_desktop_launcher=args.include_desktop_launcher):
        print(line)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
