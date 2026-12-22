"""Training-only screening and fixed numerical checks for dataset exploration."""

import hashlib
import heapq
import math
import statistics

import data_profile
import data_store
import noisy

SAMPLE = 4096
MAX_COLUMNS = 12
MIN_TRAIN = 6
SKIP = {"id", "index", "rownames", "rowid", "row_id"}


def sample(args):
    """Keep the lowest position hashes, independent of any measurement or label."""
    pools = {"all": [], "train": [], "test": []}
    with data_store.read(args.source, args.table, args.sheet) as reader:
        split = reader.names.index("split") if "split" in reader.names else None
        names = (
            args.columns.split(",") if args.columns else [k for k in reader.names if k != "split"]
        )
        if (
            not 1 <= len(names) <= MAX_COLUMNS
            or len(names) != len(set(names))
            or any(k not in reader.names or k == "split" for k in names)
        ):
            raise ValueError(
                f"select 1–{MAX_COLUMNS} distinct columns with --columns x,y (exclude split)"
            )
        if args.output is not None and args.output not in names:
            raise ValueError("--output must be a selected column")
        indices = [reader.names.index(k) for k in names]
        for row, _ in reader:
            group = "all" if split is None else str(row[split]).strip().lower()
            if split is not None and group not in ("train", "test"):
                raise ValueError(f"row {reader.count} · split must be train or test")
            size = {"all": SAMPLE, "train": 3 * SAMPLE // 4, "test": SAMPLE // 4}[group]
            pool = pools[group]
            rank = -int.from_bytes(hashlib.sha256(str(reader.count).encode()).digest(), "big")
            if len(pool) == size and rank <= pool[0][0]:
                continue
            values = []
            for index in indices:
                _, value = data_profile.classify(row[index])
                if value is not None and abs(value) > 1e40:
                    value = None
                values.append(value)
            entry = (rank, reader.count, values)
            if len(pool) < size:
                heapq.heappush(pool, entry)
            else:
                heapq.heapreplace(pool, entry)
        origin = {
            "sha256": reader.digest,
            "rows": reader.count,
            "dataset": "local",
            "split": "provided" if split is not None else "ordered",
        }
        if reader.registry:
            origin["dataset"] = f"@{reader.registry['name']}:{reader.registry['version']}"

    def ordered(key):
        return [[i, values] for _, i, values in sorted(pools[key], key=lambda r: r[1])]

    if split is None:
        rows = ordered("all")
        cut = max(args.min_test, len(rows) // 5)
        train, test = rows[:-cut], rows[-cut:]
    else:
        train, test = ordered("train"), ordered("test")
    if len(train) < MIN_TRAIN or len(test) < args.min_test:
        raise ValueError(f"need at least {MIN_TRAIN} training and {args.min_test} test rows")
    return {
        "origin": origin,
        "names": names,
        "train": train,
        "test": test,
        "output": args.output,
        "budget": args.budget,
        "min_gain": args.min_gain,
        "min_test": args.min_test,
    }


def fences(rows, index):
    pairs = [(i, v[index]) for i, v in rows if v[index] is not None]
    result = {"usable": len(pairs), "excluded": len(rows) - len(pairs)}
    if len(pairs) < MIN_TRAIN:
        return result
    values = [v for _, v in pairs]
    low, median, high = statistics.quantiles(values, n=4, method="inclusive")
    width = 1.5 * (high - low)
    bounds = [low - width, high + width]
    flagged = [i for i, x in pairs if not bounds[0] <= x <= bounds[1]]
    result.update(median=median, bounds=bounds, flags=len(flagged), examples=flagged[:5])
    return result


def compete(train, x, y):
    pairs = [(v[x], v[y]) for _, v in train if v[x] is not None and v[y] is not None]
    if len(pairs) < MIN_TRAIN or len({a for a, _ in pairs}) < 4:
        return None
    xs, ys = zip(*pairs, strict=True)
    if min(ys) == max(ys):
        return None
    # Center and scale x for a well-conditioned QR solve. Only training values enter the fit.
    center = statistics.fmean(xs)
    scale = max(abs(v - center) for v in xs)
    z = [(v - center) / scale for v in xs]
    features = {"1": [1.0] * len(z), "z": z, "z²": [v * v for v in z]}
    mean = statistics.fmean(ys)
    base = math.hypot(*(v - mean for v in ys)) * math.sqrt(len(ys)) / (len(ys) - 1)
    if base == 0:
        return None
    fits = {}
    for degree in (1, 2):
        fit = noisy.fit(features, ys, list(features)[: degree + 1])
        if fit:
            fits[degree] = fit
    if not fits:
        return None
    # Prefer the line unless curvature buys at least 5% lower leave-one-out RMSE.
    degree = 1 if 1 in fits else 2
    if (
        2 in fits
        and fits[2]["loo_rmse"] < 0.95 * fits[degree]["loo_rmse"]
        and fits[degree]["loo_rmse"] > base * 1e-12
    ):
        degree = 2
    winner = fits[degree]
    return {
        "x": x,
        "y": y,
        "n": len(xs),
        "center": center,
        "scale": scale,
        "baseline": mean,
        "coefficients": list(winner["model"].values()),
        "degree": degree,
        "loo_rmse": winner["loo_rmse"],
        "baseline_loo_rmse": base,
        "alternatives": {str(d): fit["loo_rmse"] for d, fit in fits.items()},
        "gain": 1 - winner["loo_rmse"] / base,
    }


def plan(data):
    names = data["names"]
    stats = [fences(data["train"], i) for i in range(len(names))]
    usable = [i for i, s in enumerate(stats) if "bounds" in s]
    if not usable:
        raise ValueError("no column has six usable numeric training values")
    target = names.index(data["output"]) if data["output"] is not None else None
    if target is not None and target not in usable:
        raise ValueError("--output needs six usable numeric training values")
    if target is None and all(names[i].lower() in SKIP for i in usable):
        raise ValueError("only identifier columns have usable numeric data")
    fits = []
    for x in usable:
        if names[x].lower() in SKIP:
            continue
        for y in usable:
            if (target is None and (y <= x or names[y].lower() in SKIP)) or (
                target is not None and (y != target or x == target)
            ):
                continue
            candidate = compete(data["train"], x, y)
            if candidate:
                fits.append(candidate)
    fits.sort(key=lambda f: -f["gain"])
    selected = [f for f in fits if f["gain"] >= data["min_gain"]][: data["budget"]]
    # A separate question tests recurrence of unusual values outside fixed training fences.
    anomaly = [
        i for i in usable if (target is None or target == i) and names[i].lower() not in SKIP
    ]
    anomaly.sort(key=lambda i: -stats[i]["flags"] / stats[i]["usable"])
    return {
        "stats": stats,
        "screened": len(fits),
        "models": selected,
        "anomalies": anomaly[: data["budget"] - len(selected)],
    }


def equation(model, name):
    a, b, *c = model["coefficients"]
    scale, center = model["scale"], model["center"]
    # Show coefficients in the input units when expansion is well conditioned.
    if abs(center / scale) < 10 and 1e-60 < scale < 1e60:
        quadratic = c[0] / scale**2 if c else 0
        slope = b / scale - 2 * center * quadratic
        offset = a - center * (slope + center * quadratic)
        return f"{offset:.8g} {slope:+.8g} {name}" + (f" {quadratic:+.8g} {name}²" if c else "")
    return (
        f"{a:.8g} {b:+.8g} z"
        + (f" {c[0]:+.8g} z²" if c else "")
        + f", z = ({name} − {center:.8g}) / {scale:.8g}"
    )


def predictive(data, model):
    x, y = model["x"], model["y"]
    names = data["names"]
    train = {(v[x], v[y]) for _, v in data["train"]}
    pairs = [(v[x], v[y]) for _, v in data["test"] if v[x] is not None and v[y] is not None]
    unique = list(dict.fromkeys(p for p in pairs if p not in train))
    n = len(unique)
    result = {
        "kind": "prediction",
        "model": model,
        "n": n,
        "duplicates": len(pairs) - n,
        "claim": f"{names[x]} predicts {names[y]} with at least {100 * data['min_gain']:.4g}% lower test RMSE than the training mean.",
        "method": f"Predicted {names[y]} = {equation(model, names[x])}. Frozen by training leave-one-out error. Exact repeated pairs excluded from testing.",
    }
    if n < data["min_test"]:
        return dict(
            result,
            effect="inconclusive",
            finding=f"Only {n} distinct usable test pairs after excluding repeated measurements.",
        )
    errors = []
    for a, b in unique:
        z = (a - model["center"]) / model["scale"]
        if abs(z) > 1e145:
            return dict(result, effect="inconclusive", finding="Numerical range exceeded.")
        prediction = sum(c * z**i for i, c in enumerate(model["coefficients"]))
        errors.append(prediction - b)
    rmse = math.hypot(*errors) / math.sqrt(n)
    baseline = math.hypot(*(b - model["baseline"] for _, b in unique)) / math.sqrt(n)
    if not all(map(math.isfinite, (rmse, baseline))):
        return dict(result, effect="inconclusive", finding="Numerical range exceeded.")
    gain = 1 - rmse / baseline if baseline else None
    if gain is None or not math.isfinite(gain):
        return dict(
            result, effect="inconclusive", finding="No finite relative gain against the baseline."
        )
    effect = "supports" if gain >= data["min_gain"] else "challenges"
    return dict(
        result,
        effect=effect,
        rmse=rmse,
        baseline_rmse=baseline,
        gain=gain,
        finding=f"{n} distinct test pairs · RMSE {rmse:.6g} versus {baseline:.6g} for the training mean · gain {gain:.1%}.",
    )


def anomaly_check(data, i, stats):
    name = data["names"][i]
    low, high = stats["bounds"]
    pairs = [(r, v[i]) for r, v in data["test"] if v[i] is not None]
    flagged = [r for r, v in pairs if not low <= v <= high]
    effect = (
        "inconclusive" if len(pairs) < data["min_test"] else "supports" if flagged else "challenges"
    )
    return {
        "kind": "anomaly",
        "column": name,
        "n": len(pairs),
        "flags": len(flagged),
        "examples": flagged[:5],
        "claim": f"At least one withheld observation for {name} falls outside the training fences.",
        "method": f"Training quartiles extended by 1.5 IQR · {low:.6g} to {high:.6g}. Check flagged rows for context.",
        "effect": effect,
        "finding": f"{len(flagged)}/{len(pairs)} usable test values flagged. Training flags {stats['flags']}/{stats['usable']}.",
    }


def evaluate(data):
    frozen = plan(data)
    checks = [predictive(data, model) for model in frozen["models"]]
    checks.extend(anomaly_check(data, i, frozen["stats"][i]) for i in frozen["anomalies"])
    return {
        "origin": data["origin"],
        "train": len(data["train"]),
        "test": len(data["test"]),
        "budget": data["budget"],
        "min_gain": data["min_gain"],
        "min_test": data["min_test"],
        "columns": dict(zip(data["names"], frozen["stats"], strict=True)),
        "screened": frozen["screened"],
        "checks": checks,
    }
