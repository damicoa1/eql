"""Checkpointed genetic programming with explicit objectives and offline replay."""

import argparse
import json
import shlex
from http.client import HTTPException
from pathlib import Path

import campaign
import data_cli
import data_selection
import experiments as ex
import genetics
import native
import prior_art
import research


def tasks(parser, positive, existing):
    sub = parser.add_subparsers(dest="task", required=True)
    for task, help_text in (
        ("cap-set", "evolve a point priority rule"),
        ("fit", "fit an integer formula to local data"),
    ):
        cmd = sub.add_parser(task, help=help_text)
        if task == "fit":
            cmd.add_argument(
                "--data",
                type=Path,
                required=True,
                help="integer input/output file, directory or @dataset",
            )
            data_cli.options(cmd)
        else:
            cmd.add_argument(
                "--rust", action="store_true", help="compile and use the optional local Rust scorer"
            )
            cmd.add_argument("--dimension", type=int, choices=(3, 4, 5), default=5)
        if existing:
            cmd.add_argument(
                "--hypothesis", type=positive, help="associate this experiment with H number"
            )
        else:
            cmd.add_argument("--database", type=Path, help="new notebook file")
        cmd.add_argument("--generations", type=positive, default=30)
        cmd.add_argument("--population", type=positive, default=36)
        cmd.add_argument("--seed", type=int, default=1)
        cmd.add_argument("--steps", type=positive, help="pause after this many generations")
        cmd.add_argument(
            "--model", help="optional installed Ollama model for proposing expressions"
        )
        cmd.add_argument("--model-calls", type=positive, help="at most 8, default 1 with --model")
        cmd.add_argument("--json", action="store_true")
    if existing:
        for op, desc in (
            ("status", "inspect results"),
            ("resume", "finish a saved experiment"),
            ("replay", "recompute all generations offline"),
        ):
            cmd = sub.add_parser(op, help=desc)
            cmd.add_argument(
                "experiment", nargs="?", type=positive, help="X number, default latest"
            )
            if op == "resume":
                cmd.add_argument("--steps", type=positive)
            cmd.add_argument("--json", action="store_true")


def standalone(positive):
    parser = argparse.ArgumentParser(prog="eql evolve", description=__doc__)
    tasks(parser, positive, False)
    return parser


def limits(args):
    if (
        not 4 <= args.population <= 128
        or not 1 <= args.generations <= 200
        or args.population * args.generations > 10000
    ):
        raise ValueError("use 4–128 candidates and 1–200 generations, at most 10,000 trials")
    if abs(args.seed) > 2**63 - 1:
        raise ValueError("seed exceeds signed integer range")


def prepare(args):
    limits(args)
    if args.model_calls and not args.model:
        raise ValueError("--model-calls requires --model")
    calls = (args.model_calls or 1) if args.model else 0
    if calls > min(8, args.generations):
        raise ValueError("model calls must fit within the generation count and cannot exceed eight")
    spec = {
        "version": genetics.VERSION,
        "task": args.task,
        "seed": args.seed,
        "population": args.population,
        "generations": args.generations,
        "model": args.model,
        "model_calls": calls,
    }
    if args.task == "cap-set":
        spec.update(dimension=args.dimension, variables=ex.VARIABLES[: args.dimension])
    else:
        if data_selection.legacy(args):
            spec.update(data=ex.dataset(args.data), variables="x")
        else:
            pairs, origin = data_selection.extract(args, integer=True)
            spec.update(data=ex.validate_dataset(pairs), variables="x", origin=origin)
    if args.model:
        spec["digest"] = research.installed([args.model])[args.model]
    return spec


def problem(spec):
    if spec["task"] == "cap-set":
        return (
            f"How large a cap set can a greedy priority rule construct in dimension {spec['dimension']}?",
            "Coordinates modulo three. No three distinct points may sum to zero.",
            "Improve on lexicographic order and validate every triple in the best set.",
        )
    return (
        "Which expression fits the supplied integer sequence?",
        "Train on the recorded input pairs. Keep the test split out of selection.",
        "Reduce total absolute error and evaluate the final winner on withheld pairs.",
    )


