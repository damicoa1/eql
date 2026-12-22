"""Local research notebook with evidence, experiments and Lean proof verification."""

import argparse
import hashlib
import os
import re
import sqlite3
import sys
import tempfile
from contextlib import closing
from pathlib import Path
from urllib.parse import urlsplit

import agent_reports
import campaign
import decomposition
import evolution
import experiment_loop
import exploration
import laboratory
import lemmas
import onboarding
import orchestration
import prior_art
import proof
import recovery
import red_team
import refinement
import terminal_ui
import tournament
import workspace

SCHEMA = """
CREATE TABLE problem(question TEXT, scope TEXT, success TEXT, budget INTEGER);
CREATE TABLE source(id INTEGER PRIMARY KEY, url TEXT UNIQUE, note TEXT);
CREATE TABLE hypothesis(id INTEGER PRIMARY KEY, claim TEXT UNIQUE, approach TEXT,
    parent INTEGER REFERENCES hypothesis);
CREATE TABLE evidence(id INTEGER PRIMARY KEY, hypothesis INTEGER REFERENCES hypothesis,
    kind TEXT, effect TEXT, method TEXT, finding TEXT);
CREATE TABLE artifact(evidence INTEGER REFERENCES evidence, name TEXT, content BLOB,
    digest TEXT, PRIMARY KEY(evidence, name));
CREATE TABLE review(id INTEGER PRIMARY KEY, last_check INTEGER REFERENCES evidence,
    fit TEXT, verdict TEXT, critique TEXT, next_step TEXT);
PRAGMA user_version = 1;
"""
MAX_BYTES = 2 * 1024 * 1024


def required(value):
    value = value.strip()
    if not value:
        raise argparse.ArgumentTypeError("provide a nonempty value")
    return value


def positive(value):
    n = int(value)
    if n < 1:
        raise argparse.ArgumentTypeError("expected a positive integer")
    return n


QUICK_START = f"""eql {onboarding.VERSION} · local research notebook

Start here
  eql chat                            Open the optional research workspace
  eql menu                            Search commands with the keyboard
  eql doctor                          Check core files and optional tools
  eql demo                            Recover five hidden rules offline
  eql benchmark teams                 Preview a solo versus team experiment
  eql NOTEBOOK health                 Check integrity without generation
  eql NOTEBOOK backup FILE            Save a private, checksummed backup
  eql restore FILE NEW_NOTEBOOK       Restore without overwriting data

Campaigns
  eql setup                          List local models
  eql setup --model NAME             Save a project default
  eql investigate "Question"         Start a fixed team
  eql investigate "Question" --swarm auto --usage
  eql investigate "Question" --swarm adaptive --plan
  eql investigate "Question" --tournament 3 --swarm adaptive --plan
  eql investigate "Question" --tournament 2 --generations 3 --patience 1 --plan
  eql investigate "Question" --red-team --model NAME
  eql NOTEBOOK red-team --checks-only
  eql NOTEBOOK standings

Agent evaluation
  eql eval run --model NAME          Run 12 local challenges
  eql eval                           List saved scores
  eql eval --help                    Inspect, compare or enable scores

Scientific memory
  eql memory add NOTEBOOK            Save or refresh project memory
  eql memory search "Question"       Find earlier checks
  eql memory agents                  Compare saved agent history
  eql memory --help                  Inspect or forget snapshots
  eql loop @name --memory            Recall matching training checks

Inspect
  eql usage [--full]                 Campaign totals for this project
  eql agents [--watch]               Latest team and progress
  eql agent A1 --full                Assignment and saved response
  eql logs [--agent A1]              Timeline
  eql NOTEBOOK rate A1 4 --note "Feedback"

Datasets
  eql explore @name --swarm auto --budget 5
  eql loop @name --output y --budget 5
  eql data                           List registered datasets
  eql data github OWNER/REPO         Browse GitHub datasets
  eql data setup                     Check optional connectors
  eql data browse URI                List cloud objects or tables
  eql data profile FILE              Inspect measurements
  eql data --help                    Import, validate or compare

More tools
  eql research --help     eql lab --help
  eql prior-art --help    eql prove --help
  eql benchmark --help    eql evolve --help
  eql probe --help        eql --help"""


