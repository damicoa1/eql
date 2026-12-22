"""Propose, run and challenge numerical experiments before one final withheld test."""

import argparse
import hashlib
import json
import sqlite3
import tempfile
from contextlib import closing
from pathlib import Path

import agent_reports
import campaign
import data_cli
import exploration_stats
import loop_agents
import loop_stats as stats
import prior_art
import research
import workspace


def common(parser, positive):
    parser.add_argument("--steps", type=positive, help="pause after N numerical checks")
    parser.add_argument("--json", action="store_true")
    campaign.usage_option(parser)


def options(parser, positive):
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--resume", action="store_true", help="continue from the last checkpoint")
    mode.add_argument(
        "--replay",
        action="store_true",
        help="verify the recorded choices and numerical results offline",
    )
    common(parser, positive)


def standalone(required, positive):
    parser = argparse.ArgumentParser(prog="eql loop", description=__doc__)
    parser.add_argument("source", help="local file, folder or @name:version")
    parser.add_argument(
        "--memory",
        action="store_true",
        help="rank experiments using saved scores for this exact training split",
    )
    parser.add_argument("--database", type=Path, help="new notebook path")
    parser.add_argument("--output", help="target column (default last eligible numeric column)")
    parser.add_argument("--columns", help="comma-separated columns including the target")
    data_cli.selectors(parser)
    parser.add_argument(
        "--budget", type=positive, default=5, help="2–20 checks including one reserved final test"
    )
    parser.add_argument(
        "--min-gain",
        type=float,
        default=0.2,
        help="minimum RMSE improvement over mean (default 0.2)",
    )
    parser.add_argument(
        "--min-test", type=positive, default=3, help="minimum distinct withheld rows"
    )
    parser.add_argument(
        "--swarm",
        nargs="?",
        const="auto",
        choices=["auto", "adaptive"],
        help="add a local planner and reviewer, optionally selected using saved performance",
    )
    parser.add_argument("--model", type=required, help="local Ollama planner model")
    parser.add_argument("--review-model", type=required, help="optional separate local reviewer")
    parser.add_argument("--max-calls", type=positive, help="model attempts, two per training round")
    parser.add_argument("--tokens", type=positive, default=384, help="output tokens per call")
    parser.add_argument(
        "--timeout", type=positive, default=180, help="model socket timeout in seconds"
    )
    common(parser, positive)
    return parser


def encode(obj):
    return json.dumps(obj, ensure_ascii=False, allow_nan=False, separators=(",", ":"))


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


def exists(db):
    return db.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='experiment_loop'"
    ).fetchone()


def load(db):
    if not exists(db):
        raise ValueError("this notebook has no experiment loop")
    raw, state, sha = db.execute("SELECT sample,state,checksum FROM experiment_loop").fetchone()
    if digest(raw + state) != sha:
        raise ValueError("loop checkpoint failed its checksum")
    return json.loads(raw), json.loads(state)


def store(db, sample, state):
    raw, summary = encode(sample), encode(state)
    db.execute(
        "INSERT OR REPLACE INTO experiment_loop VALUES(1,?,?,?)",
        (raw, summary, digest(raw + summary)),
    )
    if state["campaign"] and state["state"] == "complete":
        loop_agents.checkpoint(db, state["campaign"], finished=True)


def evidence(spec, item, final):
    label = item["label"]
    if final:
        claim = (
            f"Frozen {label} clears {spec['min_gain']:.2%} RMSE improvement on the withheld rows."
        )
        method = "Compare the frozen model with the training mean. Exclude repeated predictor/target tuples and incomplete cases."
    else:
        claim = f"Experiment {item['choice']} · {label} clears {spec['min_gain']:.2%} pooled gain and in at least two training blocks."
        method = "Refit on the other two contiguous training blocks for each validation block. Compare with each fold's fitting mean."
    result = item["result"]
    return prior_art.text(claim), method, result["effect"], result["finding"]


def record(db, spec, item, final=False):
    claim, method, effect, finding = evidence(spec, item, final)
    h = db.execute("INSERT INTO hypothesis(claim,approach) VALUES (?,?)", (claim, method)).lastrowid
    e = db.execute(
        "INSERT INTO evidence(hypothesis,kind,effect,method,finding) VALUES (?,'numerical',?,?,?)",
        (h, effect, method, finding),
    ).lastrowid
    item.update(hypothesis=h, evidence=e)


def decide(spec, rounds, limit):
    chosen = stats.winner(rounds)
    if len(rounds) < limit and stats.menu(spec, rounds):
        return "searching", None, "Another training experiment is available."
    reason = (
        "Training budget reached." if len(rounds) >= limit else "All available candidates tested."
    )
    if chosen:
        return "frozen", chosen["choice"], reason + " Selection frozen before validation."
    return "complete", None, reason + " No qualifying candidate. Holdout unused."


