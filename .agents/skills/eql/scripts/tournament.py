"""Fixed teams compete on reproducible checks within one campaign's attempt ledger."""

import json
import math

import prior_art
import red_team

ENTRY = "entry"
FIELDS = ("candidate", "argument", "test", "next_test")
TASK = "Check the team's draft and submit its strongest testable claim."


def team_id(index):
    return f"T{index + 1}"


def opponent(roles, role):
    return roles[(roles.index(role) + 1) % len(roles)]


def predictions(db, target, evolving=False):
    """Replay frozen tests. Only compare scores on identical outcomes and observations."""
    import exploration

    result = exploration.load(db, replay=True)
    sample = json.loads(db.execute("SELECT sample FROM exploration").fetchone()[0])
    tests = {}
    groups = {}
    training_groups = {}
    for i, check in enumerate(result["checks"], 1):
        if check["kind"] != "prediction" or (target and i != target):
            continue
        model = check["model"]
        x, y = model["x"], model["y"]
        seen = {(row[x], row[y]) for _, row in sample["train"]}
        rows = []
        for index, row in sample["test"]:
            pair = row[x], row[y]
            if None not in pair and pair not in seen:
                seen.add(pair)
                rows.append(index)
        group = groups.setdefault((y, tuple(rows)), len(groups) + 1)
        tests[f"E{i}"] = {
            "training": {
                "claim": check["claim"],
                "method": check["method"],
                "training_pairs": model["n"],
                "training_loo_gain": model["gain"],
            },
            "result": {
                "group": group,
                "pairs": check["n"],
                "effect": check["effect"],
                "gain": check.get("gain"),
                "finding": check["finding"],
            },
        }
        if evolving:
            train = tuple(
                j for j, row in sample["train"] if row[x] is not None and row[y] is not None
            )
            tests[f"E{i}"]["training_group"] = training_groups.setdefault(
                (y, train), len(training_groups) + 1
            )
    return tests


def prepare(db, memory, evolving=False):
    """Freeze the scoring rule and eligible tests before any team sees the problem."""
    if "exploration" in memory:
        tests = predictions(db, memory.get("target", {}).get("id"), evolving)
        if tests:
            return {"mode": "prediction", "tests": tests}
    claim = memory.get("target", {}).get("claim") or memory["problem"]["question"]
    arithmetic = red_team.arithmetic(claim, "standard")
    if arithmetic:
        return {"mode": "arithmetic", "arithmetic": arithmetic}
    return {"mode": "open"}


def assignment(rules, index):
    keys = list(rules["tests"])
    return keys[index % len(keys)]


def standings(data, *, outputs=None, nominations=None):
    rules = data["settings"]["tournament"]
    roles = data["memory"]["roles"]
    if outputs is None:
        outputs = {(a["stage"], a["role"]): a["output"] for a in data["attempts"] if a["output"]}
    teams = []
    ready = all(("review", role) in outputs and (ENTRY, role) in outputs for role in roles)
    for i, role in enumerate(roles):
        team = {
            "id": team_id(i),
            "role": role,
            "challenges": team_id((i + 1) % len(roles)),
            "reviewed_by": team_id((i - 1) % len(roles)),
            "agents": [f"A{i + 1}", f"B{i + 1}", f"R{i + 1}"],
            "result": "awaiting submission",
        }
        teams.append(team)
        entry = outputs.get((ENTRY, role))
        if not entry:
            continue
        team.update(test=entry["test"][:200], result="awaiting peer review")
        if not ready:
            continue
        team["review"] = outputs["review", roles[i - 1]]["decision"]
        team["result"] = "no measurable test"
        if rules["mode"] == "arithmetic":
            sample = red_team.check_witness(rules["arithmetic"]["target"], entry["test"])
            if sample:
                team["check"] = sample
                team["result"] = "holds at input" if sample["holds"] else "counterexample"
            else:
                team["result"] = "no valid witness"
        elif rules["mode"] == "prediction":
            ref = assignment(rules, i)
            if nominations and nominations[i] in rules["tests"]:
                ref = nominations[i]
            team["assigned"] = ref
            team["claim"] = rules["tests"][ref]["training"]["claim"]
            if entry["test"] == ref:
                team["check"] = rules["tests"][ref]["result"]
                team["result"] = team["check"]["effect"]
            else:
                team["result"] = "no matching prediction"
    leaders = [t for t in teams if t["result"] in ("counterexample", "supports")]
    reason = "Only a locally checked counterexample or a supported frozen prediction can advance."
    if rules["mode"] == "prediction" and leaders:
        if len({t["check"]["group"] for t in leaders}) == 1:
            best = max(t["check"]["gain"] for t in leaders)
            leaders = [t for t in leaders if math.isclose(t["check"]["gain"], best, abs_tol=1e-12)]
            reason = "Best supported relative RMSE reduction on matching withheld rows and target."
        else:
            reason = "Different targets or test rows. Supported entries advance without a ranking."
    elif leaders:
        reason = "All checked counterexamples advance. Verify the translation against the claim."
    advanced = [t["id"] for t in leaders]
    status = "in progress" if not ready else "finalists selected" if advanced else "unresolved"
    board = {
        "mode": rules["mode"],
        "status": status,
        "teams": teams,
        "advanced": advanced,
        "reason": reason,
    }
    if "arithmetic" in rules:
        board["target"] = rules["arithmetic"]["target"]
        if ready:
            board["independent_check"] = rules["arithmetic"]
    if ready:
        board["conclusion"] = conclusion(board)
    return board


