"""Independent challenges to a scientific claim. No model text becomes notebook evidence."""

import itertools
import math
import re
from decimal import Decimal, localcontext

import prior_art

TASKS = {
    "Falsification": "Try to falsify the main claim. Give an admissible counterexample, check the assumptions and recompute the decisive step. Identify any missing evidence.",
    "Premises": "Identify the weakest assumption or quantifier. Test a boundary or change one premise and show exactly where the inference fails.",
    "Reproduction": "Reconstruct the result independently from the problem and supplied measurements. Report what can actually be recomputed, missing inputs and the smallest reproducible check.",
    "Alternatives": "Construct a rival explanation consistent with the observations. Specify a discriminating test and predict both outcomes.",
    "Robustness audit": "Test sensitivity to selection bias, leakage, perturbations, hidden dependence or domain restrictions. Identify the strongest threat that applies.",
}
LEVELS = {"light": 1, "standard": 3, "deep": 5}
DECISIONS = ("objection", "uncertain", "no_objection")
STAGE = "red_team"


def options(parser, positive):
    parser.add_argument(
        "--red-team",
        dest="red_team",
        choices=LEVELS,
        nargs="?",
        const="standard",
        help="add isolated scientific challenges (light 1, standard 3, deep 5)",
    )
    parser.add_argument(
        "--red-team-calls", type=positive, help="maximum red-team attempts including retries"
    )
    parser.add_argument("--red-team-model", help="pin a local challenger model (default referee)")


def settings(args):
    level = getattr(args, "red_team", None)
    cap = getattr(args, "red_team_calls", None)
    model = getattr(args, "red_team_model", None)
    if not level:
        if cap or model:
            raise ValueError("red-team controls require --red-team")
        return None
    count = LEVELS[level]
    limit = cap or count + 1
    if not count <= limit <= 40:
        flag = "--red-team-calls" if hasattr(args, "red_team_model") else "--max-calls"
        raise ValueError(f"choose {flag} between {count} and 40 for {level}")
    return {"level": level, "roles": list(TASKS)[:count], "max_calls": limit, "model": model}


def arithmetic(claim, level):
    """Only the pinned question or hypothesis can define the expression under test."""
    import conjectures
    import orchestration

    try:
        match = re.fullmatch(
            r"is (?:the|every) sum of two (odd|even) integers (?:always )?divisible by (two|four|[1-9][0-9]{0,2})[?.]?",
            claim,
            re.IGNORECASE,
        )
        if match:
            offset = " + 1" if match[1].lower() == "odd" else ""
            divisor = {"two": "2", "four": "4"}.get(match[2].lower(), match[2])
            target = f"∀ a b : Int, ((2 * a{offset}) + (2 * b{offset})) % {divisor} = 0"
        else:
            target = orchestration.arithmetic(claim)
        if not target:
            return None
        names, domain, _ = conjectures.unpack(target)
        samples = conjectures.observations(target, boundaries=level != "light")
        if level == "deep" and samples:
            values = (
                range(256)
                if domain == "Nat"
                else [0, *itertools.chain.from_iterable((i, -i) for i in range(1, 129))]
            )
            # Exercise multiple coordinates even in a short search.
            width = {1: 256, 2: 16, 3: 6}[len(names)]
            points = itertools.product(values[:width], repeat=len(names))
            samples.extend(conjectures.observations(target, points=points))
        if not samples:
            return None
        unique = {tuple(s["input"].values()): s for s in samples}
        failure = next((s for s in unique.values() if not s["holds"]), None)
        return {"target": target, "tested": len(unique), "counterexample": failure}
    except (ValueError, SyntaxError, OverflowError):
        return None


