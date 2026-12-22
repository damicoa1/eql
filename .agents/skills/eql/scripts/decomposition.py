"""Split a Lean proposition into lemmas, prove each and check the assembled theorem."""

import argparse
import json
import tempfile
from pathlib import Path

import campaign
import prior_art
import proof
import refinement
import research

RULES = {
    "search": "proof search",
    "and": "conjunction",
    "iff": "both implications",
    "not_or": "negated disjunction",
    "nat": "natural number induction",
    "list": "list induction",
    "sign": "integer sign cases",
}


def plan(root, goal):
    # Pass a string to the term parser, never splice input into command syntax.
    template = Path(__file__).with_name("Planner.lean").read_text(encoding="utf-8")
    with tempfile.TemporaryDirectory() as temp:
        folder = Path(temp).resolve()
        command = "eqlPlan " + json.dumps(goal, ensure_ascii=False)
        (folder / "Plan.lean").write_text(template + "\n" + command + "\n", encoding="utf-8")
        response = proof.run_tool(
            root,
            folder,
            "lean",
            "--json",
            "-j1",
            "-M2048",
            "-DautoImplicit=false",
            "-DwarningAsError=true",
            "Plan.lean",
        )
    info = json.loads(response)
    if info.get("severity") != "information":
        raise ValueError("Lean could not plan this proposition")
    tree = json.loads(info["data"])
    # Always bind the root to the user's text, including the original quantifiers.
    tree["goal"] = goal
    nodes = []
    seen = {}

    def visit(branch):
        statement = branch["goal"]
        proof.target(statement, "supports")
        if len(statement) > 2048 or branch["arity"] > 32:
            raise ValueError("simplify the statement or split off a smaller lemma")
        if statement in seen:
            return seen[statement]
        deps = [visit(child) for child in branch["children"]]
        number = len(nodes) + 1
        if number > 15:
            raise ValueError("decomposition exceeds 15 nodes. Choose a smaller subproblem.")
        nodes.append(
            {
                "id": number,
                "goal": statement,
                "rule": branch["rule"],
                "arity": branch["arity"],
                "depends": deps,
            }
        )
        seen[statement] = number
        return number

    visit(tree)
    return nodes


def combine(node):
    left, right = (f"part{i}" for i in node["depends"])
    rule = node["rule"]
    if rule == "nat":
        return [
            "intro x",
            "induction x with",
            f"| zero => exact {left}",
            f"| succ n ih => exact {right} n ih",
        ]
    if rule == "list":
        return [
            "intro x",
            "induction x with",
            f"| nil => exact {left} [] rfl",
            f"| cons hd tl ih => exact {right} hd tl ih",
        ]
    if rule == "sign":
        return ["intro x", "by_cases h : 0 ≤ x", f"· exact {left} x h", f"· exact {right} x h"]
    args = " ".join(f"arg{i}" for i in range(node["arity"]))
    lines = ["intro " + args] if args else []
    a, b = (f"(@{part} {args})" if args else part for part in (left, right))
    if rule == "not_or":
        return [*lines, f"exact fun h => Or.elim h {a} {b}"]
    constructor = {"and": "And.intro", "iff": "Iff.intro"}[rule]
    return [*lines, f"exact {constructor} {a} {b}"]


def assemble(db, nodes, node):
    """Emit one self-contained Std theorem with each transitive prerequisite once."""
    needed = set(node["depends"])
    for child in reversed(nodes[: node["id"] - 1]):
        if child["id"] in needed:
            needed.update(child["depends"])
    lines = ["import Std", "", f"theorem assembled : {node['goal']} := by"]
    for child in nodes:
        if child["id"] not in needed:
            continue
        key = child["verification"]
        row = db.execute("SELECT * FROM verification WHERE id=?", (key,)).fetchone()
        if not row:
            raise ValueError(f"missing dependency V{key}")
        checked = proof.load(row)
        if checked["status"] != "verified" or checked["statement"] != child["goal"]:
            raise ValueError(f"V{key} does not verify the required lemma")
        if child["rule"] == "search":
            _, statement, code = proof.parse(row["source"])
            body = refinement.validate([line.strip() for line in code.splitlines()[3:]])
            if statement != child["goal"] or refinement.source(statement, body) != row["source"]:
                raise ValueError(f"unexpected proof source for V{key}")
        else:
            body = combine(child)
        lines.append(f"  have part{child['id']} : {child['goal']} := by")
        lines.extend(f"    {line}" for line in body)
    lines.extend("  " + line for line in combine(node))
    source = "\n".join(lines) + "\n"
    if len(source.encode()) > proof.MAX_SOURCE:
        raise ValueError("assembled proof exceeds 64 KiB")
    return source


