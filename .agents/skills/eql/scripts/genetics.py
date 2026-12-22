"""Seeded program evolution. Parent selection and scoring never see test labels."""

import hashlib
import json
import random

import experiments as ex
import research

VERSION = 1


def tree(rng, variables, depth):
    if depth < 1 or rng.random() < 0.16:
        return [rng.choice(variables) if rng.random() < 0.68 else rng.choice(ex.CONSTANTS)]
    left = tree(rng, variables, depth - 1)
    if rng.random() < 0.22:
        return left + [rng.choice(tuple(ex.UNARY))]
    right = left if rng.random() < 0.16 else tree(rng, variables, depth - 1)
    return left + right + [rng.choice(tuple(ex.BINARY))]


def splice(rng, program, variables, insert=None):
    tokens = program.split()
    first, last = rng.choice(ex.spans(program, variables))
    if insert:
        a, b = rng.choice(ex.spans(insert, variables))
        subtree = insert.split()[a:b]
    else:
        subtree = tree(rng, variables, rng.randint(0, 3))
        if rng.random() < 0.45:
            subtree = tokens[first:last] + subtree + [rng.choice(tuple(ex.BINARY))]
    return " ".join(tokens[:first] + subtree + tokens[last:])


def offspring(rng, parents, variables):
    if not parents or rng.random() < 0.20:
        return " ".join(tree(rng, variables, rng.randint(1, 4))), [], "random"
    # The pool is fitness sorted. A small tournament leaves weaker variants a chance.
    p = parents[min(rng.randrange(len(parents)) for _ in range(2))]
    if len(parents) > 1 and rng.random() < 0.45:
        q = rng.choice([other for other in parents if other != p])
        return splice(rng, p["program"], variables, q["program"]), [p["id"], q["id"]], "crossover"
    return splice(rng, p["program"], variables), [p["id"]], "mutation"


def fitness_order(record):
    return -record["fitness"], len(record["program"].split()), record["id"]


def generation(spec, number, parents, proposal, cache, scorer=None):
    """Create a generation from the previous survivors. Always preserve the incumbent."""
    rng = random.Random(f"{spec['seed']}:{number}")
    variables = spec["variables"]
    count = spec["population"] if number else 1
    trials = []
    duplicates = 0
    for attempt in range(count * 12):
        if len(trials) == count:
            break
        if not number:
            program, ancestry, origin = "0", [], "baseline"
        elif not attempt and proposal and "program" in proposal:
            program, ancestry, origin = proposal["program"], [p["id"] for p in parents[:3]], "model"
        else:
            program, ancestry, origin = offspring(rng, parents, variables)
        if program in cache:
            duplicates += 1
            continue
        if len(program.split()) > ex.MAX_LENGTH:
            continue
        record = {
            "id": number * spec["population"] + len(trials),
            "parents": ancestry,
            "program": program,
            "origin": origin,
        }
        trials.append(record)
        cache.add(program)

    def python_score(program):
        try:
            return ex.evaluate(program, spec)
        except OverflowError:
            return None

    programs = [record["program"] for record in trials]
    results = scorer(programs) if scorer else map(python_score, programs)
    for record, result in zip(trials, results, strict=True):
        if result is None:
            record["rejected"] = "arithmetic bound"
        else:
            score, behavior = result
            record["fitness"] = score
            record["behavior"] = hashlib.sha256(str(behavior).encode()).hexdigest()

    candidates = parents + [r for r in trials if "fitness" in r]
    pool = []
    seen = set()
    for p in sorted(candidates, key=fitness_order):
        if p["behavior"] not in seen:
            pool.append(p)
            seen.add(p["behavior"])
        if len(pool) >= spec["population"]:
            break
    return {"number": number, "trials": trials, "duplicates": duplicates, "pool": pool}


def propose(spec, parents):
    """The model receives only task data, training examples and top parent scores."""
    variables = spec["variables"]
    if spec["task"] == "cap-set":
        objective = (
            "Maximize the number of points selected from {0,1,2}^d. Your expression scores "
            "a point by its coordinates. A greedy pass in descending priority order skips "
            "points forming a line (three points summing to zero mod 3 in every coordinate)."
        )
    else:
        objective = (
            "Fit y=f(x). Maximize negative total absolute error. Sample training pairs: "
            + json.dumps(spec["data"]["train"][:24])
        )

    # Choose a typed template rather than asking a model to balance a stack.
    # A, B, C are aliases for whole parent programs. Even doubling one fits 31 tokens.
    aliases = {
        label: p["program"]
        for label, p in zip("ABC", parents[:3])
        if len(p["program"].split()) <= 13
    }
    symbols = list(variables) + list(aliases) + list(ex.CONSTANTS)
    fields = {
        "a": symbols,
        "op1": list(ex.BINARY),
        "b": symbols,
        "op2": list(ex.BINARY),
        "c": list(variables) + list(ex.CONSTANTS),
        "transform": ["identity", "abs", "mod3"],
    }
    instructions = (
        "Use the objective and parent scores to propose a new priority or formula. "
        "Choose tokens in the template transform((a op1 b) op2 c). "
        "Lowercase letters are variables. Uppercase names denote complete parent expressions. "
        "Do not use a constant result. Reply with only the requested JSON."
    )
    payload = {
        "objective": objective,
        "variables": list(variables),
        "aliases": aliases,
        "parents": [{"program": p["program"], "fitness": p["fitness"]} for p in parents[:3]],
    }
    result = research.local_api(
        "chat",
        90,
        {
            "model": spec["model"],
            "stream": False,
            "messages": [
                {"role": "system", "content": instructions},
                {"role": "user", "content": json.dumps(payload)},
            ],
            "options": {"num_predict": 160, "temperature": 0.6},
            "format": {
                "type": "object",
                "properties": {
                    key: {"type": "string", "enum": items} for key, items in fields.items()
                },
                "required": list(fields),
                "additionalProperties": False,
            },
        },
    )
    if (
        not isinstance(result, dict)
        or not result.get("done")
        or result.get("done_reason") == "length"
    ):
        raise ValueError("incomplete model response")
    output = json.loads(result["message"]["content"])
    if not isinstance(output, dict) or any(
        output.get(k) not in choices for k, choices in fields.items()
    ):
        raise ValueError("invalid proposal")
    tokens = [aliases.get(output[k], output[k]) for k in ("a", "b", "op1", "c", "op2")]
    if output["transform"] != "identity":
        tokens.append(output["transform"])
    program = " ".join(tokens)
    ex.spans(program, variables)
    return program