def schema(db):
    db.execute("""CREATE TABLE IF NOT EXISTS evolution(
        id INTEGER PRIMARY KEY, created TEXT NOT NULL, target INTEGER REFERENCES hypothesis,
        spec TEXT NOT NULL, certificate TEXT)""")
    db.execute("""CREATE TABLE IF NOT EXISTS generation(
        run INTEGER REFERENCES evolution, number INTEGER, payload TEXT NOT NULL,
        PRIMARY KEY(run,number))""")
    db.execute("""CREATE TABLE IF NOT EXISTS suggestion(
        run INTEGER REFERENCES evolution, number INTEGER, payload TEXT NOT NULL,
        PRIMARY KEY(run,number))""")


def exists(db):
    return db.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='evolution'"
    ).fetchone()


def start(db, args):
    spec = getattr(args, "spec", None) or prepare(args)
    target = getattr(args, "hypothesis", None)
    baseline = genetics.generation(spec, 0, [], None, set())
    with db:
        db.execute("BEGIN IMMEDIATE")
        schema(db)
        if target and not db.execute("SELECT 1 FROM hypothesis WHERE id=?", (target,)).fetchone():
            raise ValueError("unknown hypothesis")
        key = db.execute(
            "INSERT INTO evolution(created,target,spec) VALUES(?,?,?)",
            (campaign.stamp(), target, json.dumps(spec)),
        ).lastrowid
        db.execute("INSERT INTO generation VALUES(?,?,?)", (key, 0, json.dumps(baseline)))
    return key


def read(db, key):
    if not exists(db):
        raise ValueError("no evolutionary experiments in this notebook")
    row = db.execute(
        "SELECT * FROM evolution WHERE (? IS NULL OR id=?) ORDER BY id DESC LIMIT 1", (key, key)
    ).fetchone()
    if not row:
        raise ValueError("unknown experiment")
    run = dict(row)
    run["spec"] = json.loads(run["spec"])
    if run["certificate"]:
        run["certificate"] = json.loads(run["certificate"])
    run["history"] = [
        json.loads(r[0])
        for r in db.execute(
            "SELECT payload FROM generation WHERE run=? ORDER BY number", (row["id"],)
        )
    ]
    run["proposals"] = {
        n: json.loads(payload)
        for n, payload in db.execute(
            "SELECT number,payload FROM suggestion WHERE run=? ORDER BY number", (row["id"],)
        )
    }
    if not run["history"]:
        raise ValueError("baseline missing")
    if not run["certificate"] and campaign.active(db):
        run["active"] = (
            db.execute("SELECT 1 FROM sqlite_master WHERE name='active_evolution'").fetchone()
            and db.execute("SELECT 1 FROM active_evolution WHERE run=?", (row["id"],)).fetchone()
            is not None
        )
    return run


