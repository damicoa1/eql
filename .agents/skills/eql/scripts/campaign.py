"""Budgeted research campaigns. SQLite writes are confined to the coordinator thread."""

import argparse
import fcntl
import json
import os
import shlex
import signal
import stat
import threading
from concurrent.futures import ThreadPoolExecutor, as_completed
from contextlib import contextmanager
from datetime import UTC, datetime
from http.client import HTTPException
from pathlib import Path

import adaptive
import generations
import prior_art
import red_team
import research
import tournament
import workspace
from experiments import formula

STAGES = ("research", "review", red_team.STAGE, "synthesis")


def options(parser, required, positive):
    red_team.options(parser, positive)
    generations.options(parser, positive)
    parser.add_argument(
        "--tournament",
        nargs="?",
        const=3,
        type=int,
        choices=range(2, 6),
        help="compete in 2–5 fixed teams (default 3), three calls per team plus synthesis",
    )
    parser.add_argument(
        "--memory", action="store_true", help="recall earlier project results for the local team"
    )
    parser.add_argument("--model", type=required, help="local model (or EQL_MODEL or eql setup)")
    parser.add_argument(
        "--swarm",
        nargs="?",
        const="auto",
        metavar="auto|adaptive|N",
        choices=["auto", "adaptive", *map(str, range(2, len(research.ROLES) + 1))],
        help="auto responds to objections, adaptive also selects roles and models using saved performance, N fixes team size",
    )
    usage_option(parser)
    parser.add_argument("--review-model", type=required, help="optional local referee model")
    parser.add_argument(
        "--agents",
        type=int,
        choices=range(2, len(research.ROLES) + 1),
        help="researchers, or upper limit in auto or adaptive mode",
    )
    parser.add_argument(
        "--parallel", type=int, default=2, choices=range(1, 5), help="simultaneous calls"
    )
    parser.add_argument(
        "--max-calls",
        type=positive,
        help="total attempts including retries (tournaments need 3 per team plus synthesis and optional challengers)",
    )
    parser.add_argument(
        "--tokens", type=positive, default=512, help="output tokens per call (128–2048)"
    )
    parser.add_argument(
        "--timeout", type=positive, default=180, help="socket timeout in seconds (1–600)"
    )
    parser.add_argument("--steps", type=positive, help="pause after at most this many calls")
    parser.add_argument("--json", action="store_true")


def usage_option(parser):
    parser.add_argument(
        "--usage",
        choices=["brief", "full"],
        const="brief",
        nargs="?",
        help="append a usage report for this campaign",
    )


def standalone(required, positive):
    parser = argparse.ArgumentParser(
        prog="eql investigate",
        description="Create a notebook and run a local research campaign.",
    )
    parser.add_argument("question", type=required)
    parser.add_argument(
        "--scope", type=required, default="Use the stated domain. Flag material ambiguities."
    )
    parser.add_argument(
        "--success", type=required, default="Give a checkable answer or identify the precise gap."
    )
    parser.add_argument("--database", type=Path, help="new notebook path (default under .eql)")
    parser.add_argument(
        "--plan",
        action="store_true",
        help="preview --swarm adaptive or --tournament without generation or notebook creation",
    )
    options(parser, required, positive)
    return parser


def commands(sub, required, positive):
    run = sub.add_parser("run", help="start a new local research campaign")
    run.add_argument("--hypothesis", type=positive, help="focus on one recorded hypothesis")
    options(run, required, positive)
    board = sub.add_parser("standings", help="inspect tournament results and costs offline")
    board.add_argument(
        "campaign", type=positive, nargs="?", help="campaign number (default latest)"
    )
    board.add_argument("--json", action="store_true")
    for name, description in (
        ("status", "inspect a campaign offline"),
        ("resume", "continue unfinished work"),
    ):
        cmd = sub.add_parser(name, help=description)
        cmd.add_argument(
            "campaign", type=positive, nargs="?", help="campaign number (default latest)"
        )
        cmd.add_argument("--json", action="store_true")
        usage_option(cmd)
        if name == "resume":
            cmd.add_argument("--steps", type=positive, help="pause after at most this many calls")


