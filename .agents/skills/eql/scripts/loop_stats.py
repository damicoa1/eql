"""Finite experiment menu, training-only criticism and one frozen holdout evaluation."""

import itertools
import math
import statistics

import noisy
from exploration_stats import SKIP

MIN_ROWS = 9


def prepare(sample):
    names = sample["names"]
    rows = [values for _, values in sample["train"]]
    numeric = [
        i
        for i, name in enumerate(names)
        if name.lower() not in SKIP and sum(row[i] is not None for row in rows) >= MIN_ROWS
    ]
    target = (
        names.index(sample["output"]) if sample["output"] else (numeric[-1] if numeric else None)
    )
    if target not in numeric:
        raise ValueError("choose a numeric --output with at least nine training values")
    inputs = [
        i for i in numeric if i != target and len({r[i] for r in rows if r[i] is not None}) >= 4
    ]
    if not inputs:
        raise ValueError("choose a numeric predictor with at least four distinct training values")
    # Compare candidates on identical complete cases. Preserve source order for the three blocks.
    train = []
    seen = set()
    for row in rows:
        key = tuple(row[i] for i in [*inputs, target])
        if None not in key and key not in seen:
            train.append(row)
            seen.add(key)
    if len(train) < MIN_ROWS or len({r[target] for r in train}) < 2:
        raise ValueError(
            "need nine distinct complete training rows and a varying target. Narrow --columns"
        )
    return {
        "names": names,
        "train": train,
        "target": target,
        "inputs": inputs,
        "min_gain": sample["min_gain"],
        "min_test": sample["min_test"],
    }


def candidates(spec):
    result = {}
    for i in spec["inputs"]:
        for family in ("linear", "quadratic"):
            result[f"T{len(result) + 1}"] = {"family": family, "inputs": [i]}
    for a, b in itertools.combinations(spec["inputs"], 2):
        result[f"T{len(result) + 1}"] = {"family": "additive", "inputs": [a, b]}
    return result


def label(spec, experiment):
    names = spec["names"]
    fields = " + ".join(names[i] for i in experiment["inputs"])
    return f"{experiment['family']} · {fields} → {names[spec['target']]}"


def features(experiment, row, coords):
    z = [
        (row[i] - center) / scale
        for i, (center, scale) in zip(experiment["inputs"], coords, strict=True)
    ]
    if any(abs(v) > 1e100 for v in z):
        raise ArithmeticError("unstable extrapolation")
    if experiment["family"] == "quadratic":
        z.append(z[0] ** 2)
    return [1.0, *z]


def fit(spec, experiment, train):
    coords = []
    for i in experiment["inputs"]:
        values = [r[i] for r in train]
        center = statistics.fmean(values)
        scale = max(abs(v - center) for v in values)
        if not scale:
            raise ArithmeticError("constant predictor")
        coords.append([center, scale])
    ys = [row[spec["target"]] for row in train]
    scale = max(map(abs, ys)) or 1.0
    design = [features(experiment, row, coords) for row in train]
    columns = dict(enumerate(zip(*design, strict=True)))
    fitted = noisy.fit(columns, [v / scale for v in ys], list(columns))
    if not fitted:
        raise ArithmeticError("singular or unstable fit")
    return {
        "coordinates": coords,
        "coefficients": [scale * v for v in fitted["model"].values()],
        "mean": statistics.fmean(ys),
    }


def errors(spec, experiment, model, rows):
    residuals = []
    baseline = []
    for row in rows:
        y = row[spec["target"]]
        value = noisy.dot(model["coefficients"], features(experiment, row, model["coordinates"]))
        baseline.append(y - model["mean"])
        residuals.append(y - value)
    return residuals, baseline


def score(residuals, baseline):
    rmse = math.hypot(*residuals) / math.sqrt(len(residuals))
    base = math.hypot(*baseline) / math.sqrt(len(baseline))
    gain = 1 - rmse / base if base else None
    if not math.isfinite(rmse) or (gain is not None and not math.isfinite(gain)):
        raise ArithmeticError("unstable error ratio")
    return {"rmse": rmse, "baseline_rmse": base, "gain": gain}


