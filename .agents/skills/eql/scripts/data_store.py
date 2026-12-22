"""Streaming normalized rows and a private, versioned, project-local snapshot catalog."""

import hashlib
import json
import os
import re
import sqlite3
import tempfile
from contextlib import closing, contextmanager
from datetime import UTC, datetime
from pathlib import Path

import data_sources
import workspace


def data_root():
    return workspace.state_dir() / "data"


NAME = r"[A-Za-z0-9][A-Za-z0-9_.-]{0,63}"


def guard(path):
    root = data_root()
    if path.is_symlink() or root.is_symlink() or root.parent.is_symlink():
        raise ValueError("registered data requires local files without symlinks")


def encode(row):
    raw = (
        json.dumps(row, ensure_ascii=False, allow_nan=False, separators=(",", ":")) + "\n"
    ).encode()
    if len(raw) > data_sources.MAX_ROW:
        raise ValueError("normalized row exceeds 4 MiB")
    return raw


@contextmanager
def catalog(write=False):
    path = data_root() / "catalog"
    guard(path)
    if path.exists() and (not path.is_file() or path.stat().st_nlink != 1):
        raise ValueError("invalid data catalog")
    if write:
        data_root().mkdir(mode=0o700, parents=True, exist_ok=True)
        path.touch(mode=0o600, exist_ok=True)
    elif not path.is_file():
        raise ValueError("no registered datasets. Use ./eql data add FILE")
    mode = "rw" if write else "ro"
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=" + mode, uri=True)) as db:
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA trusted_schema=OFF")
        if write:
            db.execute("""CREATE TABLE IF NOT EXISTS dataset(
                name TEXT NOT NULL, version INTEGER NOT NULL, sha256 TEXT NOT NULL,
                rows INTEGER NOT NULL, columns INTEGER NOT NULL, bytes INTEGER NOT NULL,
                source TEXT NOT NULL, created TEXT NOT NULL, PRIMARY KEY(name,version))""")
            db.execute("BEGIN IMMEDIATE")
        with db:
            yield db


def listing():
    if not (data_root() / "catalog").exists():
        return []
    with catalog() as db:
        return [dict(row) for row in db.execute("SELECT * FROM dataset ORDER BY name,version DESC")]


def lookup(ref):
    match = re.fullmatch(f"@({NAME})(?::([1-9][0-9]{{0,8}}))?", ref)
    if not match:
        raise ValueError("use @name or @name:version for a registered dataset")
    name, version = match.groups()
    with catalog() as db:
        result = db.execute(
            """SELECT * FROM dataset WHERE name=? AND (? IS NULL OR version=?)
                            ORDER BY version DESC LIMIT 1""",
            (name, version, version),
        ).fetchone()
    if not result:
        raise ValueError(f"unknown dataset {ref}")
    return dict(result)


def location(digest):
    if not re.fullmatch("[a-f0-9]{64}", digest):
        raise ValueError("invalid dataset fingerprint")
    path = data_root() / (digest + ".rows")
    guard(path)
    return path


def registered(entry):
    path = location(entry["sha256"])
    with path.open("rb") as stream:
        if hashlib.file_digest(stream, "sha256").hexdigest() != entry["sha256"]:
            raise ValueError("registered dataset failed its fingerprint check")
    with closing(data_sources.json_lines(path)) as source:
        names = data_sources.header(next(source, []))
        yield names
        for row in source:
            if not isinstance(row, list) or len(row) != len(names):
                raise ValueError("invalid snapshot row")
            yield [data_sources.scalar(v) for v in row]


class Reader:
    def __init__(self, source, registry, sink):
        self.source = source
        self.registry = registry
        self.sink = sink
        self.names = next(source)
        self.hasher = hashlib.sha256()
        self.count = 0
        self.size = 0
        self.update(self.names)

    def update(self, row):
        raw = encode(row)
        self.hasher.update(raw)
        self.size += len(raw)
        if self.sink:
            self.sink.write(raw)
        return raw

    def __iter__(self):
        for row in self.source:
            self.count += 1
            raw = self.update(row)
            yield row, raw
        if self.registry and (
            self.digest != self.registry["sha256"] or self.count != self.registry["rows"]
        ):
            raise ValueError("inconsistent dataset snapshot")

    @property
    def digest(self):
        return self.hasher.hexdigest()


@contextmanager
def read(ref, table=None, sheet=None, sink=None):
    entry = None
    if str(ref).startswith("@"):
        if table or sheet:
            raise ValueError("registered datasets already have their table or sheet selected")
        entry = lookup(str(ref))
        source = registered(entry)
    else:
        source = data_sources.rows(Path(ref), table, sheet)
    with closing(source):
        yield Reader(source, entry, sink)


def add(path, name=None, table=None, sheet=None, *, source_uri=None):
    if str(path).startswith("@"):
        raise ValueError("register a file or directory, not another snapshot")
    name = name or Path(path).resolve().stem
    if not re.fullmatch(NAME, name):
        raise ValueError("choose --name with up to 64 letters, digits, dots, underscores or dashes")
    root = data_root()
    guard(root)
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=root) as tmp:
        with read(path, table, sheet, sink=tmp) as reader:
            for _ in reader:
                pass
        tmp.flush()
        os.fsync(tmp.fileno())
        digest = reader.digest
        dest = location(digest)
        with catalog(write=True) as db:
            last = db.execute(
                "SELECT * FROM dataset WHERE name=? ORDER BY version DESC LIMIT 1", (name,)
            ).fetchone()
            if dest.exists():
                with dest.open("rb") as saved:
                    if hashlib.file_digest(saved, "sha256").hexdigest() != digest:
                        raise ValueError("existing dataset snapshot is corrupt")
            else:
                os.link(tmp.name, dest)
            source = source_uri or str(Path(path).resolve())
            if table or sheet:
                source += f" · {table or sheet}"
            # Preserve the remote citation even if the selected rows did not change.
            if (
                last
                and last["sha256"] == digest
                and (last["source"] == source or (not source_uri and "://" not in last["source"]))
            ):
                return dict(last)
            version = last["version"] + 1 if last else 1
            db.execute(
                "INSERT INTO dataset VALUES(?,?,?,?,?,?,?,?)",
                (
                    name,
                    version,
                    digest,
                    reader.count,
                    len(reader.names),
                    reader.size,
                    source,
                    datetime.now(UTC).isoformat(),
                ),
            )
            return dict(
                db.execute(
                    "SELECT * FROM dataset WHERE name=? AND version=?", (name, version)
                ).fetchone()
            )


@contextmanager
def unique_rows():
    """Disk-backed uniqueness check without retaining raw values."""
    with closing(sqlite3.connect("")) as db:
        db.execute("CREATE TABLE seen(key BLOB PRIMARY KEY) WITHOUT ROWID")

        def insert(row):
            return (
                db.execute(
                    "INSERT OR IGNORE INTO seen VALUES(?)", (hashlib.sha256(row).digest(),)
                ).rowcount
                == 1
            )

        yield insert