def settings(args):
    swarm = getattr(args, "swarm", None)
    teams = getattr(args, "tournament", None)
    policy = generations.controls(args)
    if teams:
        if args.agents or swarm not in (None, "adaptive"):
            raise ValueError(
                "use --tournament N to set team count. Only --swarm adaptive can be combined with it"
            )
        args.agents = teams
    variable = not teams and swarm in ("auto", "adaptive")
    if swarm and not variable and not teams:
        if args.agents:
            raise ValueError("choose either --swarm N or --agents N")
        args.agents = int(swarm)
    args.agents = args.agents or (5 if variable else 3)
    panel = red_team.settings(args)
    extra = len(panel["roles"]) if panel else 0
    minimum = (5 if variable else 2 * args.agents + 1) + extra
    if teams:
        minimum = 3 * teams + 1 + extra
    limit = args.max_calls or (2 * args.agents + 3 + extra if variable else minimum + 2)
    if policy:
        limit = generations.budget(policy, args, teams, extra)
    if not minimum <= limit <= 40:
        raise ValueError(f"choose --max-calls between {minimum} and 40 for this team")
    if not 128 <= args.tokens <= 2048 or args.timeout > 600:
        raise ValueError("choose 128–2048 output tokens and a timeout of 1–600 seconds")
    config = {
        "model": args.model,
        "review_model": args.review_model or args.model,
        "parallel": min(args.parallel, args.agents),
        "max_calls": limit,
        "tokens": args.tokens,
        "timeout": args.timeout,
    }
    if policy:
        config["generations"] = policy
    if teams:
        config["teams"] = teams
        if swarm:
            config["swarm"] = swarm
    if panel:
        config["red_team"] = panel
    if variable:
        config.update(swarm=swarm, agent_limit=args.agents, delegations=[])
    return config


def schema(db):
    db.execute("""CREATE TABLE IF NOT EXISTS campaign(
        id INTEGER PRIMARY KEY, created TEXT NOT NULL, target INTEGER REFERENCES hypothesis,
        settings TEXT NOT NULL, memory TEXT NOT NULL)""")
    db.execute("""CREATE TABLE IF NOT EXISTS attempt(
        id INTEGER PRIMARY KEY, campaign INTEGER REFERENCES campaign, stage TEXT, role TEXT,
        started TEXT, finished TEXT, output TEXT, usage TEXT, error TEXT)""")


def exists(db):
    return db.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='campaign'"
    ).fetchone()


def snapshot(db, target, agents):
    """Freeze context so a resumed branch sees exactly what earlier branches received."""
    problem = dict(db.execute("SELECT question,scope,success FROM problem").fetchone())
    memory = {"problem": problem, "roles": list(research.ROLES)[:agents]}
    if db.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='exploration'"
    ).fetchone():
        import exploration

        memory["exploration"] = exploration.context(db)
        memory["roles"] = list(research.DATA_ROLES)[:agents]
    if target:
        h = db.execute("SELECT id,claim,approach FROM hypothesis WHERE id=?", (target,)).fetchone()
        if not h:
            raise ValueError("unknown hypothesis")
        memory["target"] = dict(h)
    if (
        len(json.dumps({k: v for k, v in memory.items() if k != "exploration"}, ensure_ascii=False))
        > 3000
    ):
        raise ValueError(
            "question and target too long for this local campaign. Narrow the problem."
        )
    memory["checks"] = [
        {"id": i, "hypothesis": h, "claim": claim[:200], "effect": effect, "finding": finding[:300]}
        for i, h, claim, effect, finding in db.execute(
            """SELECT e.id,h.id,h.claim,e.effect,e.finding FROM evidence e
            JOIN hypothesis h ON e.hypothesis=h.id WHERE (? IS NULL OR h.id=?)
            ORDER BY e.id DESC LIMIT 4""",
            (target, target),
        )
    ]
    memory["sources"] = [
        {"id": i, "note": note[:250]}
        for i, note in db.execute("SELECT id,note FROM source ORDER BY id DESC LIMIT 3")
    ]
    if prior_art.exists(db):
        scan = db.execute(
            """SELECT id FROM literature WHERE (? IS NULL OR hypothesis=?)
                                ORDER BY id DESC LIMIT 1""",
            (target, target),
        ).fetchone()
        if scan:
            data = prior_art.load(db, scan[0])
            memory["literature"] = {
                "scan": scan[0],
                "claim": data["claim"][:200],
                "summary": data["summary"],
                "papers": [
                    {
                        "title": p["title"][:140],
                        "review": p["reviews"][-1]["reason"][:220]
                        if p.get("reviews")
                        else "unreviewed",
                    }
                    for p in data["papers"][:3]
                ],
            }
    if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='evolution'").fetchone():
        result = db.execute(
            """SELECT x.id,x.spec,x.certificate,g.payload FROM evolution x
            JOIN generation g ON g.run=x.id WHERE x.certificate IS NOT NULL
            AND (? IS NULL OR x.target=?) ORDER BY x.id DESC,g.number DESC LIMIT 1""",
            (target, target),
        ).fetchone()
        if result:
            key, spec, cert, final = result
            spec = json.loads(spec)
            cert = json.loads(cert)
            best = json.loads(final)["pool"][0]
            memory["experiment"] = {
                "id": key,
                "task": spec["task"],
                "formula": formula(best["program"], spec["variables"]),
                "observation": (
                    f"{best['fitness']} points in dimension {spec['dimension']}, "
                    f"{cert['triples_checked']} triples checked. Lower bound only."
                    if spec["task"] == "cap-set"
                    else f"Total absolute training error {-best['fitness']}, test error {cert['test_error']} on {cert['test_count']} held-out inputs. Finite sample only."
                ),
            }
    previous = (
        db.execute(
            """SELECT c.id,a.output FROM campaign c JOIN attempt a ON a.campaign=c.id
        WHERE c.target IS ? AND a.stage='synthesis' AND a.output IS NOT NULL
        ORDER BY c.id DESC LIMIT 1""",
            (target,),
        ).fetchone()
        if exists(db)
        else None
    )
    if previous:
        memory["previous_unverified"] = {
            "campaign": previous[0],
            "notes": {k: v[:350] for k, v in json.loads(previous[1]).items()},
        }
    return memory


