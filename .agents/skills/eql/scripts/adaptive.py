"""Deterministic assignment planning from curated local performance, without inference."""

import json
import math

import papers
import red_team
import research
import tournament

LOOP = "Experiment loop"
TOPICS = {
    "Analytical": {"derive", "proof", "prove", "theorem", "formula"},
    "Counterexample": {"all", "every", "always", "never", "counterexample", "disprove"},
    "Computational": {"compute", "enumerate", "count", "simulate", "numerical", "estimate"},
    "Transfer": {"analogy", "analogous", "generalize", "generalizes", "transfer"},
    "Extremal": {"maximum", "minimum", "largest", "smallest", "bound", "bounds", "optimal"},
    "Invariants": {"symmetry", "invariant", "parity", "odd", "even", "modulo", "conserved"},
    "Decomposition": {"lemmas", "lemma", "decompose", "subproblems", "steps"},
    "Assumptions": {"assumptions", "sensitive", "bias", "confounding", "causal", "noise"},
    "Constructive": {"construct", "build", "design", "algorithm", "example", "construction"},
    "Reduction": {"reduce", "equivalent", "equivalence", "reduction", "contradiction"},
}


def pool(args, default):
    """Pins constrain routing. A configured default breaks ties among eligible local models."""
    available = research.available_models()
    models = {}
    for name, digest in sorted(available.items()):
        try:
            research.validate_model(name)
        except ValueError:
            continue
        if digest and "embed" not in name.lower():
            models[name] = digest

    def tag(name):
        return name if not name or ":" in name else name + ":latest"

    pins = {
        "research": args.model,
        "review": args.review_model or args.model,
        "synthesis": args.model,
    }
    if getattr(args, "tournament", None):
        pins[tournament.ENTRY] = pins["review"]
    if getattr(args, "red_team", None):
        pins[red_team.STAGE] = getattr(args, "red_team_model", None) or pins["review"]
    for name in pins.values():
        if name and tag(name) not in models:
            raise ValueError(f"{name} is unavailable for local generation. Run ./eql setup")
    if not models:
        raise ValueError("no eligible local models. Run ./eql setup")
    preferred = tag(default)
    if preferred not in models:
        preferred = min(models, key=lambda name: ("coder" not in name.lower(), name))
    return {
        stage: ({name: models[tag(name)]} if name else {preferred: models[preferred], **models})
        for stage, name in pins.items()
    }


def assess(name, digest, stats, cap):
    """Shrink estimates toward neutral. Missing usage earns no efficiency bonus."""
    route = {
        "model": name,
        "digest": digest,
        "tokens": cap,
        "score": 0,
        "assignments": 0,
        "reason": "No matching history",
    }
    if not stats:
        return route
    n, calls, rated = stats["assignments"], stats["calls"], stats["rated"]
    completed = stats["completed"]
    rating = stats["mean_rating"]
    quality = (rating - 3) / 2 * rated / (rated + 3) if rated else 0
    reliability = (2 * completed - n - stats["failed"]) / (n + 3)
    efficiency = 0
    if not stats["incomplete_usage"]:
        efficiency += 1 / (1 + stats["tokens"] / calls / 1000)
    if not stats["missing_time"]:
        efficiency += 1 / (1 + stats["call_seconds"] / calls / 30)
    score = 0.55 * quality + 0.35 * reliability + 0.05 * efficiency * n / (n + 3)
    reason = f"{completed}/{n} complete"
    if rated:
        reason += f", {rating:.2f}/5 from {rated} ratings"
    if not stats["missing_time"]:
        reason += f", {stats['call_seconds'] / calls:.1f}s/call"
    if not stats["incomplete_usage"]:
        reason += f", {stats['tokens'] / calls:.0f} tokens/call"
    peak = stats["peak_output_tokens"]
    if n >= 3 and completed == n == calls and not stats["incomplete_usage"] and peak:
        # Leave headroom for a larger response. Never raise a user's maximum.
        route["tokens"] = min(cap, max(256, 64 * math.ceil(1.5 * peak / 64)))
    return dict(route, assignments=n, score=round(score, 6), reason=reason)