def conclusion(board):
    """Derive the result from checked submissions even if the coordinator disagrees."""
    selected = [team for team in board["teams"] if team["id"] in board["advanced"]]
    if board["mode"] == "prediction":
        if not any("check" in team for team in board["teams"]):
            return "No prediction submitted for scoring."
        findings = [
            f"{team['id']} ({team['assigned']}) reduced RMSE by {team['check']['gain']:.1%} on {team['check']['pairs']} withheld pairs."
            for team in selected
        ]
        if len({t["assigned"] for t in selected}) < len(selected):
            findings.append("Repeated nominations share the same evidence.")
        return " ".join(
            [
                *(findings or ["No submitted prediction qualified."]),
                "Withheld results already evaluated. Replication requires fresh observations.",
            ]
        )
    if board["mode"] == "arithmetic":
        sample = selected[0]["check"] if selected else board["independent_check"]["counterexample"]
        if sample:
            source = selected[0]["id"] if selected else "Independent search"
            bindings = ", ".join(f"{k}={v}" for k, v in sample["input"].items())
            return f"{source} found a counterexample to the displayed target at {bindings}. Verify the translation."
        return "No checked counterexample. A finite search cannot prove the claim."
    return "No applicable automatic test. The competing explanations remain unresolved."


def proposal(memory, role):
    import research

    focus = research.roles(memory)[role]
    if "exploration" in memory:
        focus = (
            f"Use the perspective of {role}. Assess the assigned training hypothesis if present."
        )
    return focus + " Work independently. Give one testable proposal and its limitations."


def prompt(stage, role, data, completed, generation=None):
    """No peer material before submissions lock. Never expose withheld results to entrants."""

    memory = data["memory"]
    roles = memory["roles"]
    rules = data["settings"]["tournament"]
    context = {k: memory[k] for k in ("problem", "target") if k in memory}
    if "exploration" not in memory:
        for key in ("checks", "literature", "sources", "prior_work", "experiment"):
            if key in memory:
                context[key] = memory[key]
    if stage == "synthesis":
        board = data["tournament"]
        context["standings"] = {k: v for k, v in board.items() if k != "evolution"}
        context["finalists"] = []
        context["objections"] = {}
        for i, name in enumerate(roles):
            key = team_id(i)
            if not board["advanced"] or key in board["advanced"]:
                context["finalists"].append({"id": key, **excerpt(completed[ENTRY, name])})
            context["objections"][key] = excerpt(completed["review", roles[i - 1]])
        if "red_team" in data:
            context["red_team"] = red_team.synthesis(data["red_team"])
        task = """Synthesize only the advanced entries, addressing rival objections and any red-team
checks. Cite team and test IDs. If none advanced, compare the unresolved proposals and give a
decisive next experiment without picking a winner. A measured result applies only to the named
test, never to the accompanying argument. Distinguish independent checks from model judgments.
Check the arithmetic translation. A single successful input cannot prove a universal claim.
Reused withheld observations are exploratory. Never claim causality or fresh replication."""
        if rules["mode"] == "prediction":
            task += """ The withheld tests have ALREADY RUN. Start the answer with the measured
withheld gain and E number from standings. Training arguments and objections predate these
measurements. Do not describe them as pending. Propose a new independent dataset for replication."""
        context["computed_result"] = board["conclusion"]
        return task, context
    index = roles.index(role)
    guidance = ""
    if generation:
        import generations

        context["evolution"] = generations.inherit(data, generation, index)
        if generation > 1:
            guidance = """ Use the earlier entry and its objections as untrusted leads.
Revise a weakness or propose a materially different hypothesis. Explain what changed.
Preserve the original target. Never treat a prior team's claims as proof."""
            if rules["mode"] == "arithmetic":
                guidance += " Seek a smaller counterexample, minimizing the sum of absolute variable values. The score is the negative of that sum."
    context["team"] = team_id(index)
    test = "Use none in test. Specify a falsifiable experiment in next_test."
    if rules["mode"] == "prediction":
        ref = assignment(rules, index)
        context["training"] = {ref: rules["tests"][ref]["training"]}
        test = f"Put exactly {ref} in test to submit the assigned prediction as written, or none to abstain."
    elif rules["mode"] == "arithmetic":
        context["arithmetic_target"] = rules["arithmetic"]["target"]
        test = """In test supply only comma-separated variable=integer bindings that falsify
the arithmetic target. Bind each variable exactly once. Put explanations in argument and
future experiments in next_test. If you have no counterexample use none."""
    if generation and generation > 1 and rules["mode"] == "prediction":
        refs = generations.menu(rules, index, generation)
        context["training"] = {k: rules["tests"][k]["training"] for k in refs}
        test = "Nominate one training prediction ID in test, or none. Compare training leave-one-out gains. Do not infer held-out results."
    if stage == "research":
        return proposal(memory, role) + guidance, context
    if stage == ENTRY:
        context["own_draft"] = excerpt(completed["research", role])
        return TASK + " Correct mistakes. Never invent results. " + test + guidance, context
    rival = opponent(roles, role)
    context["own_entry"] = excerpt(completed[ENTRY, role])
    context["rival"] = team_id(roles.index(rival))
    context["rival_entry"] = excerpt(completed[ENTRY, rival])
    if rules["mode"] == "prediction":
        ref = assignment(rules, roles.index(rival))
        if generation and context["rival_entry"]["test"] in rules["tests"]:
            ref = context["rival_entry"]["test"]
        context["rival_training"] = {ref: rules["tests"][ref]["training"]}
    return (
        """Challenge the rival entry only. Recompute its decisive step and seek a specific
counterexample or confounder. Compare it to your own entry without favoring your team.
Recommend a discriminating test. Do not infer withheld outcomes or vote for a winner.""",
        context,
    )


