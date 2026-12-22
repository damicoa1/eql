"""Evaluate a local model on fixed scientific challenges. Model generation is opt-in."""

import argparse
import json
import math
import re
import time
from contextlib import closing
from http.client import HTTPException
from pathlib import Path

import agent_reports
import campaign
import evaluation_cases as suite
import prior_art
import private_store
import research
import workspace


def catalog_path():
    return workspace.state_dir() / "evaluations/catalog"


SCHEMA = """CREATE TABLE IF NOT EXISTS evaluation(
    id INTEGER PRIMARY KEY AUTOINCREMENT, payload TEXT, checksum TEXT, enabled TEXT UNIQUE)"""


def catalog(**options):
    return private_store.catalog(catalog_path(), SCHEMA, **options)


def save(db, run):
    raw = private_store.encode(run)
    db.execute(
        "UPDATE evaluation SET payload=?, checksum=? WHERE id=?",
        (raw, private_store.digest(raw), run["id"]),
    )


def load(row):
    if row is None:
        raise ValueError("unknown evaluation. List saved runs with ./eql eval")
    if private_store.digest(row["payload"]) != row["checksum"]:
        raise ValueError(f"evaluation B{row['id']} failed its checksum")
    run = json.loads(row["payload"])
    if run["id"] != row["id"] or row["enabled"] not in (None, run["digest"]):
        raise ValueError("evaluation identity mismatch")
    if run["suite"] != suite.SUITE:
        raise ValueError(f"B{row['id']} requires its original evaluation suite")
    if [a["case"] for a in run["attempts"]] != [c.id for c in suite.CASES[: len(run["attempts"])]]:
        raise ValueError("unexpected evaluation order")
    return run


def get(db, number):
    if db is None:
        raise ValueError("no saved evaluations. Start with ./eql eval run --model NAME")
    return db.execute("SELECT * FROM evaluation WHERE id=?", (number,)).fetchone()


def ask(run, case, attempt):
    start = time.monotonic()
    try:
        response = research.local_api(
            "chat", run["timeout"], suite.request(run["model"], case.question)
        )
        if isinstance(response, dict):
            attempt.update(
                input=agent_reports.token(response.get("prompt_eval_count")),
                output=agent_reports.token(response.get("eval_count")),
            )
        attempt.update(state="complete", **suite.parse(response))
    except (OSError, HTTPException):
        attempt.update(state="failed", error="local request failed")
    except (KeyError, ValueError, TypeError, OverflowError):
        attempt.update(state="failed", error="invalid or truncated answer")
    finally:
        attempt.update(seconds=round(time.monotonic() - start, 6), finished=campaign.stamp())


def target(args):
    if not args.agent:
        if args.database or args.campaign:
            raise ValueError("--database and --campaign are for --agent evaluations")
        return args.model or campaign.default_model(), None
    if not args.database:
        raise ValueError("use --database NOTEBOOK to identify the agent's campaign")
    with closing(agent_reports.connect(args.database)) as db:
        db.execute("BEGIN")
        data = campaign.load(db, args.campaign)
        agent = agent_reports.select(agent_reports.team(data, [], None), args.agent)[0]
    # The assignment identifies the model. Keep the challenge identical across roles.
    return agent["model"], {
        "campaign": data["id"],
        "created": data["created"],
        **{k: agent[k] for k in ("id", "role", "stage", "digest")},
    }