def evaluated(route, stage, role, cards):
    """Use one enabled scorecard per digest. No benchmark prompts enter a campaign."""
    card = cards.get(route["digest"])
    if not card:
        return route
    if stage == "synthesis":
        domain = "overall"
    elif (
        role == LOOP or role in research.DATA_ROLES or role in ("Alternatives", "Robustness audit")
    ):
        domain = "design"
    elif stage == "review" or role in (
        "Counterexample",
        "Assumptions",
        "Falsification",
        "Premises",
    ):
        domain = "counterexamples"
    else:
        domain = "reasoning"
    overall = card["overall"]
    focus = card["domains"].get(domain, overall)
    # Blend each four-question result with the whole suite. The default for
    # an unevaluated model is neutral, equivalent to 50% accuracy and Brier 0.25.
    accuracy = 0.65 * focus["accuracy"] + 0.35 * overall["accuracy"]
    change = round(0.5 * (accuracy - 0.5) + 0.1 * (0.25 - overall["brier"]), 6)
    route["evaluation"] = {
        "id": card["id"],
        "version": card["version"],
        "checksum": card["checksum"],
        "domain": domain,
        "correct": focus["correct"],
        "total": focus["valid"],
        "accuracy": overall["accuracy"],
        "brier": overall["brier"],
        "adjustment": change,
    }
    route["score"] = round(route["score"] + change, 6)
    route["reason"] += (
        f" · {card['id']} {domain} {focus['correct']}/{focus['valid']}"
        f" · overall Brier {overall['brier']:.3f} · adjustment {change:+.3f}"
    )
    return route


def configure(config, memory):
    """Keep the decisions outside the research prompt. Resume never consults the catalog."""
    import agent_evals
    import scientific_memory

    cards = agent_evals.profiles()
    candidates = config.pop("_pool")
    stats = {
        (g["digest"], g["stage"], g["role"]): g
        for g in scientific_memory.performance(by_digest=True)
    }
    loop = "loop" in memory
    data = "exploration" in memory
    roles = [LOOP] if loop else list(research.roles(memory))
    question = memory.get("problem", {}).get("question", "")
    terms = set(papers.tokens(question + " " + memory.get("target", {}).get("claim", "")))
    choices = {}
    challenges = config.get("red_team", {}).get("roles", [])
    for role in roles + ([] if loop else ["Coordinator"]) + challenges:
        item = {}
        stages = ["synthesis"] if role == "Coordinator" else ["research", "review"]
        if "teams" in config and role in roles:
            stages.insert(1, tournament.ENTRY)
        if role in challenges:
            stages = [red_team.STAGE]
        for stage in stages:
            routes = [
                evaluated(
                    assess(name, digest, stats.get((digest, stage, role)), config["tokens"]),
                    stage,
                    role,
                    cards,
                )
                for name, digest in candidates[stage].items()
            ]
            chosen = max(routes, key=lambda r: r["score"])
            measured = [r for r in routes if "evaluation" in r]
            if measured and "evaluation" not in chosen:
                best = max(measured, key=lambda r: r["score"])
                chosen["reason"] += (
                    f" · unevaluated, neutral adjustment · selection score {chosen['score']:+.3f}"
                    f" vs {best['evaluation']['id']} at {best['score']:+.3f}"
                )
                chosen["evaluated_alternative"] = {
                    "model": best["model"],
                    "score": best["score"],
                    **best["evaluation"],
                }
            item[stage] = chosen
        if role in roles:
            matches = sorted(terms & TOPICS.get(role, set()))
            item["match"] = matches
            item["priority"] = round(
                min(2, len(matches)) * 0.35
                + item["research"]["score"]
                + 0.25 * item["review"]["score"],
                6,
            )
        choices[role] = item
    if not loop:
        if data:
            # Preserve independent access to prediction and anomaly evidence.
            initial = ["Patterns", "Anomalies"]
        else:
            skeptic = max(["Counterexample", "Assumptions"], key=lambda r: choices[r]["priority"])
            specialist = max(
                (r for r in roles if r not in ("Counterexample", "Assumptions")),
                key=lambda r: choices[r]["priority"],
            )
            initial = [specialist, skeptic]
        if "teams" in config:
            others = sorted(
                (r for r in roles if r not in initial),
                key=lambda r: choices[r]["priority"],
                reverse=True,
            )
            initial.extend(others[: config["teams"] - 2])
        memory["roles"] = initial
    first = LOOP if loop else memory["roles"][0]
    config.update(
        model=choices[first]["research"]["model"],
        review_model=choices[first]["review"]["model"],
        selection=choices,
        digests={},
    )
    activate(config, [LOOP] if loop else [*memory["roles"], *challenges, "Coordinator"])