def suggestion(db, run, n, parents):
    spec = run["spec"]
    calls = spec["model_calls"]
    scheduled = {1 + i * spec["generations"] // calls for i in range(calls)}
    if n not in scheduled:
        return None
    if n in run["proposals"]:
        return run["proposals"][n]
    # A reservation survives an abrupt exit. Never re-submit an uncertain call.
    with db:
        db.execute(
            "INSERT INTO suggestion VALUES(?,?,?)",
            (run["id"], n, json.dumps({"error": "interrupted request"})),
        )
    prior_art.progress(
        f"X{run['id']} · generation {n} · requesting a priority or formula from {spec['model']}"
    )
    try:
        note = {"program": genetics.propose(spec, parents)}
    except (ValueError, KeyError, TypeError, HTTPException, OSError) as exc:
        note = {"error": type(exc).__name__}
        prior_art.progress("Proposal unavailable or invalid. Continuing seeded evolution.")
    with db:
        db.execute(
            "UPDATE suggestion SET payload=? WHERE run=? AND number=?",
            (json.dumps(note), run["id"], n),
        )
    return note


def advance(db, run, steps, stop, scorer=None):
    spec = run["spec"]
    history = run["history"]
    if run["certificate"]:
        return
    if spec["version"] != genetics.VERSION:
        raise ValueError("incompatible experiment version")
    if (
        spec["model"]
        and len(run["proposals"]) < spec["model_calls"]
        and research.installed([spec["model"]])[spec["model"]] != spec["digest"]
    ):
        raise ValueError("model changed since the initial run")
    cache = {r["program"] for g in history for r in g["trials"]}
    end = min(spec["generations"] + 1, len(history) + (steps or spec["generations"]))
    for n in range(len(history), end):
        if stop.is_set():
            break
        parents = history[-1]["pool"]
        proposal = suggestion(db, run, n, parents)
        result = genetics.generation(spec, n, parents, proposal, cache, scorer)
        champion = result["pool"][0]
        with db:
            db.execute("INSERT INTO generation VALUES(?,?,?)", (run["id"], n, json.dumps(result)))
            if n == spec["generations"]:
                cert = ex.certificate(champion, spec)
                db.execute(
                    "UPDATE evolution SET certificate=? WHERE id=?", (json.dumps(cert), run["id"])
                )
        if champion["fitness"] > parents[0]["fitness"] or n == end - 1:
            prior_art.progress(
                f"X{run['id']} · generation {n} · best fitness {champion['fitness']}"
            )
        history.append(result)


def replay(run):
    spec = run["spec"]
    if spec["version"] != genetics.VERSION:
        raise ValueError("incompatible experiment version")
    cache = set()
    parents = []
    for n, stored in enumerate(run["history"]):
        proposal = run["proposals"].get(n)
        result = genetics.generation(spec, n, parents, proposal, cache)
        if stored != result:
            raise ValueError(f"replay mismatch in generation {n}")
        parents = result["pool"]
    if (
        len(run["history"]) != spec["generations"] + 1
        or ex.certificate(parents[0], spec) != run["certificate"]
    ):
        raise ValueError("missing or inconsistent final certificate")


def summarize(run):
    spec = run["spec"]
    history = run["history"]
    best = history[-1]["pool"][0]
    entries = {r["id"]: r for g in history for r in g["trials"]}
    ancestry = set()
    todo = [best["id"]]
    while todo:
        i = todo.pop()
        if i not in ancestry:
            ancestry.add(i)
            todo.extend(entries[i]["parents"])
    changes = []
    for g in history:
        winner = g["pool"][0]
        if not changes or changes[-1]["fitness"] != winner["fitness"]:
            changes.append(
                {"generation": g["number"], "fitness": winner["fitness"], "id": winner["id"]}
            )
    proposals = []
    for n, note in sorted(run["proposals"].items()):
        status = note.get("error", "pending")
        if run.get("active") and n >= len(history):
            status = "pending"
        if "program" in note and n < len(history):
            trial = next((r for r in history[n]["trials"] if r["origin"] == "model"), None)
            status = (
                "duplicate"
                if trial is None
                else trial.get("rejected", f"fitness {trial.get('fitness')}")
            )
        proposals.append({"generation": n, "status": status, **note})
    return {
        "id": run["id"],
        "target": run["target"],
        "created": run["created"],
        "state": "complete" if run["certificate"] else "running" if run.get("active") else "paused",
        "spec": spec,
        "generation": len(history) - 1,
        "trials": len(entries) - 1,
        "rejected": sum("rejected" in r for r in entries.values()),
        "duplicates": sum(g["duplicates"] for g in history),
        "changes": changes,
        "best": best,
        "formula": ex.formula(best["program"], spec["variables"]),
        "lineage": [entries[i] for i in sorted(ancestry)],
        "proposals": proposals,
        "certificate": run["certificate"],
    }


def render(data):
    spec = data["spec"]
    fit = spec["task"] == "fit"
    label = "training error" if fit else "points"
    context = "integer formula" if fit else f"{spec['dimension']}D cap set"
    if data["target"]:
        context += f" · H{data['target']}"
    lines = [
        f"### X{data['id']} · {context} · {data['state']}",
        "",
        f"Generation {data['generation']}/{spec['generations']} · seed {spec['seed']} · population {spec['population']} · {data['trials']} trials · {data['rejected']} rejected",
        "",
        f"**{'Formula' if fit else 'Priority rule'}**  `{data['formula']}`",
        "",
        f"Best {label} · "
        + " → ".join(f"{abs(s['fitness'])} (G{s['generation']})" for s in data["changes"]),
        "",
    ]
    if "origin" in spec:
        lines.extend(data_selection.description(spec["origin"]))
    for note in data["proposals"]:
        lines.extend(
            [f"Model proposal · {spec['model']} · G{note['generation']} · {note['status']}", ""]
        )
    cert = data["certificate"]
    if not cert:
        lines.append("Final check pending.")
    elif fit:
        loss = cert["test_error"]
        lines.extend(
            [
                f"Withheld total absolute error · {loss if loss is not None else 'arithmetic bound exceeded'} across {cert['test_count']} inputs.",
                "",
                "Finite samples cannot establish a universal formula.",
            ]
        )
    else:
        lines.extend(
            [
                f"Checked {cert['triples_checked']:,} triples. This construction gives a lower bound of {len(cert['points'])} points. Optimality remains untested.",
                "",
                " ".join("`" + "".join(map(str, p)) + "`" for p in cert["points"]),
            ]
        )
    if data.get("replayed"):
        lines.extend(["", "Offline replay matched every generation and the final check."])
    return "\n".join(lines)


def execute(db, args):
    if args.task in ("status", "replay"):
        db.execute("BEGIN")
        run = read(db, args.experiment)
        if args.task == "replay":
            replay(run)
    else:
        with campaign.exclusive(args.database), campaign.pause_on_interrupt() as stop:
            key = args.experiment if args.task == "resume" else start(db, args)
            run = read(db, key)
            prior_art.progress(f"X{run['id']} · {args.database}")
            if not run["certificate"]:
                with db:
                    db.execute("CREATE TABLE IF NOT EXISTS active_evolution(run INTEGER)")
                    db.execute("DELETE FROM active_evolution")
                    db.execute("INSERT INTO active_evolution VALUES (?)", (run["id"],))
                try:
                    if getattr(args, "rust", False):
                        with native.scorer(run["spec"]["dimension"]) as score:
                            advance(db, run, args.steps, stop, score)
                    else:
                        advance(db, run, args.steps, stop)
                finally:
                    with db:
                        db.execute("DELETE FROM active_evolution")
            run = read(db, run["id"])
    data = summarize(run)
    data["notebook"] = str(args.database)
    data["replayed"] = args.task == "replay"
    if args.json:
        return json.dumps(data, indent=2, ensure_ascii=False)
    text = render(data) + f"\n\nNotebook · {args.database}"
    if data["state"] == "paused":
        text += f"\nContinue with ./eql {shlex.quote(str(args.database))} evolve resume {run['id']}"
    return text


def all_runs(db):
    if exists(db):
        for row in db.execute("SELECT id FROM evolution ORDER BY id DESC"):
            yield read(db, row[0])


def archive(run):
    data = summarize(run)
    data["generations"] = [
        {"number": g["number"], "trials": g["trials"], "survivors": [p["id"] for p in g["pool"]]}
        for g in run["history"]
    ]
    return data


def export(db, folder):
    for run in all_runs(db):
        (folder / f"X{run['id']}.json").write_text(
            json.dumps(archive(run), ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )


def replay_file(path):
    """Rebuild an exported experiment, ignoring external paths and never contacting a model."""
    if not path.is_file() or path.stat().st_size > 16 * 1024 * 1024:
        raise ValueError("expected an experiment JSON file under 16 MiB")
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        spec = data["spec"]
        if any(
            type(spec[k]) is not int
            for k in ("seed", "population", "generations", "version", "model_calls")
        ):
            raise ValueError("invalid experiment settings")
        limits(argparse.Namespace(**spec))
        if spec["version"] != genetics.VERSION or data["state"] != "complete":
            raise ValueError("replay requires a complete experiment and matching engine version")
        if spec["task"] == "fit" and spec["variables"] == "x":
            ex.validate_dataset(spec["data"])
        elif (
            spec["task"] != "cap-set"
            or type(spec["dimension"]) is not int
            or spec["dimension"] not in (3, 4, 5)
            or spec["variables"] != ex.VARIABLES[: spec["dimension"]]
        ):
            raise ValueError("unknown objective")
        calls = spec["model_calls"]
        if not 0 <= calls <= min(8, spec["generations"]):
            raise ValueError("invalid proposal budget")
        proposals = {}
        for item in data["proposals"]:
            if "program" in item:
                ex.spans(item["program"], spec["variables"])
                note = {"program": item["program"]}
            else:
                note = {"error": item["error"]}
            proposals[item["generation"]] = note
        if set(proposals) != {1 + i * spec["generations"] // calls for i in range(calls)}:
            raise ValueError("invalid proposal schedule")
        history = []
        parents = []
        cache = set()
        for n in range(spec["generations"] + 1):
            g = genetics.generation(spec, n, parents, proposals.get(n), cache)
            history.append(g)
            parents = g["pool"]
        run = {
            "id": data["id"],
            "target": data["target"],
            "created": data["created"],
            "spec": spec,
            "proposals": proposals,
            "history": history,
            "certificate": ex.certificate(parents[0], spec),
        }
        if archive(run) != data:
            raise ValueError("replay mismatch in the exported search or final check")
        return f"Offline replay matched {len(history) - 1} generations and the final check."
    except (KeyError, IndexError, TypeError, AttributeError, RecursionError) as exc:
        raise ValueError("invalid experiment archive") from exc