def screen(spec, experiment):
    rows = spec["train"]
    result = {"n": len(rows), "folds": [], "effect": "inconclusive"}
    residuals, baseline = [], []
    try:
        for k in range(3):
            lo, hi = k * len(rows) // 3, (k + 1) * len(rows) // 3
            train, validation = rows[:lo] + rows[hi:], rows[lo:hi]
            model = fit(spec, experiment, train)
            r, b = errors(spec, experiment, model, validation)
            result["folds"].append(score(r, b))
            residuals.extend(r)
            baseline.extend(b)
        result.update(score(residuals, baseline))
        result["model"] = fit(spec, experiment, rows)
    except ArithmeticError as exc:
        result["finding"] = f"Training screen inconclusive · {exc}."
        return result
    if result["gain"] is None:
        result["finding"] = "Training mean has zero validation error."
        return result
    passes = sum(f["gain"] is not None and f["gain"] >= spec["min_gain"] for f in result["folds"])
    qualifies = result["gain"] >= spec["min_gain"] and passes >= 2
    result.update(
        effect="supports" if qualifies else "challenges",
        passes=passes,
        finding=f"Training validation gain {result['gain']:.2%} · {passes}/3 blocks meet the threshold.",
    )
    return result


def winner(rounds):
    eligible = [r for r in rounds if r["result"]["effect"] == "supports"]
    if not eligible:
        return None
    # Prefer fewer terms when the improvement is within one percentage point.
    best = max(r["result"]["gain"] for r in eligible)
    return min(
        (r for r in eligible if r["result"]["gain"] >= best - 0.01),
        key=lambda r: (len(r["result"]["model"]["coefficients"]), -r["result"]["gain"]),
    )


def menu(spec, rounds):
    """Release nonlinear and joint challenges only after testing a constituent predictor."""
    pool = candidates(spec)
    tried = {r["choice"] for r in rounds}
    seen = {i for choice in tried for i in pool[choice]["inputs"]}
    current = winner(rounds)
    last = rounds[-1] if rounds else None
    anchor = current or last
    focus = pool[anchor["choice"]]["inputs"][0] if anchor else None
    preferred = last["direction"] if last else "switch"

    def rank(item):
        code, exp = item
        fields = exp["inputs"]
        family = exp["family"]
        mode = "switch" if family == "linear" else "curve" if family == "quadratic" else "combine"
        # Prior successes first, untried alternatives next, earlier misses last.
        hint = spec.get("training_hints", {}).get(code, {})
        priority = {"supports": -1, "challenges": 1, "inconclusive": 1}.get(hint.get("effect"), 0)
        gain = hint.get("gain") or 0
        return (
            priority,
            -gain,
            mode != preferred,
            focus not in fields,
            family != "linear",
            int(code[1:]),
        )

    offered = [
        (code, e)
        for code, e in pool.items()
        if code not in tried and (e["family"] == "linear" or seen.intersection(e["inputs"]))
    ]
    return dict(sorted(offered, key=rank)[:8])


def direction(result, experiment):
    if result["effect"] == "inconclusive":
        return "switch", "The fit was unstable. Try a different predictor."
    if experiment["family"] == "linear":
        if result["effect"] == "supports":
            return "switch", "Challenge the qualifying line with another predictor."
        return "curve", "The line failed the stability or gain test. Check for curvature."
    if result["effect"] == "supports":
        return "combine", "Check whether an additional predictor improves the leading fit."
    return "switch", "The challenger fell short. Test an alternative input."


def validate(spec, chosen, test):
    experiment = candidates(spec)[chosen["choice"]]
    fields = [*experiment["inputs"], spec["target"]]
    seen = {tuple(row[i] for i in fields) for row in spec["train"]}
    rows = []
    for _, row in test:
        key = tuple(row[i] for i in fields)
        if None not in key and key not in seen:
            rows.append(row)
            seen.add(key)
    result = {
        "choice": chosen["choice"],
        "n": len(rows),
        "excluded": len(test) - len(rows),
        "effect": "inconclusive",
    }
    if len(rows) < spec["min_test"]:
        return dict(result, finding=f"Only {len(rows)} distinct complete withheld rows.")
    try:
        result.update(score(*errors(spec, experiment, chosen["result"]["model"], rows)))
    except ArithmeticError:
        return dict(result, finding="Unstable extrapolation on withheld rows.")
    if result["gain"] is None:
        return dict(result, finding="Training mean has zero withheld error.")
    effect = "supports" if result["gain"] >= spec["min_gain"] else "challenges"
    return dict(
        result,
        effect=effect,
        finding=f"{len(rows)} withheld rows · RMSE {result['rmse']:.6g} versus {result['baseline_rmse']:.6g} · gain {result['gain']:.2%}.",
    )