def options(parser, positive, standalone=False):
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("expect", nargs="?", help="closed Lean proposition")
    if standalone:
        parser.add_argument("--database", type=Path, help="new notebook file")
    else:
        mode.add_argument(
            "--from-verification",
            type=positive,
            metavar="V",
            help="split the target of a rejected verification",
        )
        mode.add_argument("--resume", type=positive, metavar="D")
        mode.add_argument("--status", type=positive, metavar="D")
        parser.add_argument("--hypothesis", type=positive, help="link only the final theorem to H")
    parser.add_argument("--effect", choices=("supports", "challenges"))
    parser.add_argument(
        "--attempts", type=positive, help="attempts per distinct leaf, 1–8 (default 4)"
    )
    parser.add_argument("--model", help="installed Ollama model for lemma repairs")
    parser.add_argument(
        "--model-calls", type=positive, help="total calls shared by leaves, up to 8"
    )
    parser.add_argument(
        "--plan-only", action="store_true", help="save the graph before proof search"
    )
    parser.add_argument("--steps", type=positive, help="pause after this many nodes")
    parser.add_argument("--json", action="store_true")


def prepare(args, db=None):
    if getattr(args, "from_verification", None):
        proof.repair_target(db, args)
    args.effect = args.effect or "supports"
    args.expect = (args.expect or "").strip()
    goal = proof.target(args.expect, args.effect)
    limit = args.attempts or 4
    if len(goal) > 2048 or not 1 <= limit <= 8:
        raise ValueError("use at most 2048 characters and 1–8 attempts per lemma")
    if args.plan_only and args.steps:
        raise ValueError("choose --plan-only or --steps")
    if args.model_calls and not args.model:
        raise ValueError("--model-calls requires --model")
    args.root = proof.installation()
    args.nodes = plan(args.root, goal)
    leaves = sum(n["rule"] == "search" for n in args.nodes)
    maximum = min(8, (limit - 1) * leaves)
    calls = (args.model_calls or min(leaves, maximum)) if args.model else 0
    if args.model and not 1 <= calls <= maximum:
        raise ValueError(f"allow at least two attempts per lemma and at most {maximum} model calls")
    return {
        "goal": goal,
        "starting_verification": getattr(args, "from_verification", None),
        "expect": args.expect,
        "effect": args.effect,
        "hypothesis": args.hypothesis,
        "limit": limit,
        "model": args.model,
        "calls": calls,
        "digest": research.installed([args.model])[args.model] if args.model else None,
    }


def exists(db):
    return db.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='decomposition'"
    ).fetchone()


def start(db, args, budget):
    config = getattr(args, "config", None) or prepare(args, db)
    nodes = args.nodes
    leaves = [n for n in nodes if n["rule"] == "search"]
    with db:
        db.execute("BEGIN IMMEDIATE")
        proof.available(db, args, budget)
        db.execute("""CREATE TABLE IF NOT EXISTS decomposition(
            id INTEGER PRIMARY KEY, created TEXT NOT NULL, config TEXT NOT NULL, nodes TEXT NOT NULL)""")
        # Partition the call limit once so retries or resuming an individual P cannot overspend.
        share, extra = divmod(config["calls"], len(leaves))
        for index, leaf in enumerate(leaves):
            settings = dict(config, seed=None, calls=share + int(index < extra))
            if len(nodes) > 1:
                settings.update(
                    goal=leaf["goal"], expect=leaf["goal"], hypothesis=None, effect="supports"
                )
            leaf["search"] = refinement.insert(db, settings)
        return db.execute(
            "INSERT INTO decomposition(created,config,nodes) VALUES(?,?,?)",
            (campaign.stamp(), json.dumps(config), json.dumps(nodes)),
        ).lastrowid


def load(db, key):
    row = exists(db) and db.execute("SELECT * FROM decomposition WHERE id=?", (key,)).fetchone()
    if not row:
        raise ValueError(f"unknown decomposition D{key}")
    config, nodes = json.loads(row["config"]), json.loads(row["nodes"])
    if nodes[-1]["goal"] != proof.target(config["expect"], config["effect"]):
        raise ValueError("inconsistent decomposition target")
    for number, n in enumerate(nodes, 1):
        if (
            n["id"] != number
            or n["rule"] not in RULES
            or len(n["depends"]) != (0 if n["rule"] == "search" else 2)
            or any(d < 1 or d >= number for d in n["depends"])
        ):
            raise ValueError("invalid lemma dependencies")
        if n["rule"] == "search":
            run = refinement.load(db, n["search"])
            settings = run["config"]
            if settings["goal"] != n["goal"] or settings["hypothesis"] != (
                config["hypothesis"] if len(nodes) == 1 else None
            ):
                raise ValueError("lemma search target changed")
            n["state"] = run["state"] if run["state"] in ("verified", "exhausted") else "ready"
            n["attempts"] = len(run["attempts"])
            if n["state"] == "verified":
                n["verification"] = run["attempts"][-1]["verification"]
        else:
            deps = [nodes[i - 1]["state"] for i in n["depends"]]
            if any(s in ("blocked", "exhausted", "rejected") for s in deps):
                n["state"] = "blocked"
            else:
                n["state"] = "ready" if all(s == "verified" for s in deps) else "waiting"
        if "verification" in n:
            key_v = n["verification"]
            record = db.execute("SELECT * FROM verification WHERE id=?", (key_v,)).fetchone()
            if not record:
                raise ValueError(f"missing dependency V{key_v}")
            result = proof.load(record)
            final = number == len(nodes)
            if (
                n["state"] not in ("ready", "verified")
                or result["expect"] != (config["expect"] if final else n["goal"])
                or result["effect"] != (config["effect"] if final else "supports")
                or result["hypothesis"] != (config["hypothesis"] if final else None)
                or (result["status"] == "verified" and result.get("statement") != n["goal"])
            ):
                raise ValueError(f"V{key_v} does not match the decomposition")
            n["state"] = result["status"]
            if result["evidence"]:
                n["evidence"] = result["evidence"]
    state = "paused" if any(n["state"] == "ready" for n in nodes) else nodes[-1]["state"]
    return {"id": key, "created": row["created"], "config": config, "nodes": nodes, "state": state}