def experiment(db, state, spec):
    rounds = state["rounds"]
    number = state["campaign"]
    index = len(rounds) + 1
    menu = stats.menu(spec, rounds)
    labels = {code: stats.label(spec, e) for code, e in menu.items()}
    context = loop_agents.inputs(spec, rounds)
    proposal = None
    if number:
        earlier = {
            code: spec["training_hints"][code]
            for code in menu
            if code in spec.get("training_hints", {})
        }
        request = dict(context, menu=labels)
        if earlier:
            request["prior_training"] = earlier
        proposal = loop_agents.call(db, number, "research", index, request)
    choice = proposal["candidate"] if proposal else next(iter(menu))
    if choice not in menu:
        raise ValueError("invalid saved experiment choice")
    result = stats.screen(spec, menu[choice])
    direction, critique = stats.direction(result, menu[choice])
    review = None
    if number:
        review = loop_agents.call(
            db,
            number,
            "review",
            index,
            dict(
                context, experiment=labels[choice], finding=result["finding"], folds=result["folds"]
            ),
        )
    return {
        "choice": choice,
        "label": labels[choice],
        "result": result,
        "proposal": proposal["argument"]
        if proposal
        else (
            "Rank eligible tests using earlier training scores, then the current review."
            if spec.get("training_hints")
            else f"Follow the {rounds[-1]['direction']} priority among remaining candidates."
            if rounds
            else "Begin with a single linear predictor."
        ),
        "direction": review["next_test"] if review else direction,
        "critique": review["critique"] if review else critique,
        "decision": review["decision"] if review else result["effect"],
        "fallback": bool(number and (not proposal or not review)),
    }


def final_check(spec, state, sample):
    chosen = stats.winner(state["rounds"])
    if not chosen or chosen["choice"] != state["frozen"]:
        raise ValueError("frozen selection does not match the training record")
    return {
        "choice": chosen["choice"],
        "label": chosen["label"],
        "result": stats.validate(spec, chosen, sample["test"]),
    }


def available(db, state):
    used, limit = db.execute(
        "SELECT (SELECT COUNT(*) FROM evidence),budget FROM problem"
    ).fetchone()
    if used != len(state["rounds"]) or limit != state["budget"]:
        raise ValueError("notebook evidence or budget changed. Use a fresh loop notebook")


def advance(db, args, sample, state, stop):
    spec = stats.prepare(sample)
    spec["training_hints"] = state.get("training_hints", {})
    if state["campaign"] and state["state"] == "searching" and args.resume:
        digests = campaign.load(db, state["campaign"])["settings"]["digests"]
        if research.installed(digests) != digests:
            raise ValueError("local model changed. Restore the original model to continue")
    left = args.steps or state["budget"]
    while left and state["state"] != "complete" and not stop.is_set():
        available(db, state)
        final = state["state"] == "frozen"
        item = final_check(spec, state, sample) if final else experiment(db, state, spec)
        with db:
            db.execute("BEGIN IMMEDIATE")
            available(db, state)
            record(db, spec, item, final)
            if final:
                state.update(
                    final=item,
                    state="complete",
                    reason="Frozen model tested once. No further tuning.",
                )
            else:
                state["rounds"].append(item)
                state["state"], state["frozen"], state["reason"] = decide(
                    spec, state["rounds"], state["limit"]
                )
            store(db, sample, state)
        prior_art.progress(f"E{item['evidence']} · {item['label']} · {item['result']['finding']}")
        left -= 1


def verify_record(db, spec, item, final=False):
    row = db.execute(
        """SELECT h.claim,h.approach,e.effect,e.finding,e.method FROM hypothesis h
        JOIN evidence e ON e.hypothesis=h.id WHERE h.id=? AND e.id=? AND e.kind='numerical'""",
        (item["hypothesis"], item["evidence"]),
    ).fetchone()
    expected = evidence(spec, item, final)
    if not row or tuple(row) != (*expected, expected[1]):
        raise ValueError(f"E{item['evidence']} does not match replay")


