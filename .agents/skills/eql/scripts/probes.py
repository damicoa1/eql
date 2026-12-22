"""Select one informative measurement from the predictions of competing exact fits."""

import argparse
import json
from collections import Counter
from pathlib import Path

import experiments as ex
import genetics


def search(rows):
    # The optimizer receives observations only. Never expose a simulator or blind labels.
    spec = {"task": "fit", "variables": "x", "population": 36, "seed": 1, "data": {"train": rows}}
    cache, parents, exact = set(), [], []
    for n in range(31):
        generation = genetics.generation(spec, n, parents, None, cache)
        parents = generation["pool"]
        # The survivor pool collapses identical training behavior. Recover alternatives
        # from the full history BEFORE asking which unobserved point separates them.
        exact.extend(t for t in generation["trials"] if t.get("fitness") == 0)
    return [t["program"] for t in sorted(exact, key=genetics.fitness_order)], len(cache) - 1


def plan(programs, inputs):
    """One vote per distinct prediction vector. Minimize worst-case survivors."""
    groups = {}
    for program in programs:
        ex.spans(program, "x")
        try:
            vector = tuple(ex.scalar(program, x) for x in inputs)
        except OverflowError:
            continue
        groups.setdefault(vector, program)
    if not groups or not inputs:
        return None

    def objective(i):
        counts = Counter(vector[i] for vector in groups)
        return max(counts.values()), sum(v * v for v in counts.values()), abs(inputs[i]), inputs[i]

    i = min(range(len(inputs)), key=objective)
    predictions = [
        {"program": program, "formula": ex.formula(program, "x"), "prediction": vector[i]}
        for vector, program in groups.items()
    ]
    return {"input": inputs[i] if len(groups) > 1 else None, "predictions": predictions}


def select(plan, observation):
    if not plan:
        return None
    choices = [
        r["program"]
        for r in plan["predictions"]
        if plan["input"] is None or r["prediction"] == observation
    ]
    return choices[0] if choices else None


def advise(data, reading=None):
    if not isinstance(data, dict) or set(data) != {"observations", "candidates"}:
        raise ValueError("expected observations and candidates")
    rows = data["observations"]
    inputs = data["candidates"]
    if not isinstance(inputs, list) or len(inputs) > 64:
        raise ValueError("choose 1–64 possible inputs")
    ex.validate_dataset({"train": rows, "test": [[x, 0] for x in inputs]})
    programs, trials = search(rows)
    selection = plan(programs, inputs)
    result = {"fits": len(programs), "trials": trials, "plan": selection}
    if reading is not None:
        x, y = reading
        if not selection or selection["input"] is None or selection["input"] != x:
            raise ValueError(
                "provide the suggested input and its observed value with --reading X Y"
            )
        if abs(y) > ex.BOUND:
            raise ValueError("measurement exceeds the arithmetic bound")
        result["reading"] = [x, y]
        result["survivors"] = [
            p["formula"] for p in selection["predictions"] if p["prediction"] == y
        ]
    return result


def render(result):
    lines = [f"{result['fits']} exact fits · {result['trials']} candidate trials plus baseline"]
    selection = result["plan"]
    if not selection:
        return lines[0] + "\nNo exact fit with valid predictions across these inputs."
    if selection["input"] is None:
        return lines[0] + "\nAll evaluable exact fits agree on these inputs. Try other inputs."
    x = selection["input"]
    predictions = selection["predictions"]
    lines.append(f"Measure x = {x} · {len(predictions)} distinct prediction patterns")
    counts = Counter(p["prediction"] for p in predictions)
    lines.extend(["", "  Predicted y    Patterns left    Example rule"])
    for value in sorted(counts)[:12]:
        rule = next(p["formula"] for p in predictions if p["prediction"] == value)
        if len(rule) > 42:
            rule = "Long expression · see --json"
        lines.append(f"  {value:>11}    {counts[value]:>13}    {rule}")
    if len(counts) > 12:
        lines.append("Use --json to inspect every pattern.")
    lines.append("")
    if "reading" in result:
        lines.append(f"Observed {result['reading'][1]} at x = {x}")
        choices = result["survivors"]
        if choices:
            lines.append(
                f"{len(choices)} matching {'pattern' if len(choices) == 1 else 'patterns'} · representative rule {choices[0]}"
            )
        else:
            lines.append("All tested patterns failed. Check the measurement or expand the search.")
    else:
        lines.append(f"Supply --reading {x} Y to test the competing predictions.")
    lines.append("These formulas fit finite observations. Other rules may also fit.")
    return "\n".join(lines)


def main(argv):
    parser = argparse.ArgumentParser(prog="eql probe", description=__doc__)
    parser.add_argument(
        "data", type=Path, help="JSON with observations as [x, y] pairs and candidates as integers"
    )
    parser.add_argument(
        "--reading",
        type=int,
        nargs=2,
        metavar=("X", "Y"),
        help="reveal a measurement after selecting the input",
    )
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    if not args.data.is_file() or args.data.stat().st_size > 65536:
        raise ValueError("provide a JSON file of at most 64 KiB")
    result = advise(json.loads(args.data.read_text(encoding="utf-8")), args.reading)
    print(json.dumps(result, indent=2) if args.json else render(result))