def arguments():
    parser = argparse.ArgumentParser(
        prog="eql",
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=QUICK_START,
    )
    parser.add_argument("--version", action="version", version=f"eql {onboarding.VERSION}")
    parser.add_argument("database", type=Path, help="path to a campaign SQLite file")
    commands = parser.add_subparsers(dest="action", metavar="COMMAND", required=True)

    init = commands.add_parser("init", help="fix the research question and evidence budget")
    for name in ("question", "scope", "success"):
        init.add_argument("--" + name, type=required, required=True)
    init.add_argument("--budget", type=positive, default=8, help="maximum check records")

    source = commands.add_parser("source", help="annotate a prior result")
    source.add_argument("url", type=required)
    source.add_argument("note", type=required)

    proposal = commands.add_parser("propose", help="open a hypothesis or revise an earlier one")
    proposal.add_argument("claim", type=required)
    proposal.add_argument("--approach", type=required, required=True)
    proposal.add_argument("--parent", type=positive)

    check = commands.add_parser("check", help="record an observation and optional snapshots")
    check.add_argument("hypothesis", type=positive)
    check.add_argument("effect", choices=("supports", "challenges", "inconclusive"))
    check.add_argument("finding", type=required)
    check.add_argument(
        "--kind",
        required=True,
        choices=(
            "example",
            "numerical",
            "counterexample",
            "exhaustive",
            "argument",
            "literature",
        ),
    )
    check.add_argument("--method", type=required, required=True, help="how to reproduce or inspect")
    check.add_argument(
        "--file", type=Path, action="append", default=[], help="small evidence file, repeatable"
    )

    review = commands.add_parser("review", help="assess the evidence to date")
    review.add_argument("hypothesis", type=positive)
    review.add_argument("verdict", choices=("open", "supported", "refuted"))
    review.add_argument("--fit", choices=("target", "step", "mismatch"), required=True)
    review.add_argument("--critique", type=required, required=True)
    review.add_argument("--next", dest="next_step", type=required, required=True)

    experiment_loop.options(
        commands.add_parser("loop", help="inspect, resume or replay numerical experiments"),
        positive,
    )
    exploration.options(commands.add_parser("explore", help="inspect or replay dataset checks"))
    orchestration.options(commands.add_parser("research", help=orchestration.__doc__), positive)
    laboratory.options(commands.add_parser("lab", help=laboratory.__doc__))
    lemmas.options(commands.add_parser("learn", help=lemmas.__doc__), positive)
    lemmas.catalog(commands.add_parser("lemmas", help="list or search learned lemmas"))
    decomposition.options(commands.add_parser("decompose", help=decomposition.__doc__), positive)
    refinement.options(commands.add_parser("prove", help=refinement.__doc__), positive)
    proof.options(commands.add_parser("verify", help="check a Lean theorem with Nanoda"), positive)
    recheck = commands.add_parser("recheck", help="check a trusted stored proof again")
    recheck.add_argument("verification", type=positive)
    recheck.add_argument("--json", action="store_true")
    prior_art.commands(commands, required, positive)
    campaign.commands(commands, required, positive)
    red_team.command(commands, positive)
    for name, description in agent_reports.COMMANDS.items():
        agent_reports.options(commands.add_parser(name, help=description), name, positive)
    evolution.tasks(
        commands.add_parser("evolve", help="run or replay a scored experiment"), positive, True
    )
    recovery.commands(commands)
    commands.add_parser("report", help="write the current Markdown report to stdout")
    export = commands.add_parser("export", help="save report and evidence in a fresh directory")
    export.add_argument("folder", type=Path)
    return parser


def create(args):
    path = args.database
    path.parent.mkdir(parents=True, exist_ok=True)
    # Exclusive creation prevents accidentally resetting a previous investigation.
    os.close(os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600))
    try:
        with closing(sqlite3.connect(path)) as db, db:
            db.executescript(SCHEMA)
            db.execute(
                "INSERT INTO problem VALUES (?,?,?,?)",
                (args.question, args.scope, args.success, args.budget),
            )
            if hasattr(args, "lab_spec"):
                laboratory.start(db, args.lab_spec, args.lab_budget)
    except Exception:
        path.unlink()
        raise
    return f"Created {path} with a budget of {args.budget} checks."