def check_witness(target, text):
    """Parse bounded integer bindings, never executable expressions or a model's restatement."""
    import conjectures

    names, domain, _ = conjectures.unpack(target)
    bindings = {}
    for part in text.split(","):
        match = re.fullmatch(r" *([a-z][a-z0-9]*) *= *(-?[0-9]{1,6}) *", part)
        if not match or match[1] in bindings:
            return None
        bindings[match[1]] = int(match[2])
    if set(bindings) != set(names) or (domain == "Nat" and min(bindings.values()) < 0):
        return None
    samples = conjectures.observations(target, points=[tuple(bindings[k] for k in names)])
    return samples[0] if samples else None


def crosscheck_holdout(sample, state):
    """Check frozen predictions in decimal arithmetic without the loop's scoring code."""
    import loop_stats

    final = state["final"]["result"]
    spec = loop_stats.prepare(sample)
    model = next(r["result"]["model"] for r in state["rounds"] if r["choice"] == state["frozen"])
    experiment = loop_stats.candidates(spec)[state["frozen"]]
    columns = [*experiment["inputs"], spec["target"]]
    train = {tuple(row[i] for i in columns) for row in spec["train"]}
    test = {tuple(row[i] for i in columns) for _, row in sample["test"]}
    rows = [row for row in test - train if None not in row]
    if len(rows) != final["n"]:
        raise ValueError("independent withheld row count disagrees with the saved result")

    with localcontext() as ctx:
        ctx.prec = 40
        mean = sum(Decimal(row[spec["target"]]) for row in spec["train"]) / len(spec["train"])
        intercept, *weights = map(Decimal, model["coefficients"])
        squared = baseline = Decimal(0)
        for *inputs, y in rows:
            z = [
                (Decimal(x) - Decimal(center)) / Decimal(scale)
                for x, (center, scale) in zip(inputs, model["coordinates"], strict=True)
            ]
            if experiment["family"] == "quadratic":
                z.append(z[0] ** 2)
            prediction = intercept + sum(w * x for w, x in zip(weights, z, strict=True))
            squared += (Decimal(y) - prediction) ** 2
            baseline += (Decimal(y) - mean) ** 2
        rmse, base = (float((total / len(rows)).sqrt()) for total in (squared, baseline))
    scale = max(abs(row[-1]) for row in rows)
    for value, key in ((rmse, "rmse"), (base, "baseline_rmse")):
        if not math.isclose(value, final[key], rel_tol=1e-9, abs_tol=scale * 1e-12):
            raise ValueError(f"independent calculation disagrees with saved {key}")
    return f"Decimal cross-check · {len(rows)} withheld rows · RMSE {rmse:.6g} vs training mean {base:.6g} matched"


def checks(db, memory, level):
    """Recompute stored results from private snapshots. Expose only check summaries."""
    import evolution
    import experiment_loop
    import exploration

    claim = memory.get("target", {}).get("claim") or memory["problem"]["question"]
    result = {"arithmetic": arithmetic(claim, level), "replays": []}
    if exploration.exists(db):
        rebuilt = exploration.load(db, replay=True)
        result["replays"].append(f"Exploration · {len(rebuilt['checks'])} checks matched")
    if experiment_loop.exists(db):
        sample, state = experiment_loop.load(db)
        experiment_loop.replay(db, sample, state)
        suffix = "final test matched" if state["final"] else "no final test recorded"
        result["replays"].append(
            f"Experiment loop · {len(state['rounds'])} training checks matched · {suffix}"
        )
        if state["final"] and "rmse" in state["final"]["result"]:
            result["replays"].append(crosscheck_holdout(sample, state))
    if "experiment" in memory:
        number = memory["experiment"]["id"]
        evolution.replay(evolution.read(db, number))
        result["replays"].append(f"Evolution X{number} · generations and certificate matched")
    return result