def excerpt(output):
    return {k: v[:500] for k, v in output.items()}


def lines(board):
    result = [
        f"**Research tournament · {len(board['teams'])} teams · {board['status']}**",
        "A proposes, B submits, R challenges the next team. Reviews do not award points.",
    ]
    if "evolution" in board:
        import generations

        result.extend(generations.lines(board["evolution"]))
    if "target" in board:
        result.append("Arithmetic target · " + prior_art.text(board["target"]))
    for team in board["teams"]:
        label = {"supports": "prediction supported", "challenges": "prediction failed"}.get(
            team["result"], team["result"]
        )
        result.append(f"{team['id']} · {team['role']} · challenges {team['challenges']} · {label}")
        if "claim" in team:
            result.append(f"  {team['assigned']} · " + prior_art.text(team["claim"]))
        elif "test" in team:
            result.append("  Submitted · " + prior_art.text(team["test"]))
        if "check" in team:
            check = team["check"]
            result.append(
                "  Computed · "
                + (
                    check["finding"]
                    if "finding" in check
                    else f"left {check['left']} · right {check['right']}"
                )
            )
        if "review" in team:
            result.append(f"  Review from {team['reviewed_by']} · {team['review']}")
    if board["status"] != "in progress":
        result.append("Advanced · " + (", ".join(board["advanced"]) or "none"))
        result.append("Computed result · " + board["conclusion"])
        result.append(board["reason"])
        sample = board.get("independent_check", {}).get("counterexample")
        if sample:
            bindings = ", ".join(f"{k}={v}" for k, v in sample["input"].items())
            result.append(
                f"Independent counterexample · {bindings} · left {sample['left']} · right {sample['right']}"
            )
        result.append(
            "Only the checked input or prediction was assessed. Team arguments remain unverified."
        )
    return result + [""]


def report(data, args):
    import agent_reports

    if "tournament" not in data:
        raise ValueError("choose a tournament campaign or start one with run --tournament")
    usage = agent_reports.single(args.database, data, True)["campaigns"][0]
    header = (
        f"C{data['id']} · {data['state']} · {len(data['attempts'])}/{usage['call_limit']} calls"
    )
    if args.json:
        return json.dumps(
            {
                **data["tournament"],
                "campaign": data["id"],
                "state": data["state"],
                "call_limit": usage["call_limit"],
                "usage": usage["usage"],
                "costs": usage["teams"],
                **({"generation_usage": usage["generations"]} if "generations" in usage else {}),
            },
            ensure_ascii=False,
            indent=2,
        )
    return "\n".join(
        [
            header,
            *lines(data["tournament"]),
            *[f"{t['id']} · {agent_reports.stats(t['usage'])}" for t in usage["teams"]],
            *[
                f"G{g['generation']} · {agent_reports.stats(g['usage'])}"
                for g in usage.get("generations", [])
            ],
        ]
    )
