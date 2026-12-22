"""Read CSV, TSV, JSON, JSONL, SQLite, XLSX, Parquet and Arrow IPC files locally
or from GitHub, S3, Google Cloud Storage, BigQuery, PostgreSQL, MySQL and Supabase.
Register with add for offline experiments."""

import argparse
import importlib.util
import json
import sqlite3
from contextlib import ExitStack
from itertools import islice

import data_github
import data_profile
import data_remote
import data_store
from papers import clean

COMMANDS = {
    "list": "list local snapshots and versions",
    "add": "save a private, versioned snapshot",
    "browse": "list objects or database tables",
    "github": "browse GitHub folders and supported data files",
    "preview": "show the first few rows",
    "inspect": "show row count, fingerprint and inferred schema",
    "profile": "compute streaming numeric statistics",
    "validate": "check for missing, invalid, mixed and duplicate data",
    "diff": "compare two schemas, fingerprints and profiles",
    "usage": "sum registered storage and row counts",
    "setup": "check optional readers and connector setup",
}


def selectors(parser):
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--table", help="SQLite table name")
    group.add_argument("--sheet", help="Excel worksheet name")


def options(parser):
    selectors(parser)
    parser.add_argument("--inputs", nargs="+", help="input column names in order")
    parser.add_argument("--output", help="target column (default last column other than split)")


def parser():
    cli = argparse.ArgumentParser(prog="eql data", description=__doc__)
    cli.add_argument("--json", action="store_true", help="list versions as JSON")
    subs = cli.add_subparsers(dest="operation")
    for op, description in COMMANDS.items():
        cmd = subs.add_parser(op, help=description, description=description)
        cmd.add_argument("--json", action="store_true", default=argparse.SUPPRESS)
        if op == "setup":
            cmd.add_argument(
                "connector", nargs="?", choices=[*data_remote.DRIVERS, *data_remote.ALIASES]
            )
            continue
        if op == "browse":
            cmd.add_argument(
                "source",
                help="s3://bucket/prefix, gs://bucket/prefix, bigquery://project/dataset, postgres://schema, mysql://database or supabase://schema",
            )
            cmd.add_argument("--limit", type=int, default=25, help="1–100 entries")
            cmd.add_argument("--auth", action="store_true", help="use AWS or Google credentials")
            continue
        if op in ("list", "usage"):
            continue
        cmd.add_argument("--ref", help="GitHub branch, tag or commit for github:// sources")
        cmd.add_argument(
            "--auth",
            action="store_true",
            help="use EQL_GITHUB_TOKEN, AWS credentials or Google Application Default Credentials",
        )
        if op == "github":
            cmd.add_argument("source", help="OWNER/REPO[/folder] or GitHub folder link")
            continue
        cmd.add_argument(
            "source",
            help="file, folder, GitHub link, connector URI or @dataset[:version]",
        )
        selectors(cmd)
        cmd.add_argument(
            "--revision", help="S3 VersionId or etag:VALUE, or Google Storage generation"
        )
        cmd.add_argument("--columns", help="comma-separated remote table columns")
        if op != "preview":
            cmd.add_argument(
                "--max-rows",
                type=int,
                help="reject larger remote tables (default 10000, max 100000)",
            )
        if op == "diff":
            cmd.add_argument("other")
        if op == "add":
            cmd.add_argument("--name", help="dataset name (default filename stem)")
        if op == "preview":
            cmd.add_argument("--limit", type=int, default=5, help="1–100 rows")
        if op in ("profile", "validate"):
            cmd.add_argument(
                "--rust", action="store_true", help="compile and use the Rust statistics worker"
            )
    return cli


