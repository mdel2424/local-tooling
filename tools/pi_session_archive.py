"""Mergeable archive flags; never write into Pi session transcripts."""

from contextlib import closing
import hashlib
import json
import os
import re
import sqlite3

BRANCH = "presume-archive"
BLOB = "archive.json"
MAX_BYTES = 4 * 1024 * 1024
MAX_VERSION = 2**63 - 1
ARCHIVED_CANCEL = 3
ARCHIVED_OPEN = 4
KEY = re.compile(r"[0-9a-f]{64}")


def session_key(filename):
    # Pi's filename includes the creation time and ID. Don't publish it or its workspace.
    return hashlib.sha256(os.fsencode(filename)).hexdigest()


def order(flag):
    version, archived = flag
    return version, not archived  # Concurrent writes at the same version prefer visibility.


def decode(data):
    if len(data) > MAX_BYTES:
        raise ValueError("The archive data is too large.")
    try:
        payload = json.loads(data)
    except (ValueError, RecursionError) as exc:
        raise ValueError("Invalid archive JSON.") from exc
    if (not isinstance(payload, dict) or set(payload) != {"format", "sessions"}
            or type(payload["format"]) is not int or payload["format"] != 1
            or not isinstance(payload["sessions"], dict)):
        raise ValueError("Unrecognized archive format.")
    flags = {}
    for key, flag in payload["sessions"].items():
        if (not KEY.fullmatch(key) or not isinstance(flag, list) or len(flag) != 2
                or type(flag[0]) is not int or not 1 <= flag[0] <= MAX_VERSION
                or type(flag[1]) is not bool):
            raise ValueError("Invalid archive flag.")
        flags[key] = tuple(flag)
    return flags


def encode(flags):
    data = (json.dumps({"format": 1, "sessions": flags}, sort_keys=True, separators=(",", ":")) + "\n").encode()
    decode(data)  # Validate local records too, before allowing them out of the machine.
    return data


def state(root, *, remote=None, change=None):
    path = root.parent / "presume-archive.sqlite3"
    if path.is_symlink() or (path.exists() and not path.is_file()):
        raise ValueError("The archive database must be a regular file.")
    if not path.exists():
        if not remote and change is None:
            return {}
        path.touch(mode=0o600, exist_ok=True)

    with closing(sqlite3.connect(path)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        version = db.execute("PRAGMA user_version").fetchone()[0]
        if version == 0:
            db.execute("CREATE TABLE IF NOT EXISTS flags (key TEXT PRIMARY KEY, version INTEGER NOT NULL, archived INTEGER NOT NULL)")
            if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='archive'").fetchone():
                legacy = db.execute("SELECT session FROM archive")
                db.executemany("INSERT OR IGNORE INTO flags VALUES (?, 1, 1)",
                               ((session_key(name),) for (name,) in legacy))
            db.execute("PRAGMA user_version = 1")
        elif version != 1:
            raise ValueError("Unrecognized local archive version.")

        flags = {key: (rev, bool(archived)) for key, rev, archived in db.execute("SELECT * FROM flags")}
        updates = {}
        for key, flag in (remote or {}).items():
            if key not in flags or order(flag) > order(flags[key]):
                updates[key] = flags[key] = flag
        if change is not None:
            filename, archived = change
            key = session_key(filename)
            rev = flags.get(key, (0, False))[0] + 1
            if rev > MAX_VERSION:
                raise ValueError("The archive flag version is too large.")
            updates[key] = flags[key] = (rev, archived)
        db.executemany("INSERT OR REPLACE INTO flags VALUES (?, ?, ?)",
                       ((key, rev, archived) for key, (rev, archived) in updates.items()))
        return flags
