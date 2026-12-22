"""Owner-private notebook snapshots and offline structural verification."""

import hashlib
import json
import os
import sqlite3
import tempfile
import zipfile
from contextlib import closing
from pathlib import Path

import agent_reports
import campaign

MAX_SIZE = 2 * 1024**3
FORMAT = "eql-notebook-v1"


def commands(sub):
    for name, help_text in (
        ("health", "check notebook integrity offline"),
        ("backup", "save a private, checksummed notebook archive"),
    ):
        parser = sub.add_parser(name, help=help_text)
        if name == "backup":
            parser.add_argument("archive", type=Path, help="new archive file")
        parser.add_argument("--json", action="store_true")


def check(db):
    db.execute("PRAGMA trusted_schema=OFF")
    db.execute("PRAGMA query_only=ON")
    if (
        db.execute("PRAGMA integrity_check(1)").fetchone()[0] != "ok"
        or db.execute("PRAGMA foreign_key_check").fetchone()
    ):
        raise ValueError("notebook failed SQLite checks")
    required = {"problem", "source", "hypothesis", "evidence", "artifact", "review"}
    tables = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    if not required <= tables or db.execute("SELECT count(*) FROM problem").fetchone()[0] != 1:
        raise ValueError("incomplete notebook schema")
    files = 0
    for key, content, sha in db.execute("SELECT evidence,content,digest FROM artifact"):
        if not isinstance(content, bytes) or hashlib.sha256(content).hexdigest() != sha:
            raise ValueError(f"attachment checksum mismatch at E{key}")
        files += 1
    states = []
    if "campaign" in tables:
        for (key,) in db.execute("SELECT id FROM campaign ORDER BY id"):
            try:
                data = campaign.load(db, key)
                planned = set(campaign.schedule(data))
                if len(data["attempts"]) > data["settings"]["max_calls"] or any(
                    (a.get("generation"), a["stage"], a["role"]) not in planned
                    for a in data["attempts"]
                ):
                    raise ValueError("inconsistent campaign attempts")
                states.append({"campaign": key, "state": data["state"]})
            except (KeyError, IndexError, TypeError, AttributeError, ValueError) as exc:
                raise ValueError(f"corrupt campaign checkpoint C{key}") from exc
    if "exploration" in tables:
        import exploration

        exploration.load(db, replay=True)
    if "experiment_loop" in tables:
        import experiment_loop

        experiment_loop.replay(db, *experiment_loop.load(db))
    return {
        "integrity": "ok",
        "attachments": files,
        "campaigns": states,
        "evidence": db.execute("SELECT count(*) FROM evidence").fetchone()[0],
    }


def inspect(path):
    with closing(agent_reports.connect(path)) as db:
        db.execute("BEGIN")
        try:
            return check(db)
        except (KeyError, IndexError, TypeError, AttributeError, ArithmeticError) as exc:
            raise ValueError("damaged notebook records") from exc


def sha256(path):
    with path.open("rb") as src:
        return hashlib.file_digest(src, "sha256").hexdigest()


def publish(tmp, dest):
    with tmp.open("rb") as stream:
        os.fsync(stream.fileno())
    # A same-filesystem hard link publishes the complete file without replacing any path.
    os.link(tmp, dest)


def transfer(source, destination, *, restore=False):
    if source.is_symlink() or not source.is_file():
        raise ValueError("choose an existing regular file")
    if destination.exists() or destination.is_symlink():
        raise ValueError("choose a new destination")
    destination.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=destination.parent) as work:
        notebook = Path(work) / "notebook.sqlite"
        notebook.touch(mode=0o600)
        if restore:
            try:
                with zipfile.ZipFile(source) as archive:
                    if sorted(archive.namelist()) != ["manifest.json", "notebook.sqlite"]:
                        raise ValueError("unexpected archive contents")
                    info = archive.getinfo("notebook.sqlite")
                    if (
                        info.file_size > MAX_SIZE
                        or archive.getinfo("manifest.json").file_size > 2048
                        or any(
                            i.compress_type != zipfile.ZIP_STORED or i.flag_bits & 1
                            for i in archive.infolist()
                        )
                    ):
                        raise ValueError("unsupported archive size or encoding")
                    meta = json.loads(archive.read("manifest.json"))
                    with archive.open(info) as src, notebook.open("wb") as out:
                        while chunk := src.read(1024 * 1024):
                            out.write(chunk)
            except (zipfile.BadZipFile, EOFError, RuntimeError) as exc:
                raise ValueError("damaged notebook archive") from exc
            digest = sha256(notebook)
            if meta not in (
                {"format": FORMAT, "sha256": digest},
                {"format": "discovery-notebook-v1", "sha256": digest},
            ):
                raise ValueError("archive checksum or format mismatch")
            result = inspect(notebook)
            for suffix in ("-wal", "-shm", "-journal"):
                if os.path.lexists(str(destination) + suffix):
                    raise ValueError("choose a destination without existing SQLite sidecar files")
            publish(notebook, destination)
        else:
            with (
                campaign.exclusive(source),
                closing(agent_reports.connect(source)) as db,
                closing(sqlite3.connect(notebook)) as target,
            ):
                if (
                    db.execute("PRAGMA page_count").fetchone()[0]
                    * db.execute("PRAGMA page_size").fetchone()[0]
                    > MAX_SIZE
                ):
                    raise ValueError("notebook exceeds 2 GiB backup limit")
                db.backup(target)
                target.execute("PRAGMA journal_mode=DELETE")
            result = inspect(notebook)
            meta = {"format": FORMAT, "sha256": sha256(notebook)}
            tmp = Path(work) / "backup.zip"
            tmp.touch(mode=0o600)
            with zipfile.ZipFile(tmp, "w") as archive:
                archive.write(notebook, notebook.name)
                archive.writestr("manifest.json", json.dumps(meta))
            publish(tmp, destination)
    return dict(result, path=str(destination), sha256=meta["sha256"])


def execute(args):
    if args.action == "health":
        result = inspect(args.database)
    elif args.action == "backup":
        result = transfer(args.database, args.archive)
    else:
        result = transfer(args.archive, args.database, restore=True)
    if args.json:
        return json.dumps(result, indent=2)
    return "\n".join(
        [
            f"{args.action.capitalize()} · {result.get('path', args.database)} · integrity OK",
            f"{result['evidence']} evidence records · {result['attachments']} checked attachments",
            *[f"C{x['campaign']} · {x['state']}" for x in result["campaigns"]],
            "Structural checks do not certify scientific conclusions.",
        ]
    )
