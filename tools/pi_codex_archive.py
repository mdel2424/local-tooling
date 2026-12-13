"""Local Codex rollout snapshots, separate from Pi transcript sync."""

import os
from pathlib import Path
import re
import shutil
import stat
import tempfile

ROLLOUT_ID = re.compile(r"([a-fA-F0-9]{8}(?:-[a-fA-F0-9]{4}){3}-[a-fA-F0-9]{12})\.jsonl$")


def codex_home():
    return Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex").expanduser()


def checkout():
    return Path(os.environ.get("PRESUME_CODEX_DIR") or Path.home() / "dev/codex-sessions").expanduser()


def vault():
    return Path.home() / ".local/share/presume/codex"


def sources():
    codex = codex_home()
    return (("sessions", codex / "sessions", "Local"),
            ("archived_sessions", codex / "archived_sessions", "Codex archive"),
            ("git", checkout(), "Git checkout"),
            ("sessions.bak", codex / "sessions.bak", "Local backup"),
            ("manual", Path.home() / "Codex Archive Sessions", "Local backup"))


def rollout_files(root):
    for path in root.rglob("rollout-*.jsonl"):
        match = ROLLOUT_ID.search(path.name)
        if match and ".git" not in path.relative_to(root).parts and not path.is_symlink() and path.is_file():
            yield path, match[1].lower()


def private_dir(path):
    path.mkdir(mode=0o700, exist_ok=True)
    info = path.lstat()
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
        raise ValueError(f"Codex archive directory must be private and not a symlink: {path}")


def version(info):
    return info.st_size, info.st_mtime_ns


def snapshot(source, target):
    """Copy a stable byte-for-byte snapshot. Never replace an archive with a partial write."""
    fd = os.open(source, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as stream:
        before = os.fstat(fd)
        if not stat.S_ISREG(before.st_mode):
            return "skipped"
        try:
            old = target.lstat()
        except FileNotFoundError:
            old = None
        if old is not None:
            if not stat.S_ISREG(old.st_mode) or old.st_uid != os.getuid() or old.st_mode & 0o077:
                raise ValueError(f"Existing rollout snapshot is not a private file: {target}")
            if version(old) == version(before):
                return "unchanged"
        with tempfile.NamedTemporaryFile(dir=target.parent, delete=False) as output:
            pending = Path(output.name)
            try:
                shutil.copyfileobj(stream, output)
                output.flush()
                if version(os.fstat(fd)) != version(before):
                    return "skipped"
                os.utime(pending, ns=(before.st_atime_ns, before.st_mtime_ns))
                pending.replace(target)
            finally:
                pending.unlink(missing_ok=True)
    return "copied"


def import_local():
    root = vault()
    root.parent.parent.mkdir(parents=True, exist_ok=True)
    private_dir(root.parent)
    private_dir(root)
    counts = {"copied": 0, "unchanged": 0, "skipped": 0}
    index = codex_home() / "session_index.jsonl"
    if index.is_file() and not index.is_symlink():
        try:
            snapshot(index, root / index.name)
        except FileNotFoundError:
            pass
    for name, source, _ in sources():
        if not source.is_dir():
            continue
        target = root / name
        private_dir(target)
        for path, _ in rollout_files(source):
            # Preserve each source separately; two copies of a UUID can have different history.
            # The picker deduplicates them by UUID, preferring the live copy when available.
            try:
                counts[snapshot(path, target / path.name)] += 1
            except FileNotFoundError:
                # The live Codex process may archive this file during the copy.
                counts["skipped"] += 1
    return counts