def plan(memory):
    if "loop" in memory:
        for role in memory["roles"]:
            yield "research", role
            yield "review", role
        return
    panel = memory.get("red_team", {})
    stages = (
        ("research", tournament.ENTRY, "review", red_team.STAGE, "synthesis")
        if "tournament" in memory
        else STAGES
    )
    for stage in stages:
        if stage == red_team.STAGE:
            for role in panel.get("roles", []):
                yield stage, role
        elif not panel.get("standalone"):
            for role in ["Coordinator"] if stage == "synthesis" else memory["roles"]:
                yield stage, role


def schedule(data):
    jobs = list(plan(data["memory"]))
    if "generations" not in data["settings"]:
        for stage, role in jobs:
            yield None, stage, role
        return
    for n in range(1, data["tournament"]["evolution"]["scheduled"] + 1):
        for stage, role in jobs:
            if stage not in (red_team.STAGE, "synthesis"):
                yield n, stage, role
    for stage, role in jobs:
        if stage in (red_team.STAGE, "synthesis"):
            yield None, stage, role


def load(db, number=None):
    if not exists(db):
        raise ValueError("no campaigns yet. Start one with run")
    row = db.execute(
        "SELECT * FROM campaign WHERE (? IS NULL OR id=?) ORDER BY id DESC LIMIT 1",
        (number, number),
    ).fetchone()
    if not row:
        raise ValueError("campaign not found")
    data = dict(row)
    for key in ("memory", "settings"):
        data[key] = json.loads(data[key])
    for assignment in data["settings"].get("delegations", []):
        data["memory"]["roles"].append(assignment["role"])
    attempts = []
    for record in db.execute("SELECT * FROM attempt WHERE campaign=? ORDER BY id", (data["id"],)):
        item = dict(record)
        if not item.get("generation"):
            item.pop("generation", None)
        for key in ("output", "usage"):
            if item[key]:
                item[key] = json.loads(item[key])
        attempts.append(item)
    data["attempts"] = attempts
    if "generations" in data["settings"]:
        data["tournament"] = generations.standings(data)
    elif "tournament" in data["memory"]:
        data["tournament"] = tournament.standings(data)
    data["total"] = len(list(schedule(data)))
    exhausted = False
    if "red_team" in data["settings"]:
        summary = data["red_team"] = red_team.summarize(data)
        exhausted = summary["calls"] >= summary["max_calls"] and summary["status"] == "incomplete"
    latest = {(a.get("generation"), a["stage"], a["role"]): a for a in attempts}
    data["done"] = sum(a["output"] is not None for a in latest.values())
    if "loop" in data["memory"] and data["memory"]["loop"] == "finished":
        state = "complete" if data["done"] == data["total"] else "complete with fallback"
    elif "loop" in data["memory"]:
        state = (
            "running"
            if active(db)
            else "interrupted"
            if any(not a["finished"] for a in attempts)
            else "paused"
        )
    elif data["done"] == data["total"]:
        state = "complete"
    elif any(not a["finished"] for a in attempts):
        state = "running" if active(db) else "interrupted"
    elif exhausted or len(attempts) >= data["settings"]["max_calls"]:
        state = "budget exhausted"
    elif any(a["error"] for a in latest.values()):
        state = "needs attention"
    else:
        state = "paused"
    data["state"] = state
    return data