def run(args):
    if args.operation == "browse":
        return data_remote.browse(args)
    if args.operation == "github":
        return data_github.browse(args.source, args.ref, args.auth)
    if args.operation in ("setup", "usage", "list"):
        return local(args)
    if args.operation == "preview" and not 1 <= args.limit <= 100:
        raise ValueError("choose a preview limit of 1–100")
    args = argparse.Namespace(**vars(args))
    targets = {}
    github = {}
    for key in ("source", "other"):
        value = getattr(args, key, "")
        if value.startswith(data_github.PREFIXES):
            data_github.parse(value, args.ref)
            github[key] = value
        elif value.startswith(data_remote.PREFIXES):
            targets[key] = data_remote.parse(value)
        elif "://" in value:
            raise ValueError("use a supported connector URI. See ./eql data setup")
    kinds = {t.kind for t in targets.values()}
    if args.ref is not None and not github:
        raise ValueError("--ref requires a GitHub source")
    if args.auth and not (github or kinds & {"s3", "gs", "bigquery"}):
        raise ValueError("--auth requires a GitHub, S3, Google Storage or BigQuery source")
    if args.revision is not None and not kinds & data_remote.OBJECTS:
        raise ValueError("--revision requires S3 or Google Storage")
    if (
        args.columns is not None or getattr(args, "max_rows", None) is not None
    ) and not kinds - data_remote.OBJECTS:
        raise ValueError("--columns and --max-rows require a remote table")
    if kinds - data_remote.OBJECTS and (args.sheet or args.table):
        raise ValueError("use the table name in the database URI")
    with ExitStack() as stack:
        urls = {}
        for key, value in {**github, **targets}.items():
            context = (
                data_github.download(value, args.ref, args.auth)
                if key in github
                else data_remote.download(value, args)
            )
            file, urls[key], stem = stack.enter_context(context)
            setattr(args, key, str(file))
            if args.operation == "add" and not args.name:
                args.name = stem
        if args.operation == "add":
            return data_store.add(
                args.source, args.name, args.table, args.sheet, source_uri=urls.get("source")
            )
        result = local(args)
        for label, group in (("github", github), ("remote", targets)):
            if group:
                result[label] = {key: urls[key] for key in group}
        return result


def local(args):
    op = args.operation
    if op == "setup":
        if args.connector:
            kind = data_remote.ALIASES.get(args.connector, args.connector)
            return {"connector": kind, **data_remote.setup(kind)}
        return {
            "connectors": {k: data_remote.setup(k) for k in data_remote.DRIVERS},
            "built_in": ["CSV", "TSV", "JSON", "JSONL", "SQLite"],
            "github_setup": "Public files need no setup. For private files set EQL_GITHUB_TOKEN with Contents read access and pass --auth.",
            "xlsx": all(importlib.util.find_spec(m) for m in ("openpyxl", "defusedxml")),
            "arrow_parquet": bool(importlib.util.find_spec("pyarrow")),
            "optional_command": "uv run --with openpyxl --with defusedxml --with pyarrow ./eql data setup",
        }
    if op in ("list", "usage"):
        entries = data_store.listing()
        if op == "list":
            return {"datasets": entries}
        objects = {v["sha256"]: v for v in entries}
        return {
            "datasets": len({v["name"] for v in entries}),
            "versions": len(entries),
            "snapshots": len(objects),
            "rows": sum(v["rows"] for v in objects.values()),
            "bytes": sum(v["bytes"] for v in objects.values()),
        }
    source = (args.source, args.table, args.sheet)
    if op == "preview":
        with data_store.read(*source) as reader:
            return {"columns": reader.names, "rows": [row for row, _ in islice(reader, args.limit)]}
    if op == "diff" and args.source.startswith("@"):
        source = (args.source, None, None)
    profile = data_profile.scan(
        *source, validate=op == "validate", rust=getattr(args, "rust", False)
    )
    if op == "diff":
        other = (
            data_profile.scan(args.other)
            if args.other.startswith("@")
            else data_profile.scan(args.other, args.table, args.sheet)
        )
        return data_profile.diff(profile, other)
    if op == "inspect":
        profile["columns"] = [
            {k: c[k] for k in ("name", "type", "missing", "invalid")} for c in profile["columns"]
        ]
    return profile


def display(v):
    if v is None:
        return "—"
    if isinstance(v, float):
        return f"{v:.8g}"
    return clean(str(v))


def quantity(n, label):
    return f"{n:,} {label}" + ("" if n == 1 else "s")


