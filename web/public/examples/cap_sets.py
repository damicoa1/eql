"""Reproduce a finite cap-set benchmark with only Python's standard library."""

import json
from itertools import combinations, product
from math import comb

POINTS = tuple(product(range(3), repeat=3))


def greedy(order):
    """Accept a point unless an earlier pair already forbids it."""
    chosen, forbidden = [], set()
    for p in order:
        if p not in forbidden:
            for q in chosen:
                forbidden.add(tuple((-x - y) % 3 for x, y in zip(p, q)))
            chosen.append(p)
    return chosen


def improve():
    """Keep the best ordering after moving each possible point to the front."""
    order = list(POINTS)
    best = greedy(order)
    scores = [len(best)]
    for p in POINTS[1:]:
        candidate = [p] + [q for q in order if q != p]
        trial = greedy(candidate)
        if len(trial) > len(best):
            best, order = trial, candidate
        scores.append(len(trial))
    return sorted(best), scores


def line(a, b, c):
    # In each coordinate a line has either one or three different values.
    return all(len(set(axis)) != 2 for axis in zip(a, b, c))


def validate(points):
    if len(set(points)) != len(points) or not set(points).issubset(POINTS):
        raise ValueError("duplicate or out-of-domain point")
    for triple in combinations(points, 3):
        if line(*triple):
            raise ValueError(f"line found at {triple}")
    return comb(len(points), 3)


def find_cap(size):
    """Search every possible increasing index sequence with only sound pruning."""
    blocks = [[0] * len(POINTS) for _ in POINTS]
    for i, j, k in combinations(range(len(POINTS)), 3):
        if line(POINTS[i], POINTS[j], POINTS[k]):
            # Only later indices can be selected after i and j.
            blocks[i][j] |= 1 << k

    nodes = 0

    def visit(chosen, available):
        nonlocal nodes
        nodes += 1
        need = size - len(chosen)
        if not need:
            return [POINTS[i] for i in chosen]
        while available.bit_count() >= need:
            first = available & -available
            available ^= first
            j = first.bit_length() - 1
            rest = available
            for i in chosen:
                rest &= ~blocks[i][j]
            found = visit((*chosen, j), rest)
            if found is not None:
                return found
        return None

    result = visit((), (1 << len(POINTS)) - 1)
    return result, nodes


def experiment():
    baseline = greedy(POINTS)
    validate(baseline)
    witness, scores = improve()
    triples = validate(witness)
    larger, nodes = find_cap(len(witness) + 1)
    return {
        "baseline": baseline,
        "scores": scores,
        "witness": witness,
        "triples": triples,
        "target": len(witness) + 1,
        "larger": larger,
        "nodes": nodes,
    }


if __name__ == "__main__":
    print(json.dumps(experiment(), sort_keys=True))