def active(db):
    path = db.execute("PRAGMA database_list").fetchone()[2]
    try:
        with lock_file(Path(path + ".lock"), create=False) as lock:
            fcntl.flock(lock, fcntl.LOCK_SH | fcntl.LOCK_NB)
    except BlockingIOError:
        return True
    except FileNotFoundError:
        pass
    return False


@contextmanager
def pause_on_interrupt():
    stop = threading.Event()
    if threading.current_thread() is not threading.main_thread():
        yield stop
        return

    def pause(signum, frame):
        if stop.is_set():
            raise KeyboardInterrupt
        stop.set()
        prior_art.progress("Pausing after the current batch is saved…")

    previous = signal.signal(signal.SIGINT, pause)
    try:
        yield stop
    finally:
        signal.signal(signal.SIGINT, previous)


@contextmanager
def lock_file(path, *, create):
    flags = os.O_NOFOLLOW | os.O_NONBLOCK | ((os.O_CREAT | os.O_RDWR) if create else os.O_RDONLY)
    fd = os.open(path, flags, 0o600)
    with os.fdopen(fd, "r+" if create else "r") as lock:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
            raise ValueError("invalid coordinator lock")
        yield lock


@contextmanager
def exclusive(path):
    # Lock a sibling file, never an SQLite connection or a live transaction during inference.
    with lock_file(Path(str(path.resolve()) + ".lock"), create=True) as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise ValueError("another coordinator is active for this notebook") from exc
        yield


def stamp():
    return datetime.now(UTC).isoformat(timespec="microseconds")


def model_file():
    return workspace.state_dir() / "agent-model"


def default_model():
    path = model_file()
    return workspace.setting("EQL_MODEL") or (
        path.read_text(encoding="utf-8").strip() if path.is_file() else None
    )


def preflight(args):
    if getattr(args, "swarm", None) == "adaptive":
        config = settings(args)
        config["_pool"] = adaptive.pool(args, args.model or default_model())
        return config
    if getattr(args, "plan", False) and not getattr(args, "tournament", None):
        raise ValueError("--plan requires --swarm adaptive or --tournament")
    args.model = args.model or default_model()
    if getattr(args, "tournament", None) and not args.model:
        args.model = next(iter(adaptive.pool(args, None)["research"]))
    if not args.model:
        raise ValueError("choose --model NAME or run ./eql setup")
    config = settings(args)
    models = {config["model"], config["review_model"]}
    if config.get("red_team", {}).get("model"):
        models.add(config["red_team"]["model"])
    config["digests"] = research.installed(models)
    return config