def replay(db, sample, state):
    spec = stats.prepare(sample)
    spec["training_hints"] = state.get("training_hints", {})
    history = []
    attempts = {}
    if state["campaign"]:
        run = campaign.load(db, state["campaign"])
        attempts = {(a["role"], a["stage"]): a["output"] for a in run["attempts"]}
    phase, frozen = "searching", None
    for index, item in enumerate(state["rounds"], 1):
        menu = stats.menu(spec, history)
        code = item["choice"]
        role = f"Round {index}"
        proposal = attempts.get((role, "research"))
        review = attempts.get((role, "review"))
        expected = proposal["candidate"] if proposal else next(iter(menu), None)
        if phase != "searching" or code != expected or code not in menu:
            raise ValueError("experiment path does not match replay")
        result = stats.screen(spec, menu[code])
        direction = review["next_test"] if review else stats.direction(result, menu[code])[0]
        if (
            direction != item["direction"]
            or result != item["result"]
            or stats.label(spec, menu[code]) != item["label"]
        ):
            raise ValueError("training result does not match replay")
        verify_record(db, spec, item)
        history.append(item)
        phase, frozen, _ = decide(spec, history, state["limit"])
    if frozen != state["frozen"]:
        raise ValueError("frozen model does not match replay")
    if state["final"]:
        if (
            phase != "frozen"
            or state["final"]["result"] != final_check(spec, state, sample)["result"]
        ):
            raise ValueError("final test does not match replay")
        verify_record(db, spec, state["final"], True)
        phase = "complete"
    if phase != state["state"]:
        raise ValueError("loop state does not match replay")


def equation(state):
    winner = stats.winner(state["rounds"])
    model = winner["result"]["model"]
    exp = state["candidates"][winner["choice"]]
    fields = [state["names"][i] for i in exp["inputs"]]
    a, *rest = model["coefficients"]
    coords = model["coordinates"]
    transform = []
    if all(abs(center / scale) < 100 and scale > 1e-60 for center, scale in coords):
        # Convert the frozen coefficients to the original units for legibility.
        terms = list(fields)
        if exp["family"] == "quadratic":
            center, scale = coords[0]
            b, c = rest
            a += -b * (center / scale) + c * (center / scale) ** 2
            rest = [(b - 2 * c * center / scale) / scale, c / scale**2]
            terms.append(fields[0] + "²")
        else:
            rest = [b / scale for b, (_, scale) in zip(rest, coords, strict=True)]
            a -= sum(b * center for b, (center, _) in zip(rest, coords, strict=True))
    else:
        variables = ["z1", "z2"][: len(fields)]
        transform = [
            f"{name} = ({field} − ({center:.8g})) / {scale:.8g}"
            for name, field, (center, scale) in zip(variables, fields, coords, strict=True)
        ]
        terms = variables if exp["family"] != "quadratic" else ["z1", "z1²"]
    formula = f"{state['target']} = {a:.9g}" + "".join(
        f" {c:+.9g} {t}" for c, t in zip(rest, terms, strict=True)
    )
    return prior_art.text(" · ".join([formula, *transform]))


def render(state):
    text = prior_art.text
    source = state["origin"]
    final = state["final"]
    used = len(state["rounds"]) + bool(final)
    lines = [
        f"## Experiment loop · {state['state']}",
        "",
        f"{source['dataset']} · {source['rows']:,} source rows · SHA-256 `{source['sha256']}`",
        "",
        f"Target · {text(state['target'])} · {state['train']} complete training rows · {state['test']} held out · {source['split']} split",
        f"{used}/{state['budget']} checks · up to {state['limit']} training rounds · minimum gain {state['min_gain']:.1%} · minimum test rows {state['min_test']}",
        "",
        state["reason"],
        "",
    ]
    if "training_hints" in state:
        hints = state["training_hints"]
        if not hints:
            lines.append("No matching training history. Using the standard experiment menu.")
        else:
            lines.append("Prior training checks · scores guide ordering only")
            for code, hint in hints.items():
                gain = f" · {hint['gain']:.2%}" if hint["gain"] is not None else ""
                lines.append(f"{code} · {hint['ref']} · {hint['effect']}{gain}")
    if "selection" in state:
        lines.extend(campaign.adaptive.lines(state, []))
    if state["campaign"]:
        lines.append(
            "Local planner and reviewer comments are unverified. Numerical checks determine selection."
        )
    if state.get("replayed"):
        lines += ["Offline replay matched decisions and numerical evidence.", ""]
    if state["frozen"]:
        lines += [f"**Frozen experiment · {state['frozen']}**", equation(state), ""]
    if final:
        lines += [
            f"**E{final['evidence']} · final test · {final['result']['effect']}**",
            final["result"]["finding"],
            f"{final['result']['excluded']} incomplete or repeated rows excluded.",
            "",
        ]
    if state["rounds"]:
        lines += ["### Training experiments", ""]
    for i, item in enumerate(state["rounds"], 1):
        result = item["result"]
        lines += [
            f"**Round {i} · E{item['evidence']} · {item['choice']} · {text(item['label'])} · {result['effect']}**",
            text(item["proposal"]),
            result["finding"],
        ]
        if result["folds"]:
            lines.append(
                "Block gains · "
                + " / ".join(
                    "undefined" if f["gain"] is None else f"{f['gain']:.2%}"
                    for f in result["folds"]
                )
            )
        lines += [
            f"Critique · {text(item['decision'])} · {text(item['critique'])}",
        ]
        if i < len(state["rounds"]) or state["state"] == "searching":
            lines.append(f"Next priority · {item['direction']}")
        if item["fallback"]:
            lines.append("A model attempt failed. The built-in rule supplied the missing decision.")
        lines.append("")
    lines.append(
        "Training results guide selection. Only the frozen test measures withheld performance. No causal or novelty claim."
    )
    return "\n\n".join(line for line in lines if line)