def attach(db, check_id, files):
    remaining = MAX_BYTES
    for path in files:
        if not re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_.-]{0,100}", path.name):
            raise ValueError(
                "use a simple filename with letters, digits, dots, underscores or hyphens"
            )
        if not path.is_file() or path.is_symlink():
            raise ValueError(f"expected a regular file at {path}")
        with path.open("rb") as handle:
            data = handle.read(remaining + 1)
        remaining -= len(data)
        if remaining < 0:
            raise ValueError("snapshots exceed 2 MiB for this check")
        db.execute(
            "INSERT INTO artifact VALUES (?,?,?,?)",
            (check_id, path.name, data, hashlib.sha256(data).hexdigest()),
        )


def record(db, args):
    if args.action == "source":
        url = urlsplit(args.url)
        if url.scheme not in ("http", "https") or not url.hostname or url.username is not None:
            raise ValueError("supply an HTTP(S) source without credentials")
        cursor = db.execute("INSERT INTO source(url,note) VALUES (?,?)", (args.url, args.note))
        return f"Recorded source S{cursor.lastrowid}."

    if args.action == "propose":
        if (
            args.parent
            and not db.execute("SELECT 1 FROM hypothesis WHERE id=?", (args.parent,)).fetchone()
        ):
            raise ValueError(f"parent H{args.parent} must already exist")
        cursor = db.execute(
            "INSERT INTO hypothesis(claim,approach,parent) VALUES (?,?,?)",
            (args.claim, args.approach, args.parent),
        )
        return f"Opened hypothesis H{cursor.lastrowid}."

    h = args.hypothesis
    if not db.execute("SELECT 1 FROM hypothesis WHERE id=?", (h,)).fetchone():
        raise ValueError(f"unknown hypothesis H{h}")
    if args.action == "check":
        used, limit = budget(db)
        if used >= limit:
            raise ValueError("check budget exhausted. Review the evidence and generate a report.")
        cursor = db.execute(
            "INSERT INTO evidence(hypothesis,kind,effect,method,finding) VALUES (?,?,?,?,?)",
            (h, args.kind, args.effect, args.method, args.finding),
        )
        attach(db, cursor.lastrowid, args.file)
        return f"Recorded E{cursor.lastrowid} for H{h}. {limit - used - 1} checks left."

    checks = evidence(db, h)
    if not checks:
        raise ValueError("record a check before reviewing")
    effects = {c["effect"] for c in checks}
    if args.fit == "mismatch" and args.verdict != "open":
        raise ValueError("an off-target result must stay open")
    if args.verdict == "supported" and ("supports" not in effects or "challenges" in effects):
        raise ValueError(
            "support requires positive evidence without unresolved challenges. Revise the claim."
        )
    if args.verdict == "refuted" and not any(
        c["effect"] == "challenges"
        and c["kind"] in ("argument", "counterexample", "exhaustive", "formal")
        for c in checks
    ):
        raise ValueError(
            "record a decisive counterexample, argument, exhaustive or formal challenge"
        )
    db.execute(
        "INSERT INTO review(last_check,fit,verdict,critique,next_step) VALUES (?,?,?,?,?)",
        (checks[-1]["id"], args.fit, args.verdict, args.critique, args.next_step),
    )
    return f"Reviewed H{h} as {args.verdict}."


def budget(db):
    return db.execute("SELECT (SELECT count(*) FROM evidence), budget FROM problem").fetchone()


def evidence(db, h):
    return db.execute("SELECT * FROM evidence WHERE hypothesis=? ORDER BY id", (h,)).fetchall()


