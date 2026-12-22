"""Opt-in remote imports. Only the data CLI turns a remote URI into a local file."""

import importlib.util
import re
import tempfile
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import quote, unquote, urlsplit

import data_sources

MAX_BYTES = 64 * 1024**2
OBJECTS = {"s3", "gs"}
ALIASES = {"gcs": "gs", "postgresql": "postgres"}
DRIVERS = {
    "s3": (
        "boto3",
        "boto3",
        "s3://bucket/path.csv",
        "Public by default. Pass --auth to use your AWS credential chain.",
    ),
    "gs": (
        "google.cloud.storage",
        "google-cloud-storage",
        "gs://bucket/path.csv",
        "Public by default. Pass --auth to use Google Application Default Credentials.",
    ),
    "bigquery": (
        "google.cloud.bigquery",
        "google-cloud-bigquery",
        "bigquery://project/dataset/table",
        "Pass --auth to use Google Application Default Credentials. Reads table rows without SQL jobs.",
    ),
    "postgres": (
        "psycopg",
        "psycopg[binary]>=3.2",
        "postgres://public/table",
        "Set EQL_POSTGRES_URL to a read-only PostgreSQL URL.",
    ),
    "mysql": (
        "pymysql",
        "pymysql[rsa]>=1.2.4",
        "mysql://database/table",
        "Set EQL_MYSQL_URL to a read-only MySQL URL for that database.",
    ),
    "supabase": (
        "psycopg",
        "psycopg[binary]>=3.2",
        "supabase://public/table",
        "Set EQL_SUPABASE_URL to a read-only direct or session pooler PostgreSQL URL.",
    ),
}
PREFIXES = tuple(k + "://" for k in DRIVERS)


class RemoteError(ValueError):
    """A message safe to display without exposing provider diagnostics."""


def setup(provider):
    module, package, example, guide = DRIVERS[provider]
    try:
        ready = importlib.util.find_spec(module) is not None
    except ImportError:
        ready = False
    prefix = "" if ready else f"uv run --with '{package}' "
    auth = " --auth" if provider == "bigquery" else ""
    return {
        "ready": ready,
        "package": package,
        "example": example,
        "guide": guide,
        "command": f"{prefix}./eql data add {example}{auth}",
    }


def identifier(name):
    return bool(re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]{0,62}", name))


@dataclass(frozen=True)
class Target:
    kind: str
    scope: str
    path: str

    @property
    def uri(self):
        return f"{self.kind}://{self.scope}/{quote(self.path)}"


def parse(value, *, browse=False):
    if (
        not value.startswith(PREFIXES)
        or not value.isprintable()
        or len(value) > 2048
        or "?" in value
        or "#" in value
        or re.search(r"%(?![a-fA-F0-9]{2})", value)
    ):
        raise RemoteError("choose a supported dataset URI without credentials, query or fragment")
    try:
        url = urlsplit(value)
        path = unquote(url.path[1:], errors="strict")
    except ValueError:
        raise RemoteError("invalid source URI") from None
    kind, scope = url.scheme, url.netloc
    if kind in OBJECTS:
        if not re.fullmatch(r"[a-z0-9][a-z0-9.-]{1,220}[a-z0-9]", scope) or ".." in scope:
            raise RemoteError("invalid bucket name")
        if not path.isprintable() or "\\" in path or any(p in (".", "..") for p in path.split("/")):
            raise RemoteError("invalid object key")
        if not browse and (
            path.endswith("/") or Path(path).suffix.lower() not in data_sources.FORMATS
        ):
            raise RemoteError("choose one supported data file. Use data browse for a prefix")
    else:
        if kind == "bigquery":
            if not re.fullmatch(r"[a-z][a-z0-9-]{4,28}[a-z0-9]", scope) or path.count("/") != int(
                not browse
            ):
                raise RemoteError(
                    "use bigquery://project/dataset for browsing or append /table to import"
                )
            dataset, _, path = path.partition("/")
            scope += "/" + dataset
        else:
            dataset = scope
        valid_path = not path if browse else identifier(path)
        if not identifier(dataset) or not valid_path:
            raise RemoteError("use simple schema and table names without credentials or SQL")
    return Target(kind, scope, path)


@contextmanager
def failures(kind):
    try:
        yield
    except RemoteError:
        raise
    except ImportError:
        raise RemoteError(f"missing optional driver. Run ./eql data setup {kind}") from None
    except Exception as exc:  # noqa: BLE001 - sanitize all provider exceptions at the CLI boundary
        # Third-party exceptions may include credentials, hosts, signed URLs or row contents.
        status = getattr(exc, "response", None)
        code = (
            status.get("Error", {}).get("Code")
            if isinstance(status, dict)
            else getattr(exc, "code", None)
        )
        if code in (404, "404", "NoSuchKey", "NoSuchBucket", "NoSuchVersion"):
            raise RemoteError(
                "object, bucket or revision not found. Check the URI and access"
            ) from None
        if code in (401, 403, "403", "AccessDenied"):
            raise RemoteError("access denied. Check --auth and read permissions") from None
        if code in (412, "PreconditionFailed"):
            raise RemoteError("object revision changed. Check --revision and retry") from None
        raise RemoteError(
            f"{kind} read failed. Check the source, permissions, connection and ./eql data setup {kind}"
        ) from None


def browse(args):
    target = parse(args.source, browse=True)
    if args.auth and target.kind not in OBJECTS | {"bigquery"}:
        raise RemoteError("database connections use their own URL environment variable")
    if not 1 <= args.limit <= 100:
        raise RemoteError("choose a browse limit of 1–100")
    with failures(target.kind):
        if target.kind in OBJECTS:
            import data_objects

            entries = data_objects.browse(target, args)
        else:
            import data_tables

            entries = data_tables.browse(target, args)
    return {
        "source": target.uri,
        "entries": entries[: args.limit],
        "more": len(entries) > args.limit,
    }


@contextmanager
def download(target, args):
    with tempfile.TemporaryDirectory(prefix="eql-import-") as directory:
        with failures(target.kind):
            if target.kind in OBJECTS:
                import data_objects

                path = Path(directory) / ("dataset" + Path(target.path).suffix.lower())
                origin = data_objects.fetch(target, path, args)
                stem = Path(target.path).stem
            else:
                import data_tables

                path = Path(directory) / "dataset.jsonl"
                origin = data_tables.fetch(target, path, args)
                stem = target.path
        yield path, origin, stem
