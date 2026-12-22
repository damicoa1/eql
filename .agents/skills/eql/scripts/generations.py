"""Rebuild tournament lineage from frozen rules and checkpointed attempts, without inference."""

import math

import prior_art
import red_team
import tournament


def options(parser, positive):
    parser.add_argument(
        "--generations",
        type=int,
        choices=range(2, 7),
        help="evolve tournament entries over 2–6 generations",
    )
    parser.add_argument(
        "--patience", type=positive, help="stop after N generations without improvement"
    )
    parser.add_argument(
        "--stop-on-result",
        action="store_true",
        help="stop after the first checked witness or eligible training nomination",
    )
    parser.add_argument(
        "--max-output-tokens",
        type=positive,
        help="shared generation output budget, reserving the per-call limit before each attempt",
    )


def controls(args):
    n = getattr(args, "generations", None)
    patience = getattr(args, "patience", None)
    first = getattr(args, "stop_on_result", False)
    tokens = getattr(args, "max_output_tokens", None)
    if n is None:
        if patience or first or tokens:
            raise ValueError("generation controls require --tournament and --generations")
        return None
    if not getattr(args, "tournament", None):
        raise ValueError("--generations requires --tournament")
    if patience and patience > n:
        raise ValueError("--patience cannot exceed --generations")
    return {"limit": n, "patience": patience, "stop_on_result": first, "max_output_tokens": tokens}