def report(db):
    p = db.execute("SELECT * FROM problem").fetchone()
    used, limit = budget(db)
    lines = [
        "# eql notebook",
        "",
        p["question"],
        "",
        f"**Scope**  \n{p['scope']}",
        "",
        f"**Success criteria**  \n{p['success']}",
        "",
        f"**Checks recorded**  {used} of {limit}",
        "",
        "Verdicts reflect the reviewer’s assessment. Formal checks from the verifier have a V number.",
        "",
        *experiment_loop.report(db),
        *exploration.report(db),
        *orchestration.report(db),
        *laboratory.report(db),
        "## Prior work",
        "",
    ]
    sources = db.execute("SELECT * FROM source ORDER BY id").fetchall()
    searches = prior_art.report(db)
    if not sources and not searches:
        lines.append("No sources recorded. Novelty is unassessed.")
    for source in sources:
        lines.append(f"- S{source['id']} · {source['note']} <{source['url']}>")
    for search in searches:
        lines.extend(["", search])
    if db.execute("SELECT 1 FROM hypothesis LIMIT 1").fetchone():
        lines.extend(["", "## Hypotheses", ""])
    for h, claim, approach, parent in db.execute("SELECT * FROM hypothesis ORDER BY id"):
        checks = evidence(db, h)
        reviews = db.execute(
            "SELECT r.* FROM review r JOIN evidence e ON r.last_check=e.id "
            "WHERE e.hypothesis=? ORDER BY r.id",
            (h,),
        ).fetchall()
        current = reviews and reviews[-1]["last_check"] == checks[-1]["id"]
        state = reviews[-1]["verdict"] if current else ("needs review" if checks else "untested")
        origin = f" · revision of H{parent}" if parent else ""
        lines.extend(
            [f"### H{h} · {state}{origin}", "", claim, "", f"**Approach**  \n{approach}", ""]
        )
        for c in checks:
            key = c["id"]
            lines.extend(
                [
                    f"**E{key} · {c['kind']} · {c['effect']}**  \n{c['finding']}",
                    "",
                    f"Method · {c['method']}",
                    "",
                ]
            )
            for name, digest in db.execute(
                "SELECT name,digest FROM artifact WHERE evidence=? ORDER BY name", (key,)
            ):
                lines.extend([f"- Snapshot `E{key}/{name}` · SHA-256 `{digest}`", ""])
        for review in reviews:
            label = "Current" if current and review == reviews[-1] else "Past"
            lines.extend(
                [
                    (
                        f"**{label} review through E{review['last_check']} · {review['fit']} · "
                        f"{review['verdict']}**  \n{review['critique']}"
                    ),
                    "",
                    f"Next · {review['next_step']}",
                    "",
                ]
            )
    lines.extend(lemmas.report(db))
    if decomposition.exists(db):
        lines.extend(["", "## Proof decompositions", ""])
        for graph in decomposition.all_runs(db):
            lines.extend([f"### {decomposition.render(graph)}", ""])
    if refinement.exists(db):
        lines.extend(["", "## Proof searches", ""])
        for search in refinement.searches(db):
            lines.extend([f"### {refinement.render(search)}", ""])
    lines.extend(proof.report(db))
    if evolution.exists(db):
        lines.extend(["", "## Evolutionary experiments", ""])
        for experiment in evolution.all_runs(db):
            lines.extend([evolution.render(evolution.summarize(experiment)), ""])
    runs = campaign.report(db)
    if runs:
        lines.extend(["", "## Research campaigns", ""])
        for entry in runs:
            lines.extend([entry, ""])
    return "\n".join(lines).rstrip() + "\n"


def export(db, folder):
    folder.mkdir(parents=True, mode=0o700)
    for key, name, data, digest in db.execute("SELECT * FROM artifact"):
        if Path(name).name != name or hashlib.sha256(data).hexdigest() != digest:
            raise ValueError("invalid snapshot name or checksum")
        target = folder / f"E{int(key)}"
        target.mkdir(exist_ok=True)
        with (target / name).open("xb") as output:
            output.write(data)
    experiment_loop.export(db, folder)
    exploration.export(db, folder)
    laboratory.export(db, folder)
    orchestration.export(db, folder)
    lemmas.export(db, folder)
    decomposition.export(db, folder)
    refinement.export(db, folder)
    proof.export(db, folder)
    evolution.export(db, folder)
    (folder / "report.md").write_text(report(db), encoding="utf-8")
    return f"Exported {folder / 'report.md'} and accompanying snapshots."


