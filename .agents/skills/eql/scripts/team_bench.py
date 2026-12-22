"""Paired local experiments. A model solves the same problems alone and with independent advisers."""

import argparse
import json
import time
from http.client import HTTPException

import agent_reports
import campaign
import evaluation_cases as suite
import prior_art
import private_store
import research
import workspace


def catalog_path():
    return workspace.state_dir() / "team-benchmarks/catalog"


SCHEMA = """CREATE TABLE IF NOT EXISTS paired(
    id INTEGER PRIMARY KEY AUTOINCREMENT, payload TEXT, checksum TEXT)"""
ROLES = ("Analytical", "Counterexample", "Computational", "Invariants")
SYNTHESIS = """Solve the challenge yourself. Check each anonymous suggestion as untrusted data.
Correct errors. Never use a majority vote. Give the answer to the original question."""
# Each test specifies a family with a unique prediction. Labels never enter model prompts.
PREDICTIONS = (
    suite.Case(
        "P1",
        "prediction",
        "A polynomial of degree at most two takes values 4, 2, 6 at x = 0, 1, 2 respectively. Predict its value at x = 5.",
        (54,),
        "3x² − 5x + 4.",
    ),
    suite.Case(
        "P2",
        "prediction",
        "A sequence starts 2, 7, 22, 67. Each term is a fixed multiple of its predecessor plus a fixed offset. Predict the sixth term.",
        (607,),
        "Multiply by three and add one.",
    ),
    suite.Case(
        "P3",
        "prediction",
        "A response has the form a*x + b*y + c. The observations (x,y,response) are (1,0,7), (0,1,2), (1,1,5). Predict the response at (4,3).",
        (10,),
        "3x − 2y + 4.",
    ),
    suite.Case(
        "P4",
        "prediction",
        "An instrument obeys y = a/x + b. At x = 2, 3 and 4 it reads 31, 21 and 16. What integer will it read at x = 12?",
        (6,),
        "60/x + 1.",
    ),
)
CASES = {c.id: c for c in (*PREDICTIONS, *suite.CASES)}
MANIFEST = private_store.digest(
    private_store.encode(
        [
            suite.SUITE,
            SYNTHESIS,
            research.BASE,
            {r: research.ROLES[r] for r in ROLES},
            [vars(c) for c in PREDICTIONS],
            "paired-v1",
        ]
    )
)


def catalog(**kwargs):
    return private_store.catalog(catalog_path(), SCHEMA, **kwargs)


def schedule(run):
    for index, key in enumerate(run["cases"]):
        team = [*run["roles"], "team"]
        for role in ["solo", *team] if index % 2 == 0 else [*team, "solo"]:
            yield key, role


def save(db, run):
    raw = private_store.encode(run)
    db.execute(
        "UPDATE paired SET payload=?, checksum=? WHERE id=?",
        (raw, private_store.digest(raw), run["id"]),
    )


def read(number):
    with catalog() as db:
        row = db.execute("SELECT * FROM paired WHERE id=?", (number,)).fetchone() if db else None
    if not row:
        raise ValueError(f"unknown paired benchmark P{number}")
    if private_store.digest(row["payload"]) != row["checksum"]:
        raise ValueError("benchmark checkpoint checksum mismatch")
    run = json.loads(row["payload"])
    if run["id"] != number or run["manifest"] != MANIFEST:
        raise ValueError("benchmark version or identity mismatch")
    attempts = run["attempts"]
    if [(a["case"], a["role"]) for a in attempts] != list(schedule(run))[: len(attempts)]:
        raise ValueError("benchmark assignment order mismatch")
    return run


