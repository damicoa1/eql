"""Project numeric inputs into a blinded, reproducible experiment."""

import hashlib
import heapq
import re
from pathlib import Path

import data_profile
import data_sources
import data_store


def selected(args):
    return any(getattr(args, k, None) is not None for k in ("table", "sheet", "inputs", "output"))


def legacy(args):
    """Keep the original JSON contracts and limits for pre-split notebooks."""
    path = Path(args.data)
    if (
        selected(args)
        or str(path).startswith("@")
        or not path.is_file()
        or path.suffix.lower() in data_sources.FORMATS - {".json"}
    ):
        return False
    return isinstance(data_sources.json_document(path), dict)


def projection(names, args, integer):
    available = [k for k in names if k != "split"]
    if len(available) < 2:
        raise ValueError("provide at least one input and an output column")
    output = getattr(args, "output", None) or available[-1]
    inputs = getattr(args, "inputs", None) or [k for k in available if k != output]
    if not 1 <= len(inputs) <= (1 if integer else 2):
        count = "one input" if integer else "one or two inputs"
        raise ValueError(f"select {count} with --inputs and the target with --output")
    fields = [*inputs, output]
    if len(set(fields)) != len(fields) or any(k not in available for k in fields):
        raise ValueError("choose distinct, existing --inputs and --output columns other than split")
    return fields, [names.index(k) for k in fields]


def numeric(value, column, index, limit, integer):
    kind, x = data_profile.classify(value)
    if x is None or abs(x) > limit or (integer and kind != "integer"):
        expected = "integer" if integer else "number"
        raise ValueError(
            f"row {index}, column {column} · expected a finite {expected} of magnitude ≤ {limit}"
        )
    if x == 0:
        x = 0.0  # identical ranking and duplicate detection for either signed zero
    return int(x) if integer else x


def retain(pool, limit, rank, index, row):
    # A bounded max heap. Rank depends only on controls, never the target or row order.
    item = (-rank, index, row)
    if len(pool) < limit:
        heapq.heappush(pool, item)
    elif rank < -pool[0][0]:
        heapq.heapreplace(pool, item)


def extract(args, *, integer=False):
    train_limit, test_limit = (256, 256) if integer else (128, 16)
    train, test = [], []
    counts = {"train": 0, "test": 0}
    with (
        data_store.read(
            args.data, getattr(args, "table", None), getattr(args, "sheet", None)
        ) as reader,
        data_store.unique_rows() as unique,
    ):
        fields, indices = projection(reader.names, args, integer)
        split = reader.names.index("split") if "split" in reader.names else None
        limits = [10000 if integer else 1000] * (len(fields) - 1) + [10**9 if integer else 10**6]
        for raw, _ in reader:
            i = reader.count
            row = [
                numeric(raw[j], name, i, bound, integer)
                for name, j, bound in zip(fields, indices, limits, strict=True)
            ]
            controls = data_store.encode(row[:-1])
            if not unique(controls):
                raise ValueError(f"row {i} · duplicate input across training or test data")
            rank = int.from_bytes(hashlib.sha256(controls).digest(), "big")
            if split is None:
                retain(train, train_limit + test_limit, rank, i, row)
                continue
            group = str(raw[split]).strip().lower()
            if group not in counts:
                raise ValueError(f"row {i} · split must be train or test")
            counts[group] += 1
            if group == "train":
                retain(train, train_limit, rank, i, row)
            else:
                retain(test, test_limit, rank, i, row)

    if split is None:
        # Split by control hash, then restore source order for the active learner.
        n = min(test_limit, max(1, reader.count // 5))
        ranked = sorted(train, reverse=True)
        test, train = ranked[:n], ranked[n : n + train_limit]
        counts = {"train": reader.count - n, "test": n}

    result = {}
    chosen = {}
    for key, pool in (("train", train), ("test", test)):
        pool.sort(key=lambda v: v[1])
        chosen[key] = [i for _, i, _ in pool]
        result[key] = [row for _, _, row in pool]
    if not integer:
        # Keep original labels for the audit, with algebra-safe aliases where necessary.
        labels = (
            fields
            if all(re.fullmatch("[A-Za-z][A-Za-z0-9_]{0,15}", k) for k in fields)
            else ["x", "v"][: len(fields) - 1] + ["y"]
        )
        result.update(controls=labels[:-1], output=labels[-1])
    origin = {
        "sha256": reader.digest,
        "rows": reader.count,
        "source_counts": counts,
        "selected_rows": chosen,
        "inputs": fields[:-1],
        "output": fields[-1],
        "split": "provided" if split is not None else "control-hash-v1",
    }
    if reader.registry:
        origin["dataset"] = f"@{reader.registry['name']}:{reader.registry['version']}"
        # Keep private repository names and paths out of shareable reports.
        pinned = re.match(
            r"https://github\.com/[^/]+/[^/]+/blob/([a-f0-9]{40})/", reader.registry["source"]
        )
        if pinned:
            origin["github_commit"] = pinned[1]
    return result, origin


def description(origin):
    chosen = origin["selected_rows"]
    lines = [
        f"Dataset · {origin.get('dataset', 'local')} · SHA-256 `{origin['sha256']}`",
        "",
    ]
    if "github_commit" in origin:
        lines.extend([f"GitHub commit · `{origin['github_commit']}`", ""])
    return lines + [
        f"Selected {len(chosen['train'])} training candidates and {len(chosen['test'])} checks from {origin['rows']} rows · split {origin['split']}",
        "",
    ]