def activate(config, roles, *, verify=False):
    """Pin assigned models only. Removing an unused backup must not break resume."""
    added = {}
    for role in roles:
        for stage in ("research", tournament.ENTRY, "review", red_team.STAGE, "synthesis"):
            route = config["selection"][role].get(stage)
            if route and route["model"] not in config["digests"]:
                added[route["model"]] = route["digest"]
    if verify and added and research.installed(added) != added:
        raise ValueError("specialist model changed. Restore it or start another campaign")
    config["digests"].update(added)


def specialist(config, preferred, roles):
    choices = config["selection"]
    remaining = [r for r in choices if "priority" in choices[r] and r not in roles]

    def rank(role):
        return choices[role]["priority"] + (0.4 if role in preferred else 0)

    ordered = [r for r in preferred if r in remaining] + remaining
    role = max(ordered, key=rank)
    activate(config, [role], verify=True)
    return role


def lines(config, roles):
    loop = LOOP in config["selection"]
    result = ["Adaptive selection · saved performance guides assignments only"]
    challenges = config.get("red_team", {}).get("roles", [])
    for role in [LOOP] if loop else [*roles, *challenges, "Coordinator"]:
        item = config["selection"][role]
        match = ", ".join(item.get("match", []))
        result.append(f"{role}" + (f" · matched {match}" if match else ""))
        for stage in ("research", tournament.ENTRY, "review", red_team.STAGE, "synthesis"):
            if stage in item:
                route = item[stage]
                result.append(
                    f"- {stage.replace('_', ' ')} · {route['model']} · up to {route['tokens']} output tokens · {route['reason']}"
                )
    return result


def preview(args):
    config = args.preflight
    memory = {"problem": {"question": args.question}}
    if "teams" in config:
        if "_pool" in config:
            configure(config, memory)
            description = lines(config, memory["roles"])
        else:
            memory["roles"] = list(research.ROLES)[: config["teams"]]
            description = [
                f"Researchers and coordinator · {config['model']}",
                f"Submissions and challenges · {config['review_model']}",
            ]
            if "red_team" in config:
                description.append(
                    f"Red team · {config['red_team']['model'] or config['review_model']}"
                )
        roles = memory["roles"]
        extra = len(config.get("red_team", {}).get("roles", []))
        policy = config.get("generations", {})
        count = policy.get("funded", 1)
        if policy:
            description.insert(
                0,
                f"Generations · {count}/{policy['limit']} funded · {config['tokens'] * config['max_calls']} output tokens maximum",
            )
        calls = len(roles) * 3 * count + 1 + extra
        if args.json:
            return json.dumps(
                {"preview": True, "roles": roles, "required_calls": calls, "settings": config},
                indent=2,
            )
        return "\n".join(
            [
                "Plan only · no generation or notebook creation",
                f"Tournament · {len(roles)} teams · {calls} required calls · {config['max_calls']} attempts maximum",
                *[
                    f"T{i + 1} · {role} · challenges T{(i + 1) % len(roles) + 1}"
                    for i, role in enumerate(roles)
                ],
                *description,
            ]
        )
    configure(config, memory)
    roles = memory["roles"]
    extra = len(config.get("red_team", {}).get("roles", []))
    limit = min(config["agent_limit"], (config["max_calls"] - 1 - extra) // 2)
    if args.json:
        return json.dumps(
            {"preview": True, "roles": roles, "researcher_limit": limit, "settings": config},
            indent=2,
        )
    return "\n".join(
        [
            "Plan only · no generation or notebook creation",
            f"2 initial researchers · up to {limit} researchers · {5 + extra} initial calls · {config['max_calls']} attempts maximum",
            *lines(config, roles),
        ]
    )