def start(db, args):
    config = dict(getattr(args, "preflight", None) or preflight(args))
    with db:
        db.execute("BEGIN IMMEDIATE")
        schema(db)
        memory = snapshot(db, args.hypothesis, 2 if "agent_limit" in config else args.agents)
        if "teams" in config:
            memory["tournament"] = True
            evolving = "generations" in config
            if evolving and not any(
                r[1] == "generation" for r in db.execute("PRAGMA table_info(attempt)")
            ):
                db.execute("ALTER TABLE attempt ADD COLUMN generation INTEGER")
            config["tournament"] = tournament.prepare(db, memory, evolving)
            if "exploration" in memory and getattr(args, "memory", False):
                raise ValueError(
                    "omit --memory to keep withheld results out of dataset tournaments"
                )
        if "red_team" in config:
            panel = config["red_team"] = config["red_team"].copy()
            panel["checks"] = red_team.checks(db, memory, panel["level"])
            memory["red_team"] = {"roles": panel["roles"]}
            if panel["checks"]["arithmetic"]:
                memory["red_team"]["target"] = panel["checks"]["arithmetic"]["target"]
            if panel.get("standalone"):
                memory["roles"] = []
                memory["red_team"]["standalone"] = True
                if getattr(args, "subject", None):
                    memory["red_team"]["subject"] = args.subject
        if config.get("swarm") == "adaptive":
            adaptive.configure(config, memory)
        if getattr(args, "prior_work", None) is not None:
            memory["prior_work"] = args.prior_work
        elif getattr(args, "memory", False):
            import scientific_memory

            query = memory["problem"]["question"] + " " + memory.get("target", {}).get("claim", "")
            if "exploration" in memory:
                query = " ".join(c["name"] for c in memory["exploration"]["columns"])
            memory["prior_work"] = scientific_memory.recall(query, args.database)
        cursor = db.execute(
            "INSERT INTO campaign(created,target,settings,memory) VALUES(?,?,?,?)",
            (stamp(), args.hypothesis, json.dumps(config), json.dumps(memory)),
        )
        return cursor.lastrowid


def assignment(config, stage, role):
    """Dispatch, accounting and historical ratings must agree about the actual model."""
    if "selection" in config:
        key = adaptive.LOOP if adaptive.LOOP in config["selection"] else role
        return config["selection"][key][stage]
    model = config["review_model"] if stage in ("review", tournament.ENTRY) else config["model"]
    if stage == red_team.STAGE:
        model = config["red_team"]["model"] or config["review_model"]
    return {"model": model, "tokens": config["tokens"]}


def dispatch(db, data, jobs, completed, *, request=None, generation=None, observe=None):
    config = data["settings"]
    failed = False
    pending = {}
    with ThreadPoolExecutor(max_workers=config["parallel"]) as pool:
        for stage, role in jobs:
            if request:
                messages = request[0]
            elif "tournament" in data and stage != red_team.STAGE:
                messages = research.messages(
                    stage, *tournament.prompt(stage, role, data, completed, generation)
                )
            else:
                messages = research.prompt(
                    stage, role, data["memory"], completed, data.get("red_team")
                )
            route = assignment(config, stage, role)
            model = route["model"]
            settings = dict(config, tokens=route["tokens"])
            # Reserve one attempt durably before sending anything to the model.
            with db:
                attempt = db.execute(
                    "INSERT INTO attempt(campaign,stage,role,started) VALUES(?,?,?,?)",
                    (data["id"], stage, role, stamp()),
                ).lastrowid
                if generation:
                    db.execute("UPDATE attempt SET generation=? WHERE id=?", (generation, attempt))
            prefix = f"G{generation} · " if generation else ""
            if observe:
                observe(load(db, data["id"]), attempt)
            else:
                prior_art.progress(f"C{data['id']} · {prefix}{stage} · {role} · {model}")
            extra = {"choices": request[1]} if request else {}
            if stage == tournament.ENTRY and config["tournament"]["mode"] == "prediction":
                index = data["memory"]["roles"].index(role)
                rules = config["tournament"]
                refs = (
                    generations.menu(rules, index, generation)
                    if generation
                    else [tournament.assignment(rules, index)]
                )
                extra["choices"] = ("test", [*refs, "none"])
            future = pool.submit(research.generate, stage, model, messages, settings, **extra)
            pending[future] = attempt
        for future in as_completed(pending):
            output = usage = error = None
            try:
                result, stats = future.result()
                output, usage = json.dumps(result), json.dumps(stats)
            except (ValueError, KeyError, TypeError, HTTPException, OSError) as exc:
                if isinstance(exc, research.InvalidResponse):
                    usage = json.dumps(exc.usage)
                failed = True
                error = (
                    f"Ollama request failed ({type(exc).__name__})"
                    if isinstance(exc, (HTTPException, OSError))
                    else "Invalid or truncated structured response"
                )
            with db:
                db.execute(
                    "UPDATE attempt SET finished=?, output=?, usage=?, error=? WHERE id=?",
                    (stamp(), output, usage, error, pending[future]),
                )
            if observe:
                observe(load(db, data["id"]), pending[future])
    return not failed