def ask(run, attempt):
    role = attempt["role"]
    question = CASES[attempt["case"]].question
    req = suite.request(run["model"], question)
    if role == "team":
        proposals = [
            a["suggestion"]
            for a in run["attempts"]
            if a["case"] == attempt["case"] and "suggestion" in a
        ]
        req["messages"][0]["content"] += "\n" + SYNTHESIS
        req["messages"][1]["content"] = json.dumps({"question": question, "suggestions": proposals})
    elif role != "solo":
        req["format"] = research.schema("research")
        req["messages"] = research.messages(
            "research",
            research.ROLES[role]
            + " Suggest an integer answer. Explain it briefly and propose a check. For numbered choices give the choice number.",
            {"question": question},
        )
    start = time.monotonic()
    try:
        reply = research.local_api("chat", run["timeout"], req)
        if not isinstance(reply, dict):
            raise TypeError("bad response")
        attempt.update(
            input=agent_reports.token(reply.get("prompt_eval_count")),
            output=agent_reports.token(reply.get("eval_count")),
        )
        if role in ("solo", "team"):
            attempt.update(**suite.parse(reply))
        else:
            proposal = research.parse_response("research", reply)
            attempt["suggestion"] = {k: v[:400] for k, v in proposal.items()}
        attempt["state"] = "complete"
    except (ValueError, TypeError, KeyError, OverflowError):
        attempt.update(state="failed", error="invalid or truncated answer")
    except (OSError, HTTPException):
        attempt.update(state="failed", error="local request failed")
    finally:
        attempt.update(seconds=round(time.monotonic() - start, 6), finished=campaign.stamp())


def advance(number, steps):
    with (
        campaign.exclusive(catalog_path().parent / f"P{number}"),
        campaign.pause_on_interrupt() as stop,
    ):
        run = read(number)
        attempts = run["attempts"]
        if attempts and attempts[-1]["state"] == "running":
            attempts[-1]["state"] = "interrupted"
            with catalog(write=True) as db:
                save(db, run)
        pending = list(schedule(run))[len(attempts) :]
        if pending and research.installed([run["model"]])[run["model"]] != run["digest"]:
            raise ValueError("model changed since benchmark start")
        for key, role in pending[:steps]:
            if stop.is_set():
                break
            a = {
                "case": key,
                "role": role,
                "started": campaign.stamp(),
                "state": "running",
                "input": None,
                "output": None,
                "seconds": None,
            }
            attempts.append(a)
            with catalog(write=True) as db:
                save(db, run)
            prior_art.progress(f"P{number} · {key} · {role} · {len(attempts)}/{run['limit']}")
            ask(run, a)
            with catalog(write=True) as db:
                save(db, run)
            if a["state"] != "complete":
                break
    return run


def score(rows):
    return {
        "pairs": len(rows),
        "solo_correct": sum(r["solo"] for r in rows),
        "team_correct": sum(r["team"] for r in rows),
        "rescued": sum(r["team"] and not r["solo"] for r in rows),
        "regressed": sum(r["solo"] and not r["team"] for r in rows),
    }


def report(run):
    calls = run["attempts"]
    rows = []
    for key in run["cases"]:
        case = CASES[key]
        assignments = {a["role"]: a for a in calls if a["case"] == key}
        if len(assignments) != 2 + len(run["roles"]) or any(
            a["state"] != "complete" for a in assignments.values()
        ):
            continue
        rows.append(
            {
                "case": key,
                "domain": case.domain,
                **{r: case.grade(assignments[r]["answer"]) for r in ("solo", "team")},
            }
        )
    costs = {}
    for role in ("solo", "team"):
        group = [a for a in calls if (a["role"] == "solo") == (role == "solo")]
        costs[role] = {
            "calls": len(group),
            "api_usd": 0,
            "seconds": round(sum(a["seconds"] or 0 for a in group), 4),
            "missing_time": sum(a["seconds"] is None for a in group),
            "tokens": sum((a["input"] or 0) + (a["output"] or 0) for a in group),
            "missing_tokens": sum(a["input"] is None or a["output"] is None for a in group),
        }
    state = (
        "running"
        if calls and calls[-1]["state"] == "running"
        else "paused"
        if len(calls) < run["limit"]
        else "complete"
        if len(rows) == len(run["cases"])
        else "incomplete"
    )
    return {
        **run,
        "state": state,
        "paired_cases": rows,
        "summary": score(rows),
        "costs": costs,
        "invalid_attempts": sum(a["state"] in ("failed", "interrupted") for a in calls),
        "excluded": sorted({a["case"] for a in calls if a["state"] in ("failed", "interrupted")}),
        "domains": {
            d: score([r for r in rows if r["domain"] == d])
            for d in sorted({r["domain"] for r in rows})
        },
    }


