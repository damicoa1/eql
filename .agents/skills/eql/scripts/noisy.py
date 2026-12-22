"""Sparse least-squares fits for recorded readings with a declared absolute error limit."""

import itertools
import math

import scientist

MIN_READINGS = 6


def dot(a, b):
    return math.fsum(x * y for x, y in zip(a, b, strict=True))


def fit(columns, values, terms):
    """Small QR solve with reorthogonalization. Reject unstable or indispensable rows."""
    q = []
    r = [[0.0] * len(terms) for _ in terms]
    for j, name in enumerate(terms):
        v = columns[name]
        scale = math.hypot(*v)
        for _ in range(2):
            for i, basis in enumerate(q):
                projection = dot(basis, v)
                r[i][j] += projection
                v = [x - projection * b for x, b in zip(v, basis, strict=True)]
        norm = math.hypot(*v)
        if norm <= 1e-9 * scale:
            return None
        r[j][j] = norm
        q.append([x / norm for x in v])

    coefficients = [0.0] * len(terms)
    for i in reversed(range(len(terms))):
        c = (dot(q[i], values) - dot(r[i], coefficients)) / r[i][i]
        if not math.isfinite(c) or abs(c) > 1e6:
            return None
        coefficients[i] = c

    # The diagonal of QQ' gives leverage. PRESS predicts each observation as if
    # omitted, without running a separate QR decomposition for each deletion.
    residuals, deleted = [], []
    for i, y in enumerate(values):
        remaining = 1 - math.fsum(basis[i] ** 2 for basis in q)
        if remaining <= 1e-9:
            return None
        error = y - dot(coefficients, (columns[k][i] for k in terms))
        residuals.append(error)
        deleted.append(error / remaining)
    return {
        "model": dict(zip(terms, coefficients, strict=True)),
        "rmse": math.sqrt(dot(residuals, residuals) / len(values)),
        "loo_rmse": math.sqrt(dot(deleted, deleted) / len(values)),
        "loo_max_error": max(map(abs, deleted)),
    }


def candidates(names, rows, tolerance):
    """All equally sparse structures passing the leave-one-out gate."""
    if len(rows) < 2:
        return []
    features = [scientist.features(names, row["input"]) for row in rows]
    columns = {k: [f[k] for f in features] for k in features[0] if all(k in f for f in features)}
    values = [row["value"] for row in rows]
    for size in range(1, min(scientist.MAX_TERMS, len(rows) - 1) + 1):
        fits = []
        for terms in itertools.combinations(columns, size):
            result = fit(columns, values, terms)
            if result and result["loo_max_error"] <= tolerance:
                fits.append(result)
        if fits:
            return sorted(fits, key=lambda f: f["loo_rmse"])
    return []


def choose(names, points, rows, models, tolerance):
    """Prefer inputs that separate predictions beyond the error bands."""
    used = {tuple(row["input"]) for row in rows}
    spans = [max(col) - min(col) or 1 for col in zip(*points, strict=True)]

    def score(point):
        distance = min(
            (
                sum(((x - y) / s) ** 2 for x, y, s in zip(point, p, spans, strict=True))
                for p in used
            ),
            default=0,
        )
        features = scientist.features(names, point)
        predictions = [scientist.evaluate(model, features) for model in models]
        valid = [p for p in predictions if p is not None]
        spread = max(valid) - min(valid) if valid else 0
        return max(0, spread - 2 * tolerance), distance

    point = max((p for p in points if p not in used), key=score)
    if not rows:
        reason = "Establish a first reading."
    elif score(point)[0]:
        reason = f"Separate {len(models)} fits where their predictions differ most."
    else:
        reason = "Extend coverage with a distant training input."
    return {"input": list(point), "reason": reason, "models_before": len(models)}


def decision(names, points, rows, limit, tolerance):
    fits = candidates(names, rows, tolerance)
    models = [f["model"] for f in fits]
    if len(rows) >= MIN_READINGS and len(fits) == 1:
        diagnostics = {k: v for k, v in fits[0].items() if k != "model"}
        return {"freeze": models[0], "fit": diagnostics}
    if len(rows) >= min(limit, len(points)):
        if len(rows) < MIN_READINGS:
            reason = f"Noisy fitting requires at least {MIN_READINGS} training readings."
        elif not fits:
            reason = "No stable equation passed the leave-one-out error limit."
        else:
            reason = f"{len(fits)} equally sparse equations passed the error limit."
        return {"stop": reason, "alternatives": models[:5]}
    return {"measure": choose(names, points, rows, models, tolerance)}