def budget(settings, args, teams, extra):
    shared = 1 + extra
    batch = 3 * teams
    requested = settings["limit"]
    limit = args.max_calls or min(40, requested * batch + shared + 2)
    if limit > 40:
        raise ValueError("choose --max-calls up to 40")
    if settings["max_output_tokens"]:
        limit = min(limit, settings["max_output_tokens"] // args.tokens)
    if limit < 2 * batch + shared:
        raise ValueError(
            f"two generations need at least {2 * batch + shared} attempts including shared calls. Check --max-calls and --max-output-tokens"
        )
    settings.update(shared=shared, batch=batch, funded=min(requested, (limit - shared) // batch))
    return limit


def menu(rules, index, number):
    """Keep the initial prediction fixed. Later alternatives must share training rows and target."""
    first = tournament.assignment(rules, index)
    if number == 1:
        return [first]
    tests = rules["tests"]
    group = tests[first]["training_group"]
    return [ref for ref, item in tests.items() if item["training_group"] == group]


def measure(rules, index, generation, test):
    if rules["mode"] == "arithmetic":
        checked = red_team.check_witness(rules["arithmetic"]["target"], test)
        if checked and not checked["holds"]:
            size = sum(abs(v) for v in checked["input"].values())
            return {"group": 1, "score": -size, "result": "counterexample", "check": checked}
        return {"result": "holds at input" if checked else "no valid witness"}
    if rules["mode"] == "prediction":
        if test in menu(rules, index, generation):
            prediction = rules["tests"][test]
            return {
                "group": prediction["training_group"],
                "score": prediction["training"]["training_loo_gain"],
                "result": "training nomination",
            }
        return {"result": "no eligible nomination"}
    return {"result": "unscored"}


def outputs(data, number):
    return {
        (a["stage"], a["role"]): a["output"]
        for a in data["attempts"]
        if a.get("generation") == number and a["output"]
    }


def better(score, best):
    return best is None or (score > best and not math.isclose(score, best, abs_tol=1e-12))


def history(data):
    """Only completed blind rounds may change the retained entries or trigger a stop."""
    cfg = data["settings"]
    policy = cfg["generations"]
    rules = cfg["tournament"]
    roles = data["memory"]["roles"]
    retained = {}
    leaders = {}
    rounds = []
    stale = 0
    stop = None
    for number in range(1, policy["funded"] + 1):
        attempts = [a for a in data["attempts"] if a.get("generation") == number]
        done = outputs(data, number)
        entries = []
        for i, role in enumerate(roles):
            key = tournament.team_id(i)
            parent = retained.get(key)
            if rules["mode"] == "prediction":
                group = rules["tests"][tournament.assignment(rules, i)]["training_group"]
            else:
                group = 1
            leader = leaders.get(group)
            item = {
                "team": key,
                "role": role,
                "generation": number,
                "id": f"G{number}-{key}",
                "parent": parent["id"] if parent else None,
                "strategy": leader["id"] if leader else None,
                "result": "awaiting submission",
            }
            if (tournament.ENTRY, role) in done:
                item.update(
                    test=done[tournament.ENTRY, role]["test"], result="awaiting peer review"
                )
            entries.append(item)
        complete = len(done) == policy["batch"]
        record = {
            "number": number,
            "complete": complete,
            "calls": len(attempts),
            "entries": entries,
        }
        rounds.append(record)
        if not complete:
            break
        improved = False
        for i, item in enumerate(entries):
            item.update(measure(rules, i, number, item["test"]))
            item["review"] = done["review", roles[i - 1]]["decision"]
            prior = retained.get(item["team"], {})
            if "score" not in item:
                if "score" not in prior:
                    retained[item["team"]] = item
                continue
            if better(item["score"], prior.get("score")):
                retained[item["team"]] = item
            if better(item["score"], leaders.get(item["group"], {}).get("score")):
                leaders[item["group"]] = item
                improved = True
        stale = 0 if improved else stale + 1
        record.update(improved=improved, stale=stale, leaders=[l["id"] for l in leaders.values()])
        # Use attempts through this boundary only. Later retries must never change past decisions.
        used = sum(1 for a in data["attempts"] if a.get("generation") and a["generation"] <= number)
        if policy["stop_on_result"] and leaders:
            stop = (
                "checked counterexample" if rules["mode"] == "arithmetic" else "training nomination"
            )
        elif policy["patience"] and stale >= policy["patience"]:
            stop = "patience reached"
        elif number == policy["limit"]:
            stop = "generation limit"
        elif used + policy["batch"] + policy["shared"] > cfg["max_calls"]:
            stop = "remaining budget reserved for shared calls"
        if stop:
            break
    return {
        "requested": policy["limit"],
        "funded": policy["funded"],
        "max_output_tokens": cfg["max_calls"] * cfg["tokens"],
        "scheduled": len(rounds) if stop else policy["funded"],
        "rounds": rounds,
        "stop": stop,
        "retained": {k: v["generation"] for k, v in retained.items()},
    }


def finalists(data, series):
    """Pair each retained submission with the actual objection it received in its generation."""
    roles = data["memory"]["roles"]
    chosen = {}
    for i, role in enumerate(roles):
        number = series["retained"][tournament.team_id(i)]
        done = outputs(data, number)
        for key in (("research", role), (tournament.ENTRY, role), ("review", roles[i - 1])):
            chosen[key] = done[key]
    return chosen


def standings(data):
    series = history(data)
    if series["stop"]:
        chosen = finalists(data, series)
        refs = [chosen[tournament.ENTRY, role]["test"] for role in data["memory"]["roles"]]
        board = tournament.standings(data, outputs=chosen, nominations=refs)
    else:
        current = series["rounds"][-1]["number"]
        board = tournament.standings(data, outputs=outputs(data, current))
    for team in board["teams"]:
        number = series["retained"][team["id"]] if series["stop"] else current
        team["generation"] = number
        team["agents"] = [f"G{number}-{a}" for a in team["agents"]]
    board["evolution"] = series
    return board


def inherit(data, generation, index):
    """Bind only earlier locked entries and their objections. Exclude all withheld metrics."""
    rounds = data["tournament"]["evolution"]["rounds"]
    current = rounds[generation - 1]["entries"][index]
    roles = data["memory"]["roles"]
    context = {"generation": generation}
    if generation == 1:
        return context
    sources = {
        "retained": current["parent"],
        "leading_strategy": current["strategy"],
        "last_attempt": rounds[generation - 2]["entries"][index]["id"],
    }
    seen = set()
    for label, ref in sources.items():
        if not ref or ref in seen:
            continue
        seen.add(ref)
        item = next(e for r in rounds[: generation - 1] for e in r["entries"] if e["id"] == ref)
        done = outputs(data, item["generation"])
        role = item["role"]
        context[label] = {
            "id": ref,
            "result": item["result"],
            "entry": tournament.excerpt(done[tournament.ENTRY, role]),
            "objection": tournament.excerpt(done["review", roles[roles.index(role) - 1]]),
        }
        if "score" in item:
            context[label]["score"] = item["score"]
    return context


def lines(series):
    result = [
        f"Evolution · {series['funded']}/{series['requested']} generations funded · {series['max_output_tokens']:,} output tokens maximum"
    ]
    for r in series["rounds"]:
        state = (
            "improved"
            if r.get("improved")
            else "no improvement"
            if r["complete"]
            else "in progress"
        )
        if not r["calls"]:
            state = "queued"
        unit = "call" if r["calls"] == 1 else "calls"
        result.append(f"G{r['number']} · {r['calls']} {unit} · {state}")
        for e in r["entries"]:
            label = e["result"]
            if "score" in e:
                label += " · " + prior_art.text(e["test"])
                label += (
                    f" · training gain {e['score']:.2%}"
                    if e["result"] == "training nomination"
                    else f" · magnitude {-e['score']}"
                )
            if e["parent"]:
                label += f" · parent {e['parent']}"
            if e["strategy"]:
                label += f" · strategy {e['strategy']}"
            result.append(f"  {e['id']} · {label}")
    if series["stop"]:
        result.append("Stopped · " + series["stop"])
        result.append("Retained · " + ", ".join(f"G{v}-{k}" for k, v in series["retained"].items()))
    return result + [""]