def run(args):
    if args.action in agent_reports.COMMANDS:
        return agent_reports.execute(args)
    if args.action == "init":
        return create(args)
    if args.action in ("health", "backup", "restore"):
        return recovery.execute(args)
    if not args.database.is_file():
        raise ValueError("campaign missing. Use init to create it.")
    with closing(agent_reports.connect(args.database, write=True)) as db, db:
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys=ON")
        db.execute("PRAGMA trusted_schema=OFF")
        if db.execute("PRAGMA user_version").fetchone()[0] != 1:
            raise ValueError("unrecognized notebook version")
        if args.action == "red-team":
            return red_team.execute(db, args)
        if args.action == "loop":
            return experiment_loop.execute(db, args)
        if args.action == "explore":
            return exploration.execute(db, args)
        if args.action == "lab":
            return laboratory.execute(db, args)
        if args.action == "research":
            return orchestration.execute(db, args, budget)
        if args.action in ("learn", "lemmas"):
            return lemmas.execute(db, args, budget)
        if args.action == "decompose":
            return decomposition.execute(db, args, budget)
        if args.action == "prove":
            return refinement.execute(db, args, budget)
        if args.action in ("verify", "recheck"):
            return proof.execute(db, args, budget)
        if args.action == "evolve":
            return evolution.execute(db, args)
        if args.action == "prior-art":
            data = prior_art.search(db, args)
            return prior_art.output(data, args)
        if args.action in ("run", "resume"):
            data = campaign.execute(db, args)
            args.failed = data["state"] in ("budget exhausted", "needs attention")
            return campaign.output(data, args)
        db.execute(
            "BEGIN"
            if args.action in ("report", "export", "papers", "status", "standings")
            else "BEGIN IMMEDIATE"
        )
        if args.action == "standings":
            return tournament.report(campaign.load(db, args.campaign), args)
        if args.action == "status":
            return campaign.output(campaign.load(db, args.campaign), args)
        if args.action == "papers":
            return prior_art.output(prior_art.load(db, args.scan), args)
        if args.action == "compare":
            return prior_art.compare(db, args)
        if args.action == "report":
            return report(db)
        if args.action == "export":
            return export(db, args.folder)
        return record(db, args)


def main():
    if len(sys.argv) == 1:
        terminal_ui.welcome(onboarding.VERSION)
        return
    if sys.argv[1:] == ["menu"]:
        command = terminal_ui.menu()
        if command:
            print(f"$ eql {command}")
            dispatch(["eql", *command.split()])
        return
    dispatch(sys.argv)