def report(db):
    return [render(load(db)[1]), ""] if exists(db) else []


def export(db, folder):
    if exists(db):
        (folder / "loop.json").write_text(
            json.dumps(load(db)[1], indent=2, allow_nan=False), encoding="utf-8"
        )


def output(db, args, state):
    result = dict(state, notebook=str(args.database))
    if args.usage:
        if not state["campaign"]:
            raise ValueError("this loop did not request model calls")
        run = campaign.load(db, state["campaign"])
        result["usage_report"] = agent_reports.single(args.database, run, args.usage == "full")
    if args.json:
        return json.dumps(result, indent=2, allow_nan=False)
    lines = [render(state), f"Notebook · {args.database}"]
    if state["state"] != "complete":
        import shlex

        lines.append(f"Continue with ./eql {shlex.quote(str(args.database))} loop --resume")
    if args.usage:
        lines.append(agent_reports.render(result["usage_report"]))
    return "\n\n".join(lines)


def execute(db, args):
    if args.steps and not args.resume:
        raise ValueError("--steps requires --resume on a saved loop")
    if args.resume:
        with campaign.exclusive(args.database), campaign.pause_on_interrupt() as stop:
            sample, state = load(db)
            if args.usage and not state["campaign"]:
                raise ValueError("this loop did not request model calls")
            if state["state"] != "complete":
                replay(db, sample, state)
                advance(db, args, sample, state, stop)
    else:
        db.execute("BEGIN")
        sample, state = load(db)
        if args.replay:
            replay(db, sample, state)
            state["replayed"] = True
    return output(db, args, state)


def start(args, create):
    if not 2 <= args.budget <= 20 or not 0 < args.min_gain <= 1 or not 1 <= args.min_test <= 1024:
        raise ValueError("choose 2–20 checks, 0 < --min-gain ≤ 1 and 1–1024 for --min-test")
    if "://" in args.source:
        raise ValueError("register the remote source with data add before starting a loop")
    if args.database and args.database.exists():
        raise ValueError("choose a new notebook or use NOTEBOOK loop --resume")
    sample = exploration_stats.sample(args)
    spec = stats.prepare(sample)
    if getattr(args, "memory", False):
        import scientific_memory

        hints = scientific_memory.hints(spec)
    config = loop_agents.settings(args)
    limit = min(args.budget - 1, config["max_calls"] // 2) if config else args.budget - 1
    args.question = (
        f"Which model predicts {prior_art.text(sample['names'][spec['target']])} on withheld data?"
    )
    args.scope = (
        "Choose among linear, quadratic and two-input additive models using training data alone."
    )
    args.success = f"Beat the training-mean RMSE by at least {args.min_gain:.2%} on at least {args.min_test} distinct withheld rows."
    if not args.database:
        workspace.state_dir().mkdir(exist_ok=True)
        args.database = (
            Path(tempfile.mkdtemp(dir=workspace.state_dir(), prefix="loop-")) / "notebook.sqlite"
        )
    create(args)
    with (
        closing(sqlite3.connect(args.database)) as db,
        campaign.exclusive(args.database),
        campaign.pause_on_interrupt() as stop,
    ):
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys=ON")
        with db:
            db.execute("BEGIN IMMEDIATE")
            db.execute(
                "CREATE TABLE experiment_loop(id INTEGER PRIMARY KEY,sample TEXT,state TEXT,checksum TEXT)"
            )
            number = loop_agents.start(db, config) if config else None
            state = {
                "origin": sample["origin"],
                "names": spec["names"],
                "target": spec["names"][spec["target"]],
                "candidates": stats.candidates(spec),
                "train": len(spec["train"]),
                "test": len(sample["test"]),
                "min_test": args.min_test,
                "min_gain": args.min_gain,
                "budget": args.budget,
                "limit": limit,
                "campaign": number,
                "rounds": [],
                "frozen": None,
                "final": None,
                "state": "searching",
                "reason": "Ready for the first training experiment.",
            }
            if config and "selection" in config:
                state["selection"] = config["selection"]
            if getattr(args, "memory", False):
                state["training_hints"] = hints
            store(db, sample, state)
        prior_art.progress(f"Notebook · {args.database}")
        args.resume = False
        advance(db, args, sample, state, stop)
        return output(db, args, state)