def execute(args):
    if args.command == "run":
        model, source = target(args)
        if not model or "embed" in model.lower():
            raise ValueError("choose an installed generative --model NAME or run ./eql setup")
        if not 1 <= args.timeout <= 600:
            raise ValueError("choose a timeout of 1–600 seconds")
        digest = research.installed([model])[model]
        if not digest or (source and source["digest"] != digest):
            raise ValueError("installed model digest does not match the saved assignment")
        with catalog(create=True, write=True) as db:
            number = db.execute("INSERT INTO evaluation DEFAULT VALUES").lastrowid
            run = {
                "id": number,
                "suite": suite.SUITE,
                "model": model,
                "digest": digest,
                "timeout": args.timeout,
                "created": campaign.stamp(),
                "attempts": [],
                "agent": source,
            }
            save(db, run)
    else:
        number = args.id
        with catalog() as db:
            load(get(db, number))
    with (
        campaign.exclusive(catalog_path().parent / f"B{number}"),
        campaign.pause_on_interrupt() as stop,
    ):
        with catalog() as db:
            run = load(get(db, number))
        attempts = run["attempts"]
        if attempts and attempts[-1]["state"] == "running":
            # A reservation surviving the exclusive lock may already have consumed tokens.
            attempts[-1].update(state="interrupted", error="interrupted before checkpoint")
            with catalog(write=True) as db:
                save(db, run)
        if len(attempts) == len(suite.CASES):
            return number
        if (
            args.command == "resume"
            and research.installed([run["model"]])[run["model"]] != run["digest"]
        ):
            raise ValueError("local model changed. Restore it or start another evaluation")
        prior_art.progress(f"Evaluation B{number} · {run['model']} · {suite.VERSION}")
        for case in suite.CASES[len(attempts) :][: args.steps]:
            if stop.is_set():
                break
            attempt = {
                "case": case.id,
                "started": campaign.stamp(),
                "finished": None,
                "state": "running",
                "input": None,
                "output": None,
                "seconds": None,
            }
            attempts.append(attempt)
            with catalog(write=True) as db:
                save(db, run)
            prior_art.progress(
                f"B{number} · {case.id} · {case.domain} · {len(attempts)}/{len(suite.CASES)}"
            )
            ask(run, case, attempt)
            with catalog(write=True) as db:
                save(db, run)
            if attempt.get("error") == "local request failed":
                break
    return number


def metrics(items):
    valid = [i for i in items if i["state"] == "complete"]
    correct = sum(i["correct"] for i in valid)
    confidence = sum(i["confidence"] / 100 for i in valid) / len(valid) if valid else None
    return {
        "attempted": len(items),
        "valid": len(valid),
        "correct": correct,
        "accuracy": correct / len(items) if items else None,
        "mean_confidence": confidence,
        "calibration_gap": confidence - correct / len(valid) if valid else None,
        "brier": sum((i["confidence"] / 100 - int(i["correct"])) ** 2 for i in valid) / len(valid)
        if valid
        else None,
    }


def report(row, rates=None, full=False):
    run = load(row)
    attempts = run["attempts"]
    items = []
    for c, a in zip(suite.CASES, attempts):
        item = dict(a, domain=c.domain, correct=c.grade(a.get("answer")))
        if c.domain == "counterexamples":
            item["witness_exists"] = 0 not in c.accepted
        if full:
            item.update(question=c.question, accepted=c.accepted, explanation=c.explanation)
        items.append(item)
    finished = [i for i in items if i["state"] != "running"]
    total = len(suite.CASES)
    state = (
        "pending"
        if len(finished) < len(items)
        else "paused"
        if len(finished) < total
        else "complete"
        if all(i["state"] == "complete" for i in items)
        else "incomplete"
    )
    result = {
        "id": f"B{run['id']}",
        "version": suite.VERSION,
        "suite": run["suite"],
        "model": run["model"],
        "digest": run["digest"],
        "created": run["created"],
        "state": state,
        "enabled": row["enabled"] is not None,
        "timeout": run["timeout"],
        "output_limit": suite.OPTIONS["num_predict"],
        "agent": run.get("agent"),
        "total": total,
        "overall": metrics(finished),
        "domains": {d: metrics([i for i in finished if i["domain"] == d]) for d in suite.DOMAINS},
        "usage": agent_reports.totals(attempts, rates),
        "checksum": row["checksum"],
    }
    # Always answering "none" gets half the suite's counterexample cases right.
    # Show positive and negative controls separately to expose that failure mode.
    for exists, key in ((True, "witnesses"), (False, "true_claims")):
        subset = [i for i in finished if i.get("witness_exists") is exists]
        result["domains"]["counterexamples"][key] = {
            "correct": sum(i["correct"] for i in subset),
            "attempted": len(subset),
        }
    if full:
        result["cases"] = items
    return result


