"""Exact sparse equation search and experiment selection using only observed rows."""

import itertools
import math
from collections import Counter

TOLERANCE = 1e-7
MAX_TERMS = 3


def features(names, point):
    terms = {"1": 1.0}
    for name, z in zip(names, point, strict=True):
        terms.update(
            {
                name: z,
                f"{name}^2": z * z,
                f"{name}^3": z * z * z,
                f"abs({name})": abs(z),
                f"{name}*abs({name})": z * abs(z),
            }
        )
        if abs(z) >= 1e-4:
            terms[f"sign({name})/{name}^2"] = math.copysign(1 / (z * z), z)
    for i, j in itertools.combinations(range(len(names)), 2):
        terms[f"{names[i]}*{names[j]}"] = point[i] * point[j]
    return terms


def evaluate(model, terms):
    if any(term not in terms for term in model):
        return None
    value = math.fsum(c * terms[term] for term, c in model.items())
    return value if math.isfinite(value) else None


def close(a, b):
    return a is not None and math.isclose(a, b, rel_tol=TOLERANCE, abs_tol=TOLERANCE)


def equation(model, output="a"):
    parts = []
    for term, c in model.items():
        factor = f"{abs(c):.10g}"
        body = factor if term == "1" else term if abs(c) == 1 else f"{factor} {term}"
        sign = ("- " if c < 0 else "+ ") if parts else ("-" if c < 0 else "")
        parts.append(sign + body)
    return f"{output} = " + " ".join(parts)


def solve(rows, terms):
    """Pivot on independent rows, then check the solution against all observations."""
    matrix = [[f[t] for t in terms] + [y] for f, y in rows]
    for i in range(len(terms)):
        pivot = max(range(i, len(matrix)), key=lambda k: abs(matrix[k][i]))
        divisor = matrix[pivot][i]
        if abs(divisor) < 1e-10:
            return None
        matrix[i], matrix[pivot] = matrix[pivot], matrix[i]
        matrix[i] = [z / divisor for z in matrix[i]]
        for j, row in enumerate(matrix):
            if i != j:
                multiple = row[i]
                matrix[j] = [z - multiple * y for z, y in zip(row, matrix[i], strict=True)]
    model = {term: round(matrix[i][-1], 12) for i, term in enumerate(terms)}
    if any(abs(c) < 1e-10 or abs(c) > 1e6 for c in model.values()):
        return None
    return model if all(close(evaluate(model, f), y) for f, y in rows) else None


def hypotheses(names, observations):
    if not observations:
        return []
    rows = [(features(names, row["input"]), row["value"]) for row in observations]
    if all(close(0.0, y) for _, y in rows):
        return [{"1": 0.0}]
    columns = [t for t in rows[0][0] if all(t in f for f, _ in rows)]
    models = []
    for size in range(1, min(MAX_TERMS, len(rows)) + 1):
        for terms in itertools.combinations(columns, size):
            model = solve(rows, terms)
            if model:
                models.append(model)
    return models


def choose(names, candidates, rows, models):
    """Minimize the largest group predicting the same result. Break ties by coverage."""
    used = {tuple(row["input"]) for row in rows}
    available = [p for p in candidates if tuple(p) not in used]
    if not available:
        return None
    spans = [max(col) - min(col) or 1 for col in zip(*candidates, strict=True)]

    def score(point):
        terms = features(names, point)
        predictions = [evaluate(m, terms) for m in models]
        groups = Counter(None if y is None else round(y, 7) for y in predictions)
        distance = min(
            (
                sum(((z - w) / s) ** 2 for z, w, s in zip(point, old, spans, strict=True))
                for old in used
            ),
            default=0,
        )
        return (max(groups.values(), default=0), sum(n * n for n in groups.values()), -distance)

    point = min(available, key=score)
    largest = score(point)[0]
    if not rows:
        reason = "Establish a first reading."
    elif len(models) > 1 and largest < len(models):
        reason = f"Compare {len(models)} equations. Largest group with the same rounded prediction · {largest}."
    else:
        reason = "Sample a distant input to challenge the current fit."
    return {"input": list(point), "reason": reason, "models_before": len(models)}


def decision(names, candidates, rows, limit):
    models = hypotheses(names, rows)
    count = len(rows)
    if count >= MAX_TERMS + 1:
        if len(models) == 1:
            return {"freeze": models[0]}
        if not models:
            return {"stop": "No equation in the three-term search fits all observed readings."}
    if count >= limit or count >= len(candidates):
        return {
            "stop": f"Insufficient evidence after {count} readings. Remaining candidate equations · {len(models)}.",
            "alternatives": models[:5],
        }
    return {"measure": choose(names, candidates, rows, models)}


def forecast(model, x, v, t):
    """Integrate the learned acceleration independently with extrapolated midpoint steps."""

    def integrate(steps):
        q, u = x, v
        dt = t / steps
        for _ in range(steps):
            a = evaluate(model, features(("x", "v"), (q, u)))
            if a is None:
                return None
            mid_v = u + dt * a / 2
            mid_a = evaluate(model, features(("x", "v"), (q + dt * u / 2, mid_v)))
            if mid_a is None:
                return None
            q, u = q + dt * mid_v, u + dt * mid_a
            if max(abs(q), abs(u)) > 1e6:
                return None
        return q, u

    coarse, fine = integrate(256), integrate(512)
    if coarse is None or fine is None:
        return None
    return [(4 * b - a) / 3 for a, b in zip(coarse, fine, strict=True)]


def energy(model, x, v):
    # Unit mass. Integrate the negative of a position-only acceleration.
    potentials = {
        "1": -x,
        "x": -x * x / 2,
        "x^2": -(x**3) / 3,
        "x^3": -(x**4) / 4,
        "abs(x)": -x * abs(x) / 2,
        "x*abs(x)": -(abs(x) ** 3) / 3,
    }
    if x:
        potentials["sign(x)/x^2"] = 1 / abs(x)
    potential = evaluate(model, potentials)
    return None if potential is None else v * v / 2 + potential