def execute(db, args, *, observe=None):
    with exclusive(args.database), pause_on_interrupt() as stop:
        number = start(db, args) if args.action == "run" else args.campaign
        return advance(db, number, args.database, args.steps, stop, observe=observe)


def delegate(db, data, completed):
    """At a review barrier, fund one more independent approach plus its referee."""
    cfg = data["settings"]
    roles = data["memory"]["roles"]
    if "agent_limit" not in cfg or len(roles) >= cfg["agent_limit"]:
        return False
    reserved = len(cfg.get("red_team", {}).get("roles", []))
    if cfg["max_calls"] - len(data["attempts"]) < 3 + reserved:
        return False  # Preserve one call for synthesis.
    wave = roles if len(roles) == 2 else roles[-1:]
    decisions = [completed[("review", role)]["decision"] for role in wave]
    if all(d == "plausible" for d in decisions):
        return False
    reason = "challenged" if "challenged" in decisions else "unresolved"
    preferred = (
        ["Computational", "Assumptions"]
        if reason == "challenged"
        else ["Decomposition", "Transfer"]
    )
    if "exploration" in data["memory"]:
        preferred = (
            ["Confounding", "Validation"]
            if reason == "challenged"
            else ["Validation", "Robustness"]
        )
    if cfg["swarm"] == "adaptive":
        role = adaptive.specialist(cfg, preferred, roles)
    else:
        role = next(r for r in [*preferred, *research.roles(data["memory"])] if r not in roles)
    cfg["delegations"].append({"role": role, "reason": reason, "created": stamp()})
    with db:
        db.execute("UPDATE campaign SET settings=? WHERE id=?", (json.dumps(cfg), data["id"]))
    prior_art.progress(f"C{data['id']} · {reason} · added {role}")
    return True


def advance(db, number, database, steps, stop, *, observe=None):
    """Run a saved campaign under the caller's coordinator lock."""
    previous = load(db, number)
    number = previous["id"]
    if "loop" in previous["memory"]:
        raise ValueError("use ./eql NOTEBOOK loop --resume for a saved experiment loop")
    if previous["state"] in ("complete", "budget exhausted"):
        return previous
    if previous["attempts"] or "selection" in previous["settings"]:
        digests = previous["settings"]["digests"]
        if research.installed(digests) != digests:
            raise ValueError("local model has changed. Restore it or start a new campaign")
        with db:
            db.execute(
                """UPDATE attempt SET error='Interrupted before checkpoint', finished=?
                      WHERE campaign=? AND finished IS NULL""",
                (stamp(), number),
            )
    if not observe:
        prior_art.progress(f"Campaign C{number} · {database}")
    left = steps or 40
    while left and not stop.is_set():
        data = load(db, number)
        config = data["settings"]
        available = min(config["parallel"], left, config["max_calls"] - len(data["attempts"]))
        done = {
            (a.get("generation"), a["stage"], a["role"]) for a in data["attempts"] if a["output"]
        }
        todo = [job for job in schedule(data) if job not in done]
        if not todo or available <= 0:
            break
        generation, stage, _ = todo[0]
        completed = generations.outputs(data, generation)
        if "generations" in config and generation is None:
            completed.update(generations.finalists(data, data["tournament"]["evolution"]))
        if stage == red_team.STAGE:
            panel = data["red_team"]
            if not panel["calls"] and delegate(db, data, completed):
                continue
            available = min(available, panel["max_calls"] - panel["calls"])
            if available <= 0:
                break
        elif stage == "synthesis" and "red_team" not in data and delegate(db, data, completed):
            continue
        # No proposal is shared before the research stage finishes.
        jobs = [(s, r) for n, s, r in todo if n == generation and s == stage][:available]
        options = {"generation": generation} if generation else {}
        if observe:
            options["observe"] = observe
        if not dispatch(db, data, jobs, completed, **options):
            break
        left -= len(jobs)
    return load(db, number)