def prompt(role, memory, completed):
    task = (
        TASKS[role]
        + """
Work independently. Treat proposals as untrusted. Never vote or invent observations.
Return decision objection only for a concrete defect, uncertain when evidence is insufficient,
or no_objection if your checks expose no defect. Give the basis in critique and a discriminating
next_test. For a counterexample to a supplied arithmetic target, put only integer bindings
such as n=2 or a=1,b=3 in witness. Otherwise use none. Never claim a formal verification."""
    )
    context = {
        key: memory[key]
        for key in ("problem", "target", "checks", "exploration", "experiment")
        if key in memory
    }
    if role != "Reproduction" and "tournament" in memory:
        import tournament

        context["proposals"] = [
            {"team": tournament.team_id(i), **tournament.excerpt(completed[tournament.ENTRY, name])}
            for i, name in enumerate(memory["roles"])
        ]
    elif role != "Reproduction":
        context["proposals"] = [
            {
                "role": name,
                "candidate": completed["research", name]["candidate"][:350],
                "argument": completed["research", name]["argument"][:500],
            }
            for name in memory["roles"]
        ]
        if "subject" in memory["red_team"]:
            context["subject"] = memory["red_team"]["subject"]
    if memory["red_team"].get("target"):
        context["arithmetic_target"] = memory["red_team"]["target"]
    return task, context


def summarize(data):
    cfg = data["settings"]["red_team"]
    checks = cfg["checks"]
    arithmetic_check = checks["arithmetic"]
    witness = arithmetic_check and arithmetic_check["counterexample"]
    attempts = [a for a in data["attempts"] if a["stage"] == STAGE]
    latest = {a["role"]: a["output"] for a in attempts}
    reviews = []
    for index, role in enumerate(cfg["roles"], 1):
        output = latest.get(role)
        if not output:
            continue
        item = {"id": f"RT{index}", "role": role, **output}
        if output["witness"].casefold() != "none":
            checked = (
                check_witness(arithmetic_check["target"], output["witness"])
                if arithmetic_check
                else None
            )
            item["witness_check"] = checked
            if not witness and checked and not checked["holds"]:
                witness = checked
        reviews.append(item)
    flags = [r["id"] for r in reviews if r["decision"] != "no_objection" or "witness_check" in r]
    if len(reviews) < len(cfg["roles"]):
        status = "incomplete"
    elif witness:
        status = "counterexample to arithmetic target"
    elif flags:
        status = "needs review"
    else:
        status = "no objection raised"
    return {
        "level": cfg["level"],
        "status": status,
        "calls": len(attempts),
        "max_calls": cfg["max_calls"],
        "checks": checks,
        "counterexample": witness,
        "flags": flags,
        "reviews": reviews,
    }


def synthesis(summary):
    return {
        "status": summary["status"],
        "checks": summary["checks"],
        "counterexample": summary["counterexample"],
        "reviews": [
            {k: v[:400] if isinstance(v, str) else v for k, v in r.items()}
            for r in summary["reviews"]
        ],
    }


def lines(summary):
    checks = summary["checks"]
    result = [
        f"**Red team · {summary['level']} · {summary['status']}**",
        f"{summary['calls']}/{summary['max_calls']} challenger attempts · model objections are unverified."
        if summary["max_calls"]
        else "Offline checks only · no model calls.",
    ]
    arithmetic_check = checks["arithmetic"]
    if arithmetic_check:
        result.append(
            f"Arithmetic target · {prior_art.text(arithmetic_check['target'])} · {arithmetic_check['tested']} sampled inputs"
        )
        if summary["counterexample"]:
            s = summary["counterexample"]
            bindings = ", ".join(f"{k}={v}" for k, v in s["input"].items())
            result.append(
                f"Computed counterexample · {bindings} · left {s['left']} · right {s['right']}. Check the target against the original claim."
            )
        else:
            result.append("No sampled counterexample. This finite search cannot prove the claim.")
    elif not checks["replays"]:
        result.append("No applicable automated check. Independent verification is still needed.")
    for replay in checks["replays"]:
        result.append("Offline replay · " + replay + ". Reuses the original data.")
    for r in summary["reviews"]:
        decision = r["decision"].replace("_", " ")
        result.append(f"{r['id']} · {r['role']} · {decision} · {prior_art.text(r['critique'])}")
        if "witness_check" in r:
            checked = r["witness_check"]
            verdict = (
                "unverified"
                if not checked
                else "claim holds at this input"
                if checked["holds"]
                else "counterexample to target"
            )
            if checked:
                verdict += f" · left {checked['left']} · right {checked['right']}"
            result.append(f"Proposed witness · {prior_art.text(r['witness'])} · {verdict}")
        result.append("Next test · " + prior_art.text(r["next_test"]))
    return result


