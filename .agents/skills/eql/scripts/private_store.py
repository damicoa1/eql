"""Shared storage for local, checksum-protected project catalogs."""

import hashlib
import json
import sqlite3
from contextlib import closing, contextmanager


def encode(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False, allow_nan=False)


def digest(raw):
    return hashlib.sha256(raw.encode()).hexdigest()


@contextmanager
def catalog(path, schema, *, create=False, write=False):
    if any(p.is_symlink() for p in (path, *path.parents)):
        raise ValueError("catalog requires a local project directory without symlinks")
    if create:
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        if not path.exists():
            path.touch(mode=0o600, exist_ok=True)
    elif not path.exists():
        yield None
        return
    if not path.is_file() or path.stat().st_nlink != 1:
        raise ValueError("invalid catalog path")
    mode = "rw" if write else "ro"
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=" + mode, uri=True)) as db, db:
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA trusted_schema=OFF")
        if write:
            db.execute("PRAGMA secure_delete=ON")
            db.execute("BEGIN IMMEDIATE")
        if create:
            db.execute(schema)
        yield db
