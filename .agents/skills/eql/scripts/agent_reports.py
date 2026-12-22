"""Offline campaign inspection. Each role in each stage has its own identity."""

import argparse
import hashlib
import json
import math
import os
import sqlite3
import sys
import tempfile
import time
from collections import defaultdict
from contextlib import closing
from datetime import datetime
from pathlib import Path

import campaign
import red_team
import research
import tournament
import workspace
from papers import clean

COMMANDS = {
    "usage": "sum campaign tokens, time and API charges",
    "agents": "list researchers, referees and coordinator",
    "agent": "inspect one assignment and its history",
    "logs": "show a campaign timeline",
    "rate": "record a private assessment of a completed assignment",
}


def options(parser, name, positive, standalone=False):
    parser.set_defaults(action=name)
    if standalone:
        parser.add_argument(
            "--database",
            type=Path,
            required=name == "rate",
            help="one notebook (default searches the project directory)",
        )
    parser.add_argument(
        "--campaign", type=positive, help="campaign number within a specified notebook"
    )
    if name in ("agent", "rate"):
        parser.add_argument(
            "agent", type=str.upper, help="agent ID, e.g. A1, B1, G2-B1, R1, RT1 or S1"
        )
    if name == "agents":
        parser.add_argument(
            "--watch",
            action="store_true",
            help="refresh the same campaign every two seconds while active",
        )
    if name == "logs":
        parser.add_argument("--agent", type=str.upper, help="limit events to one ID")
    if name == "rate":
        parser.add_argument(
            "score", type=int, choices=range(1, 6), help="usefulness, 1 (poor) to 5 (excellent)"
        )
        parser.add_argument("--note", required=True, help="why you chose this score")
        parser.add_argument("--evidence", type=positive, help="related notebook evidence number")
    else:
        style = parser.add_mutually_exclusive_group()
        style.add_argument(
            "--brief",
            action="store_false",
            dest="full",
            default=False,
            help="compact report (default)",
        )
        style.add_argument(
            "--full", action="store_true", help="include detail (logs include saved model output)"
        )
        parser.add_argument(
            "--rates",
            type=float,
            nargs=2,
            metavar=("INPUT", "OUTPUT"),
            help="estimate USD at these prices per million input and output tokens",
        )
    parser.add_argument("--json", action="store_true")


def setup(argv):
    parser = argparse.ArgumentParser(
        prog="eql setup",
        description="List local models or choose a project default for agent campaigns.",
    )
    parser.add_argument(
        "--model", help="save an installed local Ollama model as the project default"
    )
    args = parser.parse_args(argv)
    path = campaign.model_file()
    if args.model:
        research.installed([args.model])
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(mode="w", dir=path.parent, delete=False) as tmp:
            tmp.write(args.model + "\n")
        os.replace(tmp.name, path)
        return f"Campaign default · {args.model} · {path}"
    models = research.available_models()
    default = workspace.setting("EQL_MODEL") or (
        path.read_text().strip() if path.is_file() else None
    )
    return "\n".join(
        [
            "Local Ollama models",
            *[f"  {clean(m)}" for m in sorted(models)],
            "Campaign default · " + clean(default or "unset"),
            "Choose one with ./eql setup --model NAME"
            if models
            else "No local models found. Install a local Ollama model first.",
        ]
    )


def ratings(db, number):
    if not db.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='agent_rating'"
    ).fetchone():
        return []
    return [
        dict(r)
        for r in db.execute(
            "SELECT agent,score,note,evidence,created FROM agent_rating WHERE campaign=? ORDER BY id",
            (number,),
        )
    ]