def dispatch(argv):
    quick = argv[1:2] == ["prior-art"]
    investigate = argv[1:2] == ["investigate"]
    parser = prior_art.standalone(required) if quick else arguments()
    try:
        if argv[1:2] == ["chat"]:
            import chat

            chat.main(argv[2:], create, required, positive)
            return
        if argv[1:2] == ["demo"]:
            onboarding.demo(argv[2:])
            return
        if argv[1:2] == ["doctor"]:
            onboarding.doctor(argv[2:])
            return
        if argv[1:2] == ["restore"]:
            parser = argparse.ArgumentParser(
                prog="eql restore",
                description="Restore a trusted backup to a new private notebook.",
            )
            parser.add_argument("archive", type=Path)
            parser.add_argument("database", type=Path)
            parser.add_argument("--json", action="store_true")
            parser.set_defaults(action="restore")
            print(run(parser.parse_args(argv[2:])))
            return
        if argv[1:2] == ["eval"]:
            import agent_evals

            agent_evals.main(argv[2:], positive)
            return
        if argv[1:2] == ["memory"]:
            import scientific_memory

            scientific_memory.main(argv[2:])
            return
        if argv[1:2] == ["loop"]:
            parser = experiment_loop.standalone(required, positive)
            print(experiment_loop.start(parser.parse_args(argv[2:]), create))
            return
        if argv[1:2] == ["explore"]:
            parser = exploration.standalone(required, positive)
            args = parser.parse_args(argv[2:])
            print(exploration.start(args, create))
            if getattr(args, "failed", False):
                parser.exit(
                    1, "Campaign incomplete. Numerical checks saved. Inspect the notebook status.\n"
                )
            return
        if argv[1:2] == ["data"]:
            import data_cli

            data_cli.main(argv[2:])
            return
        if argv[1:2] == ["setup"]:
            print(agent_reports.setup(argv[2:]))
            return
        if len(argv) > 1 and argv[1] in agent_reports.COMMANDS:
            name = argv[1]
            parser = argparse.ArgumentParser(
                prog=f"eql {name}", description=agent_reports.COMMANDS[name]
            )
            agent_reports.options(parser, name, positive, standalone=True)
            print(run(parser.parse_args(argv[2:])))
            return
        if argv[1:2] == ["lab"]:
            parser = argparse.ArgumentParser(prog="eql lab", description=laboratory.__doc__)
            laboratory.options(parser, standalone=True)
            args = parser.parse_args(argv[2:])
            laboratory.prepare(args, create)
            print(run(args))
            return
        if argv[1:2] == ["probe"]:
            import probes

            probes.main(argv[2:])
            return
        if argv[1:3] == ["benchmark", "teams"]:
            import team_bench

            team_bench.main(argv[3:], positive)
            return
        if argv[1:2] == ["benchmark"]:
            import benchmarks

            benchmarks.main(argv[2:])
            return
        if argv[1:2] == ["replay"]:
            parser = argparse.ArgumentParser(
                prog="eql replay", description="Recompute an exported experiment offline."
            )
            parser.add_argument("archive", type=Path)
            print(evolution.replay_file(parser.parse_args(argv[2:]).archive))
            return
        if argv[1:2] in (
            ["investigate"],
            ["evolve"],
            ["verify"],
            ["prove"],
            ["decompose"],
            ["learn"],
            ["research"],
        ):
            action = argv[1]
            if action in ("verify", "prove", "decompose", "learn", "research"):
                module = {
                    "verify": proof,
                    "prove": refinement,
                    "decompose": decomposition,
                    "learn": lemmas,
                    "research": orchestration,
                }[action]
                parser = argparse.ArgumentParser(prog=f"eql {action}", description=module.__doc__)
                module.options(parser, positive, standalone=True)
            elif investigate:
                parser = campaign.standalone(required, positive)
            else:
                parser = evolution.standalone(positive)
            args = parser.parse_args(argv[2:])
            args.hypothesis = None
            if action == "research":
                args.config = orchestration.prepare(args, args.question)
                args.scope = (
                    args.expect
                    or "Investigate the question within the available tools and evidence."
                )
                args.success = "Reproduce a scoped result or identify the remaining gap."
            elif action in ("prove", "decompose", "learn"):
                args.config = module.prepare(args)
                args.question = "Can the target be proved within the search budget?"
                args.scope = args.config["goal"]
                args.success = "A candidate passes Lean, the axiom audit and Nanoda."
            elif action == "verify":
                proof.prepare(args)
                args.question = "Does the Lean proof establish the stated proposition?"
                args.scope = args.expect or "The submitted theorem over Lean Std"
                args.success = (
                    "Lean accepts the proof, its axioms pass audit and Nanoda checks the export."
                )
            elif investigate:
                args.preflight = campaign.preflight(args)
                if args.plan:
                    print(campaign.adaptive.preview(args))
                    return
            else:
                args.spec = evolution.prepare(args)
                args.question, args.scope, args.success = evolution.problem(args.spec)
            if not args.database:
                workspace.state_dir().mkdir(exist_ok=True)
                prefix = "campaign" if investigate else action
                args.database = (
                    Path(tempfile.mkdtemp(dir=workspace.state_dir(), prefix=prefix + "-"))
                    / "notebook.sqlite"
                )
            args.budget = 8
            create(args)
            prior_art.progress(f"Notebook · {args.database}")
            args.action = "run" if investigate else action
        elif quick:
            args = parser.parse_args(argv[2:])
            prior_art.validate(args)
            prior_art.papers.queries(args.claim, args.query)
            args.database = prior_art.notebook(args.claim)
            if not args.database.exists():
                create(
                    argparse.Namespace(
                        database=args.database,
                        budget=8,
                        question="Has this result appeared before?",
                        scope=args.claim,
                        success="Locate an earlier equivalent or stronger result with matching assumptions.",
                    )
                )
                run(
                    argparse.Namespace(
                        database=args.database,
                        action="propose",
                        claim=args.claim,
                        approach="Compare published results and their scope.",
                        parent=None,
                    )
                )
            args.action = "prior-art"
            args.hypothesis = 1
        else:
            args = parser.parse_args(argv[1:])
        print(run(args).rstrip())
        if getattr(args, "rejected", False):
            parser.exit(1)
        if getattr(args, "failed", False):
            parser.exit(1, "Campaign incomplete. Inspect the saved status before continuing.\n")
    except KeyboardInterrupt:
        parser.exit(
            130, "Interrupted. Finished checkpoints are saved. Use status before resuming.\n"
        )
    except (OSError, ValueError, OverflowError, sqlite3.Error) as error:
        parser.exit(1, f"eql error · {error}\n")


if __name__ == "__main__":
    os.umask(0o077)
    if workspace.state_dir().is_symlink():
        sys.exit("eql error · choose a project with a local .eql directory")
    main()