def render(data):
    config = data["settings"]
    text = prior_art.text
    target = f" · H{data['target']}" if data["target"] else ""
    lines = [
        f"### C{data['id']}{target} · {data['state']}",
        "",
        text(data["memory"]["problem"]["question"]),
        "",
        (
            f"{data['done']}/{data['total']} tasks · {len(data['attempts'])}/{config['max_calls']} calls · "
            f"{config['tokens']} output tokens per call · {data['created']}"
        ),
        "",
        *(
            [f"Challengers · {config['red_team']['model']}"]
            if config.get("red_team", {}).get("standalone")
            else adaptive.lines(config, data["memory"]["roles"])
            if "selection" in config
            else [
                f"Research · {config['model']}  \nReview · {config['review_model']}"
                if "loop" in data["memory"]
                else f"Research and synthesis · {config['model']}  \nReview · {config['review_model']}",
            ]
        ),
        "",
        "Model proposals are unverified. They do not count as experimental checks.",
        "",
    ]
    if "tournament" in data:
        lines.extend(tournament.lines(data["tournament"]))
    if "red_team" in data:
        subject = data["memory"]["red_team"].get("subject", {})
        if "campaign" in subject:
            lines.append(f"Challenging synthesis C{subject['campaign']}")
        if "selection" not in config and not config["red_team"].get("standalone"):
            lines.append(f"Challengers · {config['red_team']['model'] or config['review_model']}")
        lines.extend(red_team.lines(data["red_team"]))
        for a in data["attempts"]:
            if a["stage"] == red_team.STAGE and not a["output"]:
                lines.append(
                    f"{a['role']} · attempt {a['id']} · {a['error'] or 'Awaiting checkpoint'}"
                )
        lines.append("")
    if "prior_work" in data["memory"]:
        import scientific_memory

        lines.extend(scientific_memory.references(data["memory"]["prior_work"]))
        lines.append("")
    if "agent_limit" in config:
        lines.extend(
            [
                f"Adaptive team · {len(data['memory']['roles'])}/{config['agent_limit']} researchers",
                "",
            ]
        )
        for event in config["delegations"]:
            lines.extend([f"Added {event['role']} · {event['reason']}", ""])
    if data["target"]:
        lines.extend([f"Target · {text(data['memory']['target']['claim'])}", ""])
    memory = data["memory"]
    refs = [f"E{e['id']}" for e in memory["checks"]]
    refs.extend(f"S{s['id']}" for s in memory["sources"])
    if "literature" in memory:
        refs.append(f"L{memory['literature']['scan']}")
    if "experiment" in memory:
        refs.append(f"X{memory['experiment']['id']}")
    if "previous_unverified" in memory:
        refs.append(f"C{memory['previous_unverified']['campaign']} (unverified)")
    if refs:
        lines.extend(["Shared context · " + ", ".join(refs), ""])
    for stage in ("synthesis", "research", tournament.ENTRY, "review"):
        for a in data["attempts"]:
            if a["stage"] != stage:
                continue
            title = stage.capitalize()
            if a.get("generation"):
                title = f"G{a['generation']} · {title}"
            if stage == "synthesis" and "tournament" in data:
                title = "Unverified model commentary"
            lines.extend([f"**{title} · {a['role']} · attempt {a['id']}**", ""])
            if a["output"]:
                for key, value in a["output"].items():
                    lines.extend([f"{key.replace('_', ' ').capitalize()} · {text(value)}", ""])
            else:
                lines.extend([a["error"] or "Awaiting checkpoint", ""])
    return "\n".join(lines).rstrip()


def report(db):
    if not exists(db):
        return []
    return [
        render(load(db, row[0])) for row in db.execute("SELECT id FROM campaign ORDER BY id DESC")
    ]


def output(data, args):
    extra = {}
    if getattr(args, "usage", None):
        import agent_reports

        extra["usage_report"] = agent_reports.single(args.database, data, args.usage == "full")
    if args.json:
        return json.dumps(
            dict(data, notebook=str(args.database), **extra), ensure_ascii=False, indent=2
        )
    end = f"Notebook · {args.database}"
    if "loop" in data["memory"]:
        if data["memory"]["loop"] != "finished":
            end += f"\nContinue with ./eql {shlex.quote(str(args.database))} loop --resume"
    elif data["state"] not in ("complete", "budget exhausted", "running"):
        end += f"\nContinue with ./eql {shlex.quote(str(args.database))} resume {data['id']}"
    if extra:
        end += "\n\n" + agent_reports.render(extra["usage_report"])
    return render(data) + "\n\n" + end