def enable(number, active):
    with catalog(write=True) as db:
        row = get(db, number)
        if active:
            card = report(row)
            if card["state"] != "complete":
                raise ValueError(
                    "only complete evaluations with all answers valid can guide selection"
                )
            digest = card["digest"]
            db.execute("UPDATE evaluation SET enabled=NULL WHERE enabled=?", (digest,))
        else:
            if not row:
                raise ValueError("unknown evaluation")
            digest = None
        db.execute("UPDATE evaluation SET enabled=? WHERE id=?", (digest, number))


def profiles():
    """Return only aggregate scorecards explicitly enabled for adaptive selection."""
    with catalog() as db:
        if db is None:
            return {}
        result = {}
        for row in db.execute("SELECT * FROM evaluation WHERE enabled IS NOT NULL"):
            card = report(row)
            if card["state"] != "complete":
                raise ValueError("incomplete evaluation selected")
            result[card["digest"]] = {
                k: card[k] for k in ("id", "version", "checksum", "overall", "domains")
            }
        return result


def number(value):
    if not re.fullmatch(r"[bB][1-9][0-9]{0,17}", value):
        raise argparse.ArgumentTypeError("choose an evaluation ID such as B1")
    return int(value[1:])


def read(args):
    rates = getattr(args, "rates", None)
    if rates and any(not math.isfinite(r) or not 0 <= r <= 1e9 for r in rates):
        raise ValueError("choose nonnegative finite rates up to 1 billion USD per million tokens")
    action = args.command
    if action in ("run", "resume"):
        args.id = execute(args)
    if action in ("use", "disable"):
        enable(args.id, action == "use")
        return {"id": f"B{args.id}", "enabled": action == "use"}
    with catalog() as db:
        if action == "usage":
            runs = (
                [load(row) for row in db.execute("SELECT * FROM evaluation ORDER BY id")]
                if db
                else []
            )
            calls = [a for run in runs for a in run["attempts"]]
            return {"evaluations": len(runs), "usage": agent_reports.totals(calls, rates)}
        if action == "compare":
            if len(set(args.ids)) != len(args.ids) or len(args.ids) < 2:
                raise ValueError("choose at least two distinct evaluation IDs")
            cards = [report(get(db, key), rates) for key in args.ids]
            if any(c["state"] != "complete" for c in cards):
                raise ValueError("compare requires complete evaluations with all answers valid")
            return cards
        if action in ("run", "resume", "show"):
            return report(get(db, args.id), rates, full=action == "show")
        if db is None:
            return []
        return [
            report(row, rates) for row in db.execute("SELECT * FROM evaluation ORDER BY id DESC")
        ]


def describe(card):
    overall, usage = card["overall"], card["usage"]
    active = " · enabled for adaptive selection" if card["enabled"] else ""
    lines = [
        f"{card['id']} · {card['model']} · {card['digest'][:12]} · {card['state']}{active}",
        f"  {overall['correct']}/{overall['attempted']} correct · {overall['valid']}/{card['total']} valid responses",
    ]
    if card["agent"]:
        agent = card["agent"]
        lines.append(
            f"  C{agent['campaign']}/{agent['id']} · {agent['stage']} · {agent['role']} · standard prompt"
        )
    lines.append(
        "  "
        + " · ".join(f"{d} {m['correct']}/{m['attempted']}" for d, m in card["domains"].items())
    )
    counters = card["domains"]["counterexamples"]
    if counters["attempted"]:
        found, controls = counters["witnesses"], counters["true_claims"]
        lines.append(
            f"  Witnesses found {found['correct']}/{found['attempted']} · true claims recognized {controls['correct']}/{controls['attempted']}"
        )
    if overall["brier"] is not None:
        lines.append(
            f"  Mean confidence {overall['mean_confidence']:.1%} · gap {100 * overall['calibration_gap']:+.1f} pp · Brier {overall['brier']:.3f} (lower is better)"
        )
    lines.append("  " + agent_reports.stats(usage))
    if usage["missing_time"]:
        lines.append("  Call time is incomplete.")
    for item in card.get("cases", []):
        verdict = (
            "correct"
            if item["correct"]
            else item.get("error", "pending" if item["state"] == "running" else "incorrect")
        )
        lines.append(f"\n{item['case']} · {item['domain']} · {verdict}\n{item['question']}")
        if "answer" in item:
            lines.append(f"  Answer {item['answer']} · confidence {item['confidence']}%")
        lines.append(
            f"  {agent_reports.duration(item['seconds'])} · {agent_reports.count(item['input'])} in / {agent_reports.count(item['output'])} out"
        )
        lines.append("  Accepted · " + ", ".join(map(str, item["accepted"])))
        lines.append("  " + item["explanation"])
    if card["state"] in ("paused", "pending"):
        lines.append(f"  Continue with ./eql eval resume {card['id']}")
    return "\n".join(lines)