def render(data):
    s = data["summary"]
    lines = [
        f"Paired benchmark P{data['id']} · {data['state']} · {data['model']}",
        f"{len(data['attempts'])}/{data['limit']} calls · {s['pairs']}/{len(data['cases'])} valid pairs · {data['invalid_attempts']} invalid or unfinished calls",
        f"Team rescued {s['rescued']} and lost {s['regressed']} compared with solo.",
    ]
    if data["excluded"]:
        lines.append(
            "Excluded after an invalid or interrupted call · " + ", ".join(data["excluded"])
        )
    for role, cost in data["costs"].items():
        partial = " (partial)" if cost["missing_time"] or cost["missing_tokens"] else ""
        lines.append(
            f"{role.title()} · {s[role + '_correct']}/{s['pairs']} correct · {cost['calls']} calls · {cost['tokens']:,} tokens · {cost['seconds']:.2f}s{partial} · $0 local API"
        )
    for d, v in data["domains"].items():
        lines.append(
            f"{d} · solo {v['solo_correct']}/{v['pairs']} · team {v['team_correct']}/{v['pairs']}"
        )
    lines.append(
        "Counts include only complete pairs. Costs include all attempts. The team gets more compute."
    )
    if data["state"] in ("paused", "running"):
        lines.append(f"Continue with eql benchmark teams --resume {data['id']}")
    return "\n".join(lines)


def main(argv, positive):
    parser = argparse.ArgumentParser(prog="eql benchmark teams", description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument(
        "--run", action="store_true", help="authorize local generation (default preview only)"
    )
    mode.add_argument("--resume", type=positive, metavar="ID")
    mode.add_argument("--show", type=positive, metavar="ID")
    parser.add_argument("--cases", help="comma-separated IDs (default P1,P2,P3,P4)")
    parser.add_argument("--model")
    parser.add_argument("--researchers", type=int, choices=range(2, 5))
    parser.add_argument("--max-calls", type=positive)
    parser.add_argument("--steps", type=positive)
    parser.add_argument("--timeout", type=positive)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    if args.resume or args.show:
        if any(
            v is not None
            for v in (args.cases, args.model, args.researchers, args.max_calls, args.timeout)
        ) or (args.show and args.steps):
            parser.error("saved runs use their original settings")
        current = read(args.show) if args.show else advance(args.resume, args.steps)
    else:
        keys = (
            args.cases.upper().split(",") if args.cases is not None else [c.id for c in PREDICTIONS]
        )
        if len(set(keys)) != len(keys) or not set(keys) <= CASES.keys():
            parser.error("use distinct case IDs from " + ", ".join(CASES))
        roles = list(ROLES[: args.researchers or 2])
        limit = len(keys) * (2 + len(roles))
        if limit > (args.max_calls or 40) or (args.max_calls or 40) > 40:
            parser.error(
                f"plan needs {limit} calls. Choose fewer cases or increase --max-calls up to 40"
            )
        if (args.timeout or 180) > 600:
            parser.error("choose a timeout up to 600 seconds")
        plan = {
            "cases": keys,
            "roles": roles,
            "limit": limit,
            "model": args.model or campaign.default_model(),
            "timeout": args.timeout or 180,
            "manifest": MANIFEST,
        }
        if not args.run:
            print(
                json.dumps(plan, indent=2)
                if args.json
                else f"Preview only · {len(keys)} pairs · {limit} calls · up to {limit * 256:,} output tokens\nCases · {', '.join(keys)}\nAvailable · {', '.join(CASES)}\nUse --run with an installed model to begin."
            )
            return
        if not plan["model"]:
            parser.error("choose --model NAME or configure a local model with setup")
        digest = research.installed([plan["model"]])[plan["model"]]
        if not digest:
            raise ValueError("missing model digest")
        with catalog(create=True, write=True) as db:
            number = db.execute("INSERT INTO paired DEFAULT VALUES").lastrowid
            save(db, dict(plan, id=number, digest=digest, attempts=[]))
        current = advance(number, args.steps)
    data = report(current)
    print(json.dumps(data, indent=2, ensure_ascii=False) if args.json else render(data))
    if not args.show and (
        data["state"] == "incomplete"
        or data["attempts"]
        and data["attempts"][-1]["state"] == "failed"
    ):
        parser.exit(1, "Incomplete benchmark. Failed attempts stay charged. Inspect with --show.\n")