def rating(args):
    note = clean(args.note)
    if not note or len(note) > 1000:
        raise ValueError("provide a rating note of 1–1000 characters")
    path = args.database
    with campaign.exclusive(path), closing(connect(path, write=True)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        data = campaign.load(db, args.campaign)
        agent = select(team(data, [], None), args.agent)[0]
        if agent["state"] != "complete":
            raise ValueError("rate a completed assignment")
        if (
            args.evidence
            and not db.execute("SELECT 1 FROM evidence WHERE id=?", (args.evidence,)).fetchone()
        ):
            raise ValueError("unknown evidence number")
        db.execute("""CREATE TABLE IF NOT EXISTS agent_rating(
            id INTEGER PRIMARY KEY, campaign INTEGER NOT NULL REFERENCES campaign,agent TEXT NOT NULL,
            score INTEGER NOT NULL CHECK(score BETWEEN 1 AND 5),note TEXT NOT NULL,
            evidence INTEGER REFERENCES evidence,created TEXT NOT NULL)""")
        entry = {
            "campaign": data["id"],
            "agent": args.agent,
            "score": args.score,
            "note": note,
            "evidence": args.evidence,
            "created": campaign.stamp(),
        }
        db.execute(
            """INSERT INTO agent_rating(campaign,agent,score,note,evidence,created)
                      VALUES(:campaign,:agent,:score,:note,:evidence,:created)""",
            entry,
        )
    return (
        json.dumps(entry, indent=2)
        if args.json
        else f"C{data['id']} · {args.agent} · recorded {args.score}/5"
    )


def connect(path, write=False):
    if not path.is_file():
        raise ValueError(f"notebook missing · {path}")
    if path.is_symlink() or path.stat().st_nlink != 1:
        raise ValueError("choose a regular notebook without links")
    mode = "rw" if write else "ro"
    db = sqlite3.connect(path.resolve().as_uri() + "?mode=" + mode, uri=True, timeout=1)
    try:
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA trusted_schema=OFF")
        db.execute("PRAGMA foreign_keys=ON")
        if db.execute("PRAGMA user_version").fetchone()[0] != 1:
            raise ValueError("unrecognized notebook version")
        return db
    except Exception:
        db.close()
        raise


def notebooks(path):
    if path:
        yield path
        return
    for root, _, files in os.walk(workspace.state_dir(), followlinks=False):
        for name in sorted(files):
            p = Path(root) / name
            if (
                p.suffix.lower() in {".db", ".sqlite", ".sqlite3"}
                and not p.is_symlink()
                and p.is_file()
            ):
                yield p


def history(path, number):
    # Backups of identical runs should not multiply the total. Keep divergent runs separate.
    unique = {}
    skipped = []
    copies = 0
    for file in notebooks(path):
        try:
            with closing(connect(file)) as db:
                db.execute("BEGIN")
                if not campaign.exists(db):
                    if number:
                        raise ValueError("no campaigns in notebook")
                    continue
                ids = (
                    [number]
                    if number
                    else [r[0] for r in db.execute("SELECT id FROM campaign ORDER BY id")]
                )
                for cid in ids:
                    data = campaign.load(db, cid)
                    fingerprint = hashlib.sha256(json.dumps(data, sort_keys=True).encode()).digest()
                    reviews = ratings(db, cid)
                    if fingerprint in unique:
                        copies += 1
                        if len(unique[fingerprint][2]) >= len(reviews):
                            continue
                    unique[fingerprint] = (file, data, reviews)
        except (OSError, sqlite3.Error, ValueError, TypeError, KeyError) as exc:
            if path:
                raise ValueError(f"{file} · {exc}") from exc
            skipped.append(str(file))
    return (
        sorted(
            unique.values(), key=lambda x: (x[1]["created"], x[1]["id"], str(x[0])), reverse=True
        ),
        copies,
        skipped,
    )


def token(value):
    return value if type(value) is int and value >= 0 else None


def attempt(row, data):
    start, end = row["started"], row["finished"]
    interrupted = row["error"] == "Interrupted before checkpoint" or (
        not end and data["state"] == "interrupted"
    )
    seconds = None
    if end and not interrupted:
        elapsed = (datetime.fromisoformat(end) - datetime.fromisoformat(start)).total_seconds()
        if elapsed >= 0:
            seconds = elapsed
    status = (
        "interrupted"
        if interrupted
        else "running"
        if not end
        else "failed"
        if row["error"]
        else "complete"
    )
    usage = row["usage"] or {}
    return {
        "id": row["id"],
        "state": status,
        "started": start,
        "finished": end,
        "seconds": seconds,
        "input": token(usage.get("prompt_eval_count")),
        "output": token(usage.get("eval_count")),
        "error": row["error"],
        "result": row["output"],
    }


def active_seconds(calls):
    """Union of timed calls. Exclude pauses and count overlaps only once."""
    intervals = sorted(
        (datetime.fromisoformat(c["started"]), datetime.fromisoformat(c["finished"]))
        for c in calls
        if c["seconds"] is not None
    )
    if not intervals:
        return None if calls else 0
    elapsed = 0
    until = intervals[0][0]
    for start, end in intervals:
        if end > until:
            elapsed += (end - max(until, start)).total_seconds()
            until = end
    return elapsed


def totals(calls, rates):
    def subtotal(key):
        known = [c[key] for c in calls if c[key] is not None]
        return sum(known) if known or not calls else None

    inp, out = subtotal("input"), subtotal("output")
    tokens = None if inp is None and out is None else (inp or 0) + (out or 0)
    missing = sum(c["input"] is None or c["output"] is None for c in calls)
    result = {
        "calls": len(calls),
        "failed": sum(c["state"] == "failed" for c in calls),
        "interrupted": sum(c["state"] == "interrupted" for c in calls),
        "running": sum(c["state"] == "running" for c in calls),
        "input_tokens": inp,
        "output_tokens": out,
        "tokens": tokens,
        "incomplete_usage": missing,
        "call_seconds": subtotal("seconds"),
        "active_seconds": active_seconds(calls),
        "missing_time": sum(c["seconds"] is None for c in calls),
        "api_usd": 0,
    }
    if rates:
        result["estimate_usd"] = None if missing else (inp * rates[0] + out * rates[1]) / 1e6
    return result


def team(data, reviews, rates):
    cfg = data["settings"]
    roles = data["memory"]["roles"]
    agents = []
    for generation, stage, role in campaign.schedule(data):
        if stage == "research":
            key = f"A{roles.index(role) + 1}"
            task = (
                tournament.proposal(data["memory"], role)
                if "tournament" in data
                else research.roles(data["memory"])[role]
            )
        elif stage == tournament.ENTRY:
            key = f"B{roles.index(role) + 1}"
            task = tournament.TASK
        elif stage == "review":
            key = f"R{roles.index(role) + 1}"
            if "tournament" in data:
                task = f"Challenge T{roles.index(tournament.opponent(roles, role)) + 1} and test its submission."
            else:
                task = f"Challenge A{roles.index(role) + 1} and recompute the decisive step."
        elif stage == red_team.STAGE:
            key = f"RT{data['memory']['red_team']['roles'].index(role) + 1}"
            task = red_team.TASKS[role]
        else:
            key = "S1"
            task = "Compare proposals and objections and recommend the next independent test."
        if generation:
            key = f"G{generation}-{key}"
        route = campaign.assignment(cfg, stage, role)
        model = route["model"]
        calls = [
            attempt(a, data)
            for a in data["attempts"]
            if (a.get("generation"), a["stage"], a["role"]) == (generation, stage, role)
        ]
        state = calls[-1]["state"] if calls else "queued"
        team = {"generation": generation} if generation else {}
        reviewed_by = role
        if "tournament" in data and role in roles:
            team["team"] = tournament.team_id(roles.index(role))
            if stage == "review":
                team["challenges"] = tournament.team_id(
                    roles.index(tournament.opponent(roles, role))
                )
            else:
                reviewed_by = roles[roles.index(role) - 1]
        review = next(
            (
                a["output"]["decision"]
                for a in data["attempts"]
                if a.get("generation") == generation
                and a["role"] == reviewed_by
                and a["stage"] in ("review", red_team.STAGE)
                and a["output"]
            ),
            None,
        )
        agents.append(
            {
                "id": key,
                **team,
                "stage": stage,
                "role": role,
                "task": task,
                "state": state,
                "provider": "ollama-local",
                "model": model,
                "digest": cfg["digests"].get(model),
                "timeout_seconds": cfg["timeout"],
                "output_limit": route["tokens"],
                **(
                    {"selection_reason": route["reason"], "selection_score": route["score"]}
                    if "reason" in route
                    else {}
                ),
                **({"evaluation": route["evaluation"]} if "evaluation" in route else {}),
                "review_decision": review,
                "ratings": [r for r in reviews if r["agent"] == key],
                "usage": totals(calls, rates),
                "attempts": calls,
            }
        )
    return agents


def select(agents, key):
    selected = [a for a in agents if not key or a["id"] == key]
    if not selected:
        raise ValueError("unknown agent. List assignments with agents")
    return selected


def summarize(records, full, rates=None):
    runs = []
    calls = []
    models = defaultdict(list)
    retries = 0
    for path, data, reviews in records:
        agents = team(data, reviews, rates)
        batch = []
        by_team = defaultdict(list)
        by_generation = defaultdict(list)
        for agent in agents:
            items = agent.pop("attempts")
            if "tournament" in data:
                by_team[agent.get("team", "Shared")].extend(items)
            if "generation" in agent:
                by_generation[agent["generation"]].extend(items)
            retries += max(0, len(items) - 1)
            models[agent["model"]].extend(items)
            batch.extend(items)
        calls.extend(batch)
        row = {
            "notebook": str(path),
            "campaign": data["id"],
            "created": data["created"],
            "state": data["state"],
            "researchers": sum(a["stage"] == "research" for a in agents),
            "done": data["done"],
            "tasks": data["total"],
            "call_limit": data["settings"]["max_calls"],
            "mode": data["settings"].get("swarm", "fixed"),
            "usage": totals(batch, rates),
        }
        if "tournament" in data:
            row["teams"] = [
                {"id": key, "usage": totals(items, rates)} for key, items in by_team.items()
            ]
        if by_generation:
            row["generations"] = [
                {"generation": n, "usage": totals(items, rates)}
                for n, items in by_generation.items()
            ]
        if full:
            row.update(agents=agents, delegations=data["settings"].get("delegations", []))
        runs.append(row)
    result = {
        "scope": "Local Ollama campaigns",
        "campaign_count": len(runs),
        "researchers": sum(r["researchers"] for r in runs),
        "agents": sum(r["tasks"] for r in runs),
        "completed": sum(r["done"] for r in runs),
        "retries": retries,
        "totals": totals(calls, rates),
    }
    if rates:
        result["rates_usd_per_million"] = rates
    if full:
        result.update(
            campaigns=runs, models={m: totals(c, rates) for m, c in sorted(models.items())}
        )
    return result


def single(path, data, full):
    with closing(connect(path)) as db:
        return summarize([(path, data, ratings(db, data["id"]))], full)


def count(n):
    return f"{n:,}" if n is not None else "unknown"


def duration(n):
    return f"{n:,.3f}s" if n is not None else "unknown"


def money(u):
    label = "API $0.00 local"
    if "estimate_usd" in u:
        est = u["estimate_usd"]
        label += " · estimated " + (f"${est:.6f}" if est is not None else "unavailable")
    return label


def plural(n, noun):
    return f"{n} {noun}" + ("" if n == 1 else "s")


def stats(u):
    partial = " (partial)" if u["incomplete_usage"] else ""
    return (
        f"{plural(u['calls'], 'call')} · {count(u['input_tokens'])} in / {count(u['output_tokens'])} out{partial}"
        f" · {duration(u['call_seconds'])} call time · {money(u)}"
    )


def roster(agents, full):
    lines = []
    for a in agents:
        role = f"{a['stage'].replace('_', ' ')} · {a['role']}"
        if "team" in a:
            role = a["team"] + " · " + role
            if "challenges" in a:
                role += " → " + a["challenges"]
        review = f" · {a['review_decision'].replace('_', ' ')}" if a["review_decision"] else ""
        rating_text = f" · rated {a['ratings'][-1]['score']}/5" if a["ratings"] else ""
        lines.append(f"{a['id']:<4} {role} · {a['state']}{review}{rating_text} · {a['model']}")
        lines.append("     " + stats(a["usage"]))
        if full:
            lines.extend(
                [
                    "     " + a["task"],
                    f"     Per call · {a['output_limit']} output tokens · {a['timeout_seconds']}s socket timeout",
                ]
            )
            if "selection_reason" in a:
                lines.append("     Selection · " + a["selection_reason"])
            for r in a["ratings"]:
                link = f" · E{r['evidence']}" if r["evidence"] else ""
                lines.append(f"     {r['created']} · {r['score']}/5{link} · {r['note']}")
    return lines


def render(report):
    u = report["totals"]
    partial = " known" if u["incomplete_usage"] else ""
    lines = [
        f"eql · {report['scope']}",
        f"{plural(report['campaign_count'], 'campaign')} · {report['researchers']} researchers · {report['completed']}/{report['agents']} assignments complete",
        f"{count(u['tokens'])}{partial} tokens · {stats(u)}",
        f"{duration(u['active_seconds'])} active · {u['running']} running · {u['failed']} failed · {u['interrupted']} interrupted · {report['retries']} retries",
    ]
    if u["incomplete_usage"]:
        lines.append(
            f"Missing token counts on {u['incomplete_usage']} calls. Totals include reported counts only."
        )
    if u["missing_time"]:
        lines.append(f"Time unavailable for {u['missing_time']} calls.")
    if report.get("duplicates"):
        lines.append(f"Ignored {report['duplicates']} identical campaign copies.")
    if report.get("skipped"):
        lines.append("Skipped unreadable files · " + ", ".join(report["skipped"]))
    if "models" in report:
        lines.extend(["", "Models", *[f"{m} · {stats(v)}" for m, v in report["models"].items()]])
        for c in report["campaigns"]:
            lines.extend(
                [
                    "",
                    f"{c['notebook']} · C{c['campaign']} · {c['state']} · {c['done']}/{c['tasks']} tasks · {c['usage']['calls']}/{c['call_limit']} calls",
                    stats(c["usage"]),
                    *[f"{t['id']} · {stats(t['usage'])}" for t in c.get("teams", [])],
                    *[
                        f"G{g['generation']} · {stats(g['usage'])}"
                        for g in c.get("generations", [])
                    ],
                    *roster(c["agents"], True),
                ]
            )
    if not report["campaign_count"]:
        lines.append("Start a local campaign with ./eql investigate --help")
    return "\n".join(
        clean(line) if not line.startswith("     ") else "     " + clean(line) for line in lines
    )


def timeline(agents, data, full):
    events = []
    for a in agents:
        for call in a["attempts"]:
            base = {"agent": a["id"], "model": a["model"], "attempt": call["id"]}
            events.append(dict(base, at=call["started"], event="started"))
            if call["finished"]:
                item = dict(
                    base,
                    at=call["finished"],
                    event=call["state"],
                    seconds=call["seconds"],
                    input_tokens=call["input"],
                    output_tokens=call["output"],
                    error=call["error"],
                )
                if full and call["result"]:
                    item["result"] = call["result"]
                events.append(item)
        for r in a["ratings"]:
            events.append(
                {"agent": a["id"], "at": r["created"], "event": "rated", "score": r["score"]}
            )
        for d in data["settings"].get("delegations", []):
            if a["stage"] == "research" and d["role"] == a["role"]:
                events.append(
                    {
                        "agent": a["id"],
                        "at": d["created"],
                        "event": "assigned",
                        "reason": d["reason"],
                    }
                )
    return sorted(events, key=lambda e: datetime.fromisoformat(e["at"]))


def detail(args, record):
    path, data, ratings = record
    agents = select(team(data, ratings, args.rates), getattr(args, "agent", None))
    detail = {
        "notebook": str(path),
        "campaign": data["id"],
        "state": data["state"],
        "question": data["memory"]["problem"]["question"],
        "provider": "ollama-local",
        "completed": data["done"],
        "tasks": data["total"],
        "mode": data["settings"].get("swarm", "fixed"),
        "call_limit": data["settings"]["max_calls"],
        "calls": len(data["attempts"]),
    }
    lines = [
        f"{path} · C{data['id']} · {data['state']} · {data['done']}/{data['total']} tasks · {detail['calls']}/{detail['call_limit']} calls · Ollama local",
        detail["question"],
    ]
    if args.action in ("logs", "agent"):
        detail["events"] = timeline(agents, data, args.full)
    if args.action != "logs":
        for a in agents:
            a.pop("attempts")
        detail["agents"] = agents
        lines.extend(roster(agents, args.full or args.action == "agent"))
        lines.append(
            "Referee decisions and private ratings are judgments. Verify claims independently."
        )
    for event in detail.get("events", []):
        item = f"{event['at']} · {event['agent']} · {event['event']}"
        if "attempt" in event:
            item += f" · #{event['attempt']} · {event['model']}"
        if "seconds" in event:
            item += f" · {duration(event['seconds'])} · {count(event['input_tokens'])} in / {count(event['output_tokens'])} out"
        if event.get("error"):
            item += " · " + event["error"]
        if event.get("reason"):
            item += " · " + event["reason"]
        if event.get("score"):
            item += f" · {event['score']}/5"
        lines.append(item)
        for name, value in event.get("result", {}).items():
            lines.append(f"  {name} · {value}")
    return detail, "\n".join("  " + clean(s) if s.startswith("  ") else clean(s) for s in lines)


def execute(args):
    if args.action == "rate":
        return rating(args)
    if args.campaign and not args.database:
        raise ValueError("specify --database with --campaign")
    if args.rates and any(not math.isfinite(r) or not 0 <= r <= 1e9 for r in args.rates):
        raise ValueError("choose nonnegative finite rates up to 1 billion USD per million tokens")
    records, copies, skipped = history(args.database, args.campaign)
    if getattr(args, "watch", False) and records:
        if args.json:
            raise ValueError("use --watch for terminal output or --json for a snapshot")
        path, data, _ = records[0]
        try:
            while records[0][1]["state"] == "running":
                _, frame = detail(args, records[0])
                print(("\033[2J\033[H" if sys.stdout.isatty() else "") + frame, flush=True)
                time.sleep(2)
                records, _, _ = history(path, data["id"])
        except KeyboardInterrupt:
            return "Stopped watching. The campaign is unchanged."
    if args.action == "usage":
        report = summarize(records, args.full, args.rates)
        report.update(duplicates=copies, skipped=skipped)
        text = render(report)
    else:
        if not records:
            raise ValueError("no agent campaigns found. Try ./eql investigate --help")
        report, text = detail(args, records[0])
        if skipped:
            report["skipped"] = skipped
            text += "\nSkipped unreadable files · " + clean(", ".join(skipped))
    return json.dumps(report, ensure_ascii=False, indent=2) if args.json else text