def advance(db, args, key, budget, stop):
    data = load(db, key)
    if args.plan_only or data["state"] != "paused":
        return data
    config = data["config"]
    request = argparse.Namespace(
        root=getattr(args, "root", None) or proof.installation(),
        hypothesis=config["hypothesis"],
        expect=config["expect"],
        effect=config["effect"],
    )
    for _ in range(args.steps or len(data["nodes"])):
        if data["state"] != "paused" or stop.is_set():
            break
        proof.available(db, request, budget)
        nodes = data["nodes"]
        node = next(n for n in nodes if n["state"] == "ready")
        prior_art.progress(f"D{key} · L{node['id']} · {RULES[node['rule']]}")
        if node["rule"] == "search":
            run = refinement.load(db, node["search"])
            child = argparse.Namespace(database=args.database, steps=None)
            refinement.advance(db, child, run, budget, stop)
        else:
            source = assemble(db, nodes, node)
            target = (
                request
                if node is nodes[-1]
                else argparse.Namespace(
                    root=request.root, expect=node["goal"], effect="supports", hypothesis=None
                )
            )
            target.source = source
            with db:
                result = proof.verify(db, target, budget)
                # Save only the assembly reference. Leaf progress lives in the P records.
                path = f"$[{node['id'] - 1}].verification"
                db.execute(
                    "UPDATE decomposition SET nodes=json_set(nodes,?,?) WHERE id=?",
                    (path, result["verification"], key),
                )
        data = load(db, key)
    return data


def render(data):
    nodes = data["nodes"]
    total = sum(n["state"] == "verified" for n in nodes)
    lines = [f"D{data['id']} · {data['state']} · {total}/{len(nodes)} verified", ""]
    if data["config"].get("starting_verification"):
        lines.extend([f"Starting point · V{data['config']['starting_verification']}", ""])
    for n in nodes:
        label = f"L{n['id']} · {RULES[n['rule']]} · {n['state']}"
        if "search" in n:
            label += f" · P{n['search']}"
        if "verification" in n:
            label += f" · V{n['verification']}"
        if "evidence" in n:
            label += f" · E{n['evidence']}"
        if n["depends"]:
            label += " · needs " + ", ".join(f"L{i}" for i in dict.fromkeys(n["depends"]))
        lines.extend([f"- {label}", f"  - `{n['goal']}`"])
    if data["state"] == "verified":
        lines.extend(
            ["", f"Lean and Nanoda accepted the final theorem · V{nodes[-1]['verification']}"]
        )
    elif data["state"] == "paused":
        lines.extend(["", f"Continue with `decompose --resume {data['id']}`."])
    else:
        lines.extend(["", "The final theorem remains unresolved. Inspect the failed checks."])
    return "\n".join(lines)


def execute(db, args, budget):
    status, resume = getattr(args, "status", None), getattr(args, "resume", None)
    if (status or resume) and any(
        (
            args.model,
            args.model_calls,
            args.hypothesis,
            args.effect,
            args.attempts,
            args.plan_only,
            status and args.steps,
        )
    ):
        raise ValueError("saved decomposition settings cannot be overridden")
    if status:
        data = load(db, status)
    else:
        with campaign.exclusive(args.database), campaign.pause_on_interrupt() as stop:
            key = resume or start(db, args, budget)
            data = advance(db, args, key, budget, stop)
        args.rejected = data["state"] not in ("verified", "paused")
    data["database"] = str(args.database)
    return json.dumps(data, ensure_ascii=False, indent=2) if args.json else render(data)


def all_runs(db):
    if exists(db):
        for row in db.execute("SELECT id FROM decomposition ORDER BY id"):
            yield load(db, row[0])


def export(db, folder):
    for data in all_runs(db):
        (folder / f"D{data['id']}.json").write_text(
            json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