def render(op, result):
    if op == "browse":
        lines = [result["source"]]
        for entry in result["entries"]:
            lines.append(
                entry["uri"] + (f" · {entry['bytes']:,} bytes" if "bytes" in entry else "")
            )
        if len(lines) == 1:
            lines.append("No matching objects or tables.")
        if result["more"]:
            lines.append("More results available. Narrow the prefix or raise --limit.")
        return "\n".join(lines)
    if op == "setup" and "connector" in result:
        status = "driver ready" if result["ready"] else "optional driver"
        return "\n".join(
            [
                f"{result['connector']} · {status}",
                result["guide"],
                result["command"],
            ]
        )
    if op == "github":
        lines = [result["source"]]
        for entry in result["entries"]:
            size = "folder" if entry["kind"] == "folder" else f"{entry['bytes']:,} bytes"
            lines.append(f"{entry['name']} · {size}")
        if len(lines) == 1:
            lines.append("No supported data files or folders here.")
        else:
            lines.append("Use --json for pinned links, then ./eql data add FILE_LINK")
        return "\n".join(lines)
    lines = [f"GitHub {key} · {url}" for key, url in result.get("github", {}).items()]
    lines.extend(f"Remote {k} · {clean(v)}" for k, v in result.get("remote", {}).items())
    return "\n".join([*lines, render_local(op, result)])


def render_local(op, result):
    if op in ("list", "add"):
        entries = result["datasets"] if op == "list" else [result]
        if not entries:
            return "No local datasets yet. Register one with ./eql data add FILE"
        return "\n".join(
            f"@{e['name']}:{e['version']} · {e['rows']:,} rows × {e['columns']} columns · {e['sha256'][:12]} · {clean(e['source'])}"
            for e in entries
        )
    if op == "usage":
        return (
            f"{quantity(result['datasets'], 'dataset')} · {quantity(result['versions'], 'version')} · {quantity(result['snapshots'], 'unique snapshot')}\n"
            f"{result['rows']:,} rows · {result['bytes']:,} bytes of normalized data"
        )
    if op == "setup":
        return (
            "Built in · "
            + ", ".join(result["built_in"])
            + "\n"
            + "GitHub · "
            + result["github_setup"]
            + "\n"
            + "XLSX · "
            + ("ready" if result["xlsx"] else "optional")
            + "\n"
            + "Parquet and Arrow · "
            + ("ready" if result["arrow_parquet"] else "optional")
            + "\n"
            + "To enable all formats for one invocation, use this prefix with your command\n"
            + result["optional_command"]
            + "\n\nConnectors · ./eql data setup NAME\n"
            + "\n".join(
                f"{k:<10} {'ready' if v['ready'] else 'optional':<9}  {v['example']}"
                for k, v in result["connectors"].items()
            )
        )
    if op == "preview":
        rows = [[display(v)[:64] for v in row] for row in [result["columns"], *result["rows"]]]
        widths = [max(map(len, col)) for col in zip(*rows, strict=True)]
        return "\n".join(
            "  ".join(v.ljust(w) for v, w in zip(row, widths, strict=True)).rstrip() for row in rows
        )
    if op == "diff":
        lines = [
            "Identical data" if result["same"] else "Different data",
            f"Rows · {result['rows'][0]:,} → {result['rows'][1]:,}",
        ]
        for k in ("added", "removed"):
            if result[k]:
                lines.append(k.title() + " · " + ", ".join(result[k]))
        for name, changes in result["changed"].items():
            lines.append(
                name
                + " · "
                + " · ".join(
                    f"{key} {display(a)} → {display(b)}" for key, (a, b) in changes.items()
                )
            )
        return "\n".join(lines)
    lines = [
        f"{result['rows']:,} rows × {len(result['columns'])} columns · {result['bytes']:,} normalized bytes",
        "SHA-256 · " + result["sha256"],
        "",
    ]
    width = max(len(c["name"]) for c in result["columns"])
    for c in result["columns"]:
        line = (
            f"{c['name']:<{width}}  {c['type']:<8}  {c['missing']} missing · {c['invalid']} invalid"
        )
        if "numeric" in c:
            line += f" · n {c['numeric']:,} · range {display(c['min'])} to {display(c['max'])} · mean {display(c['mean'])} · SD {display(c['stddev'])}"
        lines.append(line)
    if op == "validate":
        lines.extend(
            ["", "Validation passed" if result["valid"] else "Validation failed", *result["issues"]]
        )
    return "\n".join(lines)


def main(argv):
    args = parser().parse_args(argv)
    args.operation = args.operation or "list"
    try:
        result = run(args)
    except (OSError, ValueError, OverflowError, sqlite3.Error) as exc:
        if not args.json:
            raise ValueError(clean(str(exc))) from exc
        print(json.dumps({"error": clean(str(exc))}))
        raise SystemExit(1) from exc
    print(
        json.dumps(result, allow_nan=False, ensure_ascii=False, indent=2)
        if args.json
        else render(args.operation, result)
    )
    if result.get("valid") is False:
        raise SystemExit(1)