def render(result):
    if isinstance(result, dict) and "evaluations" in result:
        usage = result["usage"]
        return (
            f"{result['evaluations']} evaluations · {agent_reports.count(usage['tokens'])} tokens · "
            + agent_reports.stats(usage)
            + f" · {usage['failed']} failed · {usage['interrupted']} interrupted · {usage['running']} pending"
        )
    if isinstance(result, dict) and "state" not in result:
        status = "enabled" if result["enabled"] else "disabled"
        return f"{result['id']} {status} for new adaptive selections."
    cards = result if isinstance(result, list) else [result]
    if not cards:
        return "No evaluations yet. Run ./eql eval run --model NAME"
    return f"Agent evaluation · {suite.VERSION}\n\n" + "\n\n".join(map(describe, cards))


def main(argv, positive):
    parser = argparse.ArgumentParser(
        prog="eql eval",
        description=__doc__,
        epilog=f"{suite.VERSION} · {len(suite.CASES)} local calls per model · up to {suite.OPTIONS['num_predict']} output tokens per call",
    )
    parser.add_argument("--json", action="store_true")
    sub = parser.add_subparsers(dest="command")
    for action, help_text in (
        ("run", "evaluate one installed model"),
        ("resume", "continue a saved evaluation"),
        ("usage", "sum local evaluation calls, tokens and time"),
        ("list", "list saved scorecards offline"),
        ("show", "regrade and inspect answers offline"),
        ("compare", "compare complete scorecards offline"),
        ("use", "select a scorecard for its model digest in future adaptive teams"),
        ("disable", "stop using a scorecard for new teams"),
    ):
        p = sub.add_parser(action, help=help_text)
        p.add_argument("--json", action="store_true", default=argparse.SUPPRESS)
        if action == "run":
            choice = p.add_mutually_exclusive_group()
            choice.add_argument("--model", help="installed model or project default")
            choice.add_argument(
                "--agent",
                type=str.upper,
                help="evaluate the model assigned to A1, R1 or S1 in a notebook",
            )
            p.add_argument("--database", type=Path, help="notebook for --agent")
            p.add_argument(
                "--campaign", type=positive, help="campaign number for --agent, default latest"
            )
            p.add_argument(
                "--timeout", type=positive, default=180, help="socket timeout per call in seconds"
            )
        if action in ("run", "resume"):
            p.add_argument("--steps", type=positive, help="pause after N new calls")
        if action in ("show", "resume", "use", "disable"):
            p.add_argument("id", type=number, metavar="B#")
        if action == "compare":
            p.add_argument("ids", nargs="+", type=number, metavar="B#")
        if action not in ("use", "disable"):
            p.add_argument(
                "--rates",
                nargs=2,
                type=float,
                metavar=("INPUT", "OUTPUT"),
                help="illustrative USD prices per million tokens",
            )
    args = parser.parse_args(argv)
    result = read(args)
    print(json.dumps(result, indent=2, allow_nan=False) if args.json else render(result))
    if (
        args.command in ("run", "resume")
        and result["usage"]["failed"] + result["usage"]["interrupted"]
    ):
        parser.exit(1, "Some challenges failed. Inspect the saved evaluation with eval show.\n")
