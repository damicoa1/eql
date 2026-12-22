"""Streaming descriptive statistics and quality checks for local datasets."""

import math
import re
import struct
import subprocess
from collections import Counter
from contextlib import contextmanager, nullcontext

import data_store
import native

NUMBER = re.compile(r"[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?")


def classify(value):
    if isinstance(value, str):
        value = value.strip()
        if value.lower() in ("true", "false"):
            return "boolean", None
        if value.lower() in ("nan", "inf", "infinity", "+inf", "-inf", "+infinity", "-infinity"):
            return "invalid", None
        if NUMBER.fullmatch(value):
            value = float(value)
    if value is None or value == "":
        return "missing", None
    if isinstance(value, bool):
        return "boolean", None
    if isinstance(value, (int, float)):
        if not math.isfinite(value):
            return "invalid", None
        return ("integer" if float(value).is_integer() else "number"), float(value)
    return "text", None


def update(stats, x):
    n, low, high, mean, m2 = stats
    delta = x - mean
    mean += delta / (n + 1)
    return (n + 1, min(low, x), max(high, x), mean, m2 + delta * (x - mean))


@contextmanager
def kernel(width, rust):
    stats = [(0, math.inf, -math.inf, 0.0, 0.0)] * width
    if not rust:

        def add(values):
            for i, x in enumerate(values):
                if x is not None:
                    stats[i] = update(stats[i], x)

        yield add, stats
        return
    pack = struct.Struct(f">{width}d").pack
    with (
        native.build("data_profile.rs") as worker,
        subprocess.Popen(
            [str(worker), str(width)],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            start_new_session=True,
        ) as proc,
    ):

        def send(values):
            proc.stdin.write(pack(*(v if v is not None else math.nan for v in values)))

        try:
            yield send, stats
            proc.stdin.close()
            proc.stdin = None
            out, _ = proc.communicate(timeout=15)
            if proc.returncode or len(out.splitlines()) != width:
                raise ValueError("incomplete Rust profile")
            for i, line in enumerate(out.splitlines()):
                n, *values = line.split()
                stats[i] = (int(n), *map(float, values))
        except subprocess.TimeoutExpired as exc:
            raise ValueError("Rust profiler timed out") from exc
        finally:
            if proc.poll() is None:
                proc.kill()


def column(name, counts, stats):
    kinds = set(counts) - {"missing", "invalid"}
    if "number" in kinds:
        kinds.discard("integer")
    kind = "empty" if not kinds else next(iter(kinds)) if len(kinds) == 1 else "mixed"
    info = {"name": name, "type": kind, "missing": counts["missing"], "invalid": counts["invalid"]}
    n, low, high, mean, m2 = stats
    if n:
        if not all(map(math.isfinite, (mean, m2))):
            raise ValueError(f"numeric range too large in {name}")
        info.update(numeric=n, min=low, max=high, mean=mean, stddev=math.sqrt(max(0, m2 / n)))
    return info


def scan(ref, table=None, sheet=None, *, validate=False, rust=False):
    with data_store.read(ref, table, sheet) as source:
        counts = [Counter() for _ in source.names]
        duplicates = 0
        with (
            kernel(len(counts), rust) as (add, stats),
            data_store.unique_rows() if validate else nullcontext() as unique,
        ):
            for row, raw in source:
                if unique and not unique(raw):
                    duplicates += 1
                values = []
                for c, v in zip(counts, row, strict=True):
                    kind, x = classify(v)
                    c[kind] += 1
                    values.append(x)
                add(values)
        columns = [column(*args) for args in zip(source.names, counts, stats, strict=True)]
        report = {
            "sha256": source.digest,
            "rows": source.count,
            "bytes": source.size,
            "columns": columns,
        }
        if validate:
            issues = []
            if duplicates:
                issues.append(f"{duplicates} duplicate rows")
            for c in columns:
                for key in ("missing", "invalid"):
                    if c[key]:
                        issues.append(f"{c['name']} · {c[key]} {key}")
                if c["type"] == "mixed":
                    issues.append(f"{c['name']} · mixed types")
            report.update(duplicates=duplicates, issues=issues, valid=not issues)
        return report


def diff(left, right):
    a, b = ({c["name"]: c for c in r["columns"]} for r in (left, right))
    changed = {}
    for key in sorted(a.keys() & b.keys()):
        changes = {
            field: [a[key].get(field), b[key].get(field)]
            for field in ("type", "missing", "invalid", "numeric", "min", "max", "mean", "stddev")
            if a[key].get(field) != b[key].get(field)
        }
        if changes:
            changed[key] = changes
    return {
        "same": left["sha256"] == right["sha256"],
        "sha256": [left["sha256"], right["sha256"]],
        "rows": [left["rows"], right["rows"]],
        "added": sorted(b.keys() - a.keys()),
        "removed": sorted(a.keys() - b.keys()),
        "changed": changed,
    }
