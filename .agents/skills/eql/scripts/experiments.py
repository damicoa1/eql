"""A small integer expression language and two fixed, independently checkable objectives."""

import json
import operator
from functools import lru_cache
from itertools import combinations, product
from math import comb
from pathlib import Path

VARIABLES = "xyzwv"
CONSTANTS = tuple(str(n) for n in range(-5, 6))
BINARY = {"+": operator.add, "-": operator.sub, "*": operator.mul}
UNARY = {"abs": abs, "mod3": lambda value: value % 3}
MAX_LENGTH = 31
BOUND = 10**9


def spans(program, variables):
    """Validate postfix tokens and locate every subtree for genetic operators."""
    if not isinstance(program, str) or len(program) > 155:
        raise ValueError("expected a short expression")
    tokens = program.split()
    if not 1 <= len(tokens) <= MAX_LENGTH:
        raise ValueError("expected 1–31 tokens")
    stack, parts = [], []
    for i, token in enumerate(tokens):
        if token in CONSTANTS or (len(token) == 1 and token in variables):
            stack.append(i)
        elif token in UNARY and stack:
            pass
        elif token in BINARY and len(stack) >= 2:
            stack.pop()
        else:
            raise ValueError("invalid token or missing operand")
        parts.append((stack[-1], i + 1))
    if len(stack) != 1:
        raise ValueError("expression must produce one value")
    return parts


def formula(program, variables):
    spans(program, variables)
    stack = []
    for token in program.split():
        if token in BINARY:
            b, a = stack.pop(), stack.pop()
            stack.append(f"({a} {token} {b})")
        elif token in UNARY:
            stack.append(f"{token}({stack.pop()})")
        else:
            stack.append(token)
    return stack[0]


def values(program, variables, inputs):
    """Evaluate data tokens only. Python source and function names are never accepted."""
    spans(program, variables)
    columns = dict(zip(variables, zip(*inputs), strict=True))
    stack = []
    for token in program.split():
        if token in BINARY:
            b, a = stack.pop(), stack.pop()
            op = BINARY[token]
            column = [op(x, y) for x, y in zip(a, b, strict=True)]
            if max(column) > BOUND or min(column) < -BOUND:
                raise OverflowError("candidate exceeded arithmetic bound")
        elif token in UNARY:
            column = [UNARY[token](x) for x in stack.pop()]
        elif token in columns:
            column = columns[token]
        else:
            column = [int(token)] * len(inputs)
        stack.append(column)
    return list(stack[0])


def dataset(path):
    path = Path(path)
    if not path.is_file() or path.stat().st_size > 65536:
        raise ValueError("provide a JSON file of at most 64 KiB")
    return validate_dataset(json.loads(path.read_text(encoding="utf-8")))


def validate_dataset(data):
    if not isinstance(data, dict) or set(data) != {"train", "test"}:
        raise ValueError("expected train and test arrays of [x, y] pairs")
    seen = set()
    for split in ("train", "test"):
        rows = data[split]
        if not isinstance(rows, list) or not 1 <= len(rows) <= 256:
            raise ValueError(f"{split} must contain 1–256 examples")
        for pair in rows:
            if (
                not isinstance(pair, list)
                or len(pair) != 2
                or any(type(n) is not int for n in pair)
            ):
                raise ValueError("expected [x, y] integer pairs")
            x, y = pair
            if abs(x) > 10000 or abs(y) > BOUND or x in seen:
                raise ValueError("use distinct inputs across both splits, |x| ≤ 10000, |y| ≤ 10⁹")
            seen.add(x)
    return data


@lru_cache(maxsize=3)
def grid(dimension):
    if dimension not in (3, 4, 5):
        raise ValueError("unsupported grid")
    points = tuple(product(range(3), repeat=dimension))
    ids = {p: i for i, p in enumerate(points)}
    # For every pair, mark the third point that would complete a line.
    blocked = [
        [1 << ids[tuple((-x - y) % 3 for x, y in zip(p, q))] for p in points] for q in points
    ]
    return points, blocked


def construct(program, dimension):
    points, blocked = grid(dimension)
    priorities = values(program, VARIABLES[:dimension], points)
    chosen, mask = [], 0
    for i in sorted(range(len(points)), key=priorities.__getitem__, reverse=True):
        if not mask & (1 << i):
            for j in chosen:
                mask |= blocked[i][j]
            chosen.append(i)
    return sorted(chosen)


def evaluate(program, spec):
    if spec["task"] == "cap-set":
        witness = construct(program, spec["dimension"])
        return len(witness), tuple(witness)
    rows = spec["data"]["train"]
    predictions = values(program, "x", [(x,) for x, _ in rows])
    error = sum(abs(y - pred) for (_, y), pred in zip(rows, predictions, strict=True))
    return -error, tuple(predictions)


def check_cap(witness, dimension):
    if any(
        len(p) != dimension or any(type(x) is not int or x not in (0, 1, 2) for x in p)
        for p in witness
    ):
        raise ValueError("out-of-domain point")
    if len(set(map(tuple, witness))) != len(witness):
        raise ValueError("duplicate point")
    for triple in combinations(witness, 3):
        if all(len(set(axis)) != 2 for axis in zip(*triple)):
            raise ValueError("line found in witness")
    return comb(len(witness), 3)


def scalar(program, x):
    """Independent scalar evaluator for a formula selected using vector operations."""
    tokens = program.split()

    def read():
        op = tokens.pop()
        if op in BINARY:
            right, left = read(), read()
            result = left + right if op == "+" else left - right if op == "-" else left * right
        elif op == "mod3":
            result = read() % 3
        elif op == "abs":
            result = abs(read())
        else:
            result = x if op == "x" else int(op)
        if abs(result) > BOUND:
            raise OverflowError
        return result

    return read()


def certificate(best, spec):
    program = best["program"]
    if spec["task"] == "cap-set":
        n = spec["dimension"]
        points, _ = grid(n)
        witness = [list(points[i]) for i in construct(program, n)]
        if len(witness) != best["fitness"]:
            raise ValueError("winner score mismatch")
        return {"triples_checked": check_cap(witness, n), "points": witness}
    spans(program, "x")

    def loss(rows):
        return sum(abs(scalar(program, x) - y) for x, y in rows)

    if loss(spec["data"]["train"]) != -best["fitness"]:
        raise ValueError("winner score mismatch")
    try:
        error = loss(spec["data"]["test"])
    except OverflowError:
        error = None
    return {"test_error": error, "test_count": len(spec["data"]["test"])}