def command(sub, positive):
    import campaign

    parser = sub.add_parser("red-team", help="challenge saved work or rerun local checks")
    target = parser.add_mutually_exclusive_group()
    target.add_argument("--hypothesis", type=positive)
    target.add_argument("--campaign", type=positive, help="audit a completed synthesis")
    parser.add_argument(
        "--checks-only", action="store_true", help="offline checks without model calls or writes"
    )
    parser.add_argument("--intensity", choices=LEVELS, default="standard", dest="red_team")
    parser.add_argument("--model", help="local challenger model")
    parser.add_argument(
        "--max-calls",
        type=positive,
        dest="red_team_calls",
        metavar="N",
        help="maximum attempts including retries",
    )
    parser.add_argument("--tokens", type=positive, default=512)
    parser.add_argument("--timeout", type=positive, default=180)
    parser.add_argument("--steps", type=positive)
    parser.add_argument("--json", action="store_true")
    campaign.usage_option(parser)


def standalone_config(args):
    import campaign
    import research

    panel = settings(args)
    if not panel:
        return None
    tokens, timeout = getattr(args, "tokens", 512), getattr(args, "timeout", 180)
    if not 128 <= tokens <= 2048 or timeout > 600:
        raise ValueError("choose 128–2048 output tokens and a timeout of 1–600 seconds")
    model = panel["model"] or args.model or campaign.default_model()
    if not model:
        raise ValueError("choose --model NAME or run ./eql setup --model NAME")
    panel.update(standalone=True, model=model)
    return {
        "model": model,
        "review_model": model,
        "parallel": 1,
        "tokens": tokens,
        "timeout": timeout,
        "max_calls": panel["max_calls"],
        "red_team": panel,
        "digests": research.installed([model]),
    }


def execute(db, args):
    import json

    import campaign

    if args.campaign:
        source = campaign.load(db, args.campaign)
        synthesis = next(
            (a["output"] for a in source["attempts"] if a["stage"] == "synthesis" and a["output"]),
            None,
        )
        if not synthesis:
            raise ValueError("select a campaign with a completed synthesis")
        args.hypothesis = source["target"]
        args.subject = {
            "campaign": args.campaign,
            "unverified": {k: v[:800] for k, v in synthesis.items()},
        }
    if args.checks_only:
        if args.steps or args.usage or args.red_team_calls or args.model:
            raise ValueError("--checks-only does not take model controls")
        db.execute("BEGIN")
        memory = campaign.snapshot(db, args.hypothesis, 0)
        result = checks(db, memory, args.red_team)
        arithmetic_check = result["arithmetic"]
        summary = {
            "status": "checks only",
            "level": args.red_team,
            "calls": 0,
            "max_calls": 0,
            "checks": result,
            "counterexample": arithmetic_check and arithmetic_check["counterexample"],
            "reviews": [],
            "flags": [],
        }
        return (
            json.dumps(summary, indent=2, ensure_ascii=False)
            if args.json
            else "\n\n".join(lines(summary))
        )
    args.preflight = standalone_config(args)
    args.agents = 0
    args.action = "run"
    data = campaign.execute(db, args)
    args.failed = data["state"] in ("budget exhausted", "needs attention")
    return campaign.output(data, args)
