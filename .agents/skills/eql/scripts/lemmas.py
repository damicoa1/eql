"""Discover an intermediate lemma for a stalled proof and retain verified, useful results."""

import argparse
import hashlib
import json
from http.client import HTTPException
from pathlib import Path

import campaign
import prior_art
import proof
import research
from conjectures import (
    RELATIONS,
    candidate,
    helper_source,
    key,
    observations,
    propose,
    suggest,
    target_source,
    unpack,
)

FORMAT = "eql-lemmas-v1"


def options(parser, positive, standalone=False):
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("expect", nargs="?", help="universal Lean target over Nat, Int or List Nat")
    if standalone:
        parser.add_argument("--database", type=Path, help="new notebook file")
    else:
        mode.add_argument(
            "--from-verification", type=positive, metavar="V", help="repair a rejected theorem"
        )
        mode.add_argument("--resume", type=positive, metavar="R")
        mode.add_argument("--status", type=positive, metavar="R")
        parser.add_argument("--hypothesis", type=positive)
    parser.add_argument(
        "--effect",
        choices=("supports", "challenges"),
        help="challenges tests a counterexample at zero or the empty list",
    )
    parser.add_argument("--library", type=Path, help="lemmas.json from an earlier export")
    parser.add_argument(
        "--attempts", type=positive, help="total candidate budget (default 5, maximum 10)"
    )
    parser.add_argument("--steps", type=positive, help="pause after N candidates")
    parser.add_argument("--model", help="installed local Ollama model for proposing statements")
    parser.add_argument(
        "--model-calls", type=positive, help="model budget within attempts (default up to 3)"
    )
    parser.add_argument("--json", action="store_true")


def catalog(parser):
    parser.add_argument("--search", help="filter statements by substring")
    parser.add_argument("--json", action="store_true")


def exists(db):
    return db.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='lemma_run'"
    ).fetchone()


def checked(db, number, statement, source):
    row = db.execute("SELECT * FROM verification WHERE id=?", (number,)).fetchone()
    if not row:
        raise ValueError(f"missing lemma verification V{number}")
    result = proof.load(row)
    if (
        result["status"] != "verified"
        or result.get("statement") != statement
        or row["source"] != source
    ):
        raise ValueError(f"V{number} does not match the lemma record")


def library(db):
    if not exists(db):
        return []
    entries = []
    for row in db.execute("SELECT * FROM lemma ORDER BY id"):
        item = dict(row)
        cfg = load(db, item["run"])["config"]
        statement = item["statement"]
        checked(db, item["verification"], statement, helper_source(statement))
        checked(db, item["conclusion"], cfg["goal"], target_source(cfg, statement))
        entries.append(item)
    return entries


def pack(entries):
    statements = [e["statement"] for e in entries]
    return {
        "format": FORMAT,
        "statements": statements,
        "sha256": hashlib.sha256(json.dumps(statements).encode()).hexdigest(),
    }


def external(path):
    if not path:
        return []
    if path.is_symlink() or not path.is_file() or path.stat().st_size > 1024 * 1024:
        raise ValueError("choose a regular lemmas.json up to 1 MiB")
    data = json.loads(path.read_text(encoding="utf-8"))
    if not (isinstance(data, dict) and isinstance(data.get("statements"), list)) or data.get(
        "format"
    ) not in (FORMAT, "discovery-lemmas-v1"):
        raise ValueError("expected an exported lemma library")
    entries = []
    for statement in data["statements"]:
        _, _, body = unpack(statement)
        if candidate(statement, body) != statement:
            raise ValueError("noncanonical library entry")
        entries.append({"statement": statement})
    if data != {**pack(entries), "format": data["format"]}:
        raise ValueError("library format or checksum mismatch")
    return entries


def ranked(goal, entries):
    domain, count, parts = key(goal)
    seen = {key(goal)}
    ranked = []
    for item in entries:
        current = key(item["statement"])
        if current in seen or current[:2] != (domain, count):
            continue
        seen.add(current)
        # Prefer shared operations and terms over accidental overlap in binder names.
        terms = set(current[2]) - set(RELATIONS) - {"(", ")"}
        shared = terms.intersection(parts)
        if not shared.difference({"v0", "v1", "v2"}):
            continue
        score = len(shared) / max(1, len(terms.union(parts)))
        if score:
            ranked.append((score, item))
    return [item for _, item in sorted(ranked, key=lambda p: -p[0])]


def prepare(args, db=None):
    if getattr(args, "from_verification", None):
        proof.repair_target(db, args)
    args.expect = (args.expect or "").strip()
    args.effect = args.effect or "supports"
    unpack(args.expect)
    limit = args.attempts or 5
    calls = (args.model_calls or min(3, limit)) if args.model else 0
    if not 1 <= limit <= 10 or calls > min(6, limit) or (args.model_calls and not args.model):
        raise ValueError(
            "choose 1–10 attempts and at most six model calls within that budget with --model"
        )
    if args.model:
        research.validate_model(args.model)
    args.root = proof.installation()
    saved = library(db) if db is not None else []
    choices = ranked(args.expect, saved + external(args.library))
    return {
        "goal": proof.target(args.expect, args.effect),
        "expect": args.expect,
        "effect": args.effect,
        "hypothesis": args.hypothesis,
        "seed": getattr(args, "from_verification", None),
        "limit": limit,
        "model": args.model,
        "calls": calls,
        "library": choices[: min(3, limit)],
    }


def start(db, args, budget):
    cfg = getattr(args, "config", None) or prepare(args, db)
    with db:
        db.execute("BEGIN IMMEDIATE")
        proof.available(db, args, budget)
        db.execute(
            "CREATE TABLE IF NOT EXISTS lemma_run(id INTEGER PRIMARY KEY,payload TEXT NOT NULL)"
        )
        db.execute("""CREATE TABLE IF NOT EXISTS lemma(
            id INTEGER PRIMARY KEY, statement TEXT NOT NULL UNIQUE, run INTEGER REFERENCES lemma_run,
            verification INTEGER REFERENCES verification, conclusion INTEGER REFERENCES verification)""")
        data = {"config": cfg, "created": campaign.stamp(), "state": "paused", "attempts": []}
        return db.execute("INSERT INTO lemma_run(payload) VALUES(?)", (json.dumps(data),)).lastrowid


def load(db, number):
    row = (
        exists(db) and db.execute("SELECT payload FROM lemma_run WHERE id=?", (number,)).fetchone()
    )
    if not row:
        raise ValueError(f"unknown lemma run R{number}")
    data = json.loads(row[0])
    data["id"] = number
    return data


def save(db, data):
    db.execute("UPDATE lemma_run SET payload=? WHERE id=?", (json.dumps(data), data["id"]))


def choose(db, data):
    cfg, attempts = data["config"], data["attempts"]
    seen = {key(cfg["expect"])}
    seen.update(key(a["statement"]) for a in attempts if a.get("statement"))
    entry = {"status": "pending"}
    if len(attempts) < len(cfg["library"]):
        saved = cfg["library"][len(attempts)]
        entry.update(origin="library" if "id" in saved else "import", statement=saved["statement"])
    elif sum(a["origin"] == "model" for a in attempts) < cfg["calls"]:
        model = cfg["model"]
        digest = research.installed([model])[model]
        if cfg.setdefault("digest", digest) != digest:
            raise ValueError("local model changed since the run started")
        entry["origin"] = "model"
    else:
        for body in suggest(cfg["expect"]):
            try:
                statement = candidate(cfg["expect"], body)
            except ValueError:
                continue
            if key(statement) not in seen:
                entry.update(origin="offline", statement=statement)
                break
        else:
            return None
    attempts.append(entry)
    if entry["origin"] == "model":
        # Reserve inference before making the request, including across a hard stop.
        with db:
            save(db, data)
        try:
            statement = propose(data)
            if key(statement) in seen:
                raise ValueError("repeated statement or target")
            entry["statement"] = statement
        except (OSError, HTTPException, KeyError, TypeError, ValueError) as exc:
            entry.update(
                status="invalid",
                diagnostic=str(exc)[:160]
                if type(exc) is ValueError
                else "invalid or unavailable model response",
            )
    if "statement" in entry:
        entry["status"] = "proposed"
        # Numerical checks guide revisions. Lean remains authoritative.
        for sample in observations(entry["statement"]):
            if not sample["holds"]:
                entry["sample_failure"] = (
                    f"At {sample['input']} the left side is {sample['left']} and the right side is {sample['right']}."
                )
                break
    with db:
        save(db, data)
    return entry


def record(result):
    return {
        k: result[k] for k in ("verification", "evidence", "status", "diagnostic") if k in result
    }


def test_candidate(db, request, budget, data, entry):
    cfg = data["config"]
    statement = entry["statement"]
    _, _, body = unpack(statement)
    if candidate(statement, body) != statement or key(statement) == key(cfg["expect"]):
        raise ValueError("invalid saved candidate")
    if entry["status"] == "proposed":
        helper = argparse.Namespace(
            root=request.root,
            expect=statement,
            effect="supports",
            hypothesis=None,
            source=helper_source(statement),
        )
        with db:
            result = proof.verify(db, helper, budget)
            entry["verification"] = result["verification"]
            if result["status"] == "verified":
                entry.update(status="proved")
            else:
                entry.update(
                    status="rejected",
                    diagnostic=(
                        entry.get("sample_failure", "") + " " + result["diagnostic"]
                    ).strip(),
                )
            save(db, data)
    if entry["status"] != "proved":
        return
    # Compare the very same solver with and without the helper. Only the
    # independent proof and this second, complete theorem together earn a K id.
    checked(db, entry["verification"], statement, helper_source(statement))
    request.source = target_source(cfg, statement)
    with db:
        result = proof.verify(db, request, budget)
        entry["conclusion"] = result["verification"]
        if result["status"] == "verified":
            db.execute(
                """INSERT INTO lemma(statement,run,verification,conclusion)
                VALUES(?,?,?,?) ON CONFLICT(statement) DO NOTHING""",
                (statement, data["id"], entry["verification"], entry["conclusion"]),
            )
            entry["lemma"] = db.execute(
                "SELECT id FROM lemma WHERE statement=?", (statement,)
            ).fetchone()[0]
            entry["status"] = "useful"
            data.update(state="verified", result=record(result))
        else:
            entry.update(status="insufficient", diagnostic=result["diagnostic"])
        save(db, data)


def advance(db, args, data, budget, stop):
    if data["state"] != "paused":
        return
    cfg, attempts = data["config"], data["attempts"]
    if proof.target(cfg["expect"], cfg["effect"]) != cfg["goal"]:
        raise ValueError("inconsistent lemma target")
    request = argparse.Namespace(
        root=getattr(args, "root", None) or proof.installation(),
        expect=cfg["expect"],
        effect=cfg["effect"],
        hypothesis=cfg["hypothesis"],
    )
    proof.available(db, request, budget)
    prior_art.progress(f"R{data['id']} · {args.database}")
    if "baseline" not in data:
        request.source = target_source(cfg)
        with db:
            result = proof.verify(db, request, budget)
            data["baseline"] = record(result)
            if result["status"] == "verified":
                data.update(state="verified", result=record(result))
            elif "grind" not in result["diagnostic"]:
                # A parse error, timeout or failed audit is not a failed tactic.
                data["state"] = "inconclusive"
            save(db, data)
        prior_art.progress(f"V{result['verification']} · direct check · {result['status']}")
    if data["state"] != "paused":
        return
    if attempts and attempts[-1]["status"] == "pending":
        attempts[-1].update(status="interrupted", diagnostic="interrupted during inference")
    for _ in range(args.steps or cfg["limit"]):
        if stop.is_set() or data["state"] != "paused":
            break
        proof.available(db, request, budget)
        if attempts and attempts[-1]["status"] in ("proposed", "proved"):
            entry = attempts[-1]
        elif len(attempts) < cfg["limit"]:
            entry = choose(db, data)
            if not entry:
                data["state"] = "exhausted"
                break
        else:
            break
        prior_art.progress(
            f"R{data['id']} · candidate {len(attempts)}/{cfg['limit']} · {entry['origin']} · "
            + entry.get("statement", entry["status"])
        )
        if entry["status"] in ("proposed", "proved"):
            test_candidate(db, request, budget, data, entry)
    if (
        data["state"] == "paused"
        and len(attempts) >= cfg["limit"]
        and attempts[-1]["status"] not in ("proposed", "proved")
    ):
        data["state"] = "exhausted"
    with db:
        save(db, data)


def render(data):
    cfg = data["config"]
    lines = [
        f"R{data['id']} · {data['state']} · {len(data['attempts'])}/{cfg['limit']} candidates",
        "",
        f"Target · `{cfg['goal']}`",
        "",
    ]
    if cfg["seed"]:
        lines.append(f"- Starting point · V{cfg['seed']}")
    if cfg["model"]:
        used = sum(a["origin"] == "model" for a in data["attempts"])
        lines.append(f"- {cfg['model']} · {used}/{cfg['calls']} model calls")
    if "baseline" in data:
        base = data["baseline"]
        lines.append(f"- Direct check · V{base['verification']} · {base['status']}")
    for a in data["attempts"]:
        line = f"- {a['origin']} · {a['status']}"
        for name, prefix in (("verification", "V"), ("conclusion", "target V"), ("lemma", "K")):
            if name in a:
                line += f" · {prefix}{a[name]}"
        if "statement" in a:
            line += f" · `{a['statement']}`"
        lines.append(line)
        if "diagnostic" in a:
            lines.append("  - " + prior_art.text(a["diagnostic"][:200]))
    if data["state"] == "verified":
        result = data["result"]
        evidence = f" · E{result['evidence']}" if result["evidence"] else ""
        lines.extend(["", f"Lean and Nanoda accepted V{result['verification']}{evidence}."])
    elif data["state"] == "paused":
        lines.extend(["", f"Continue with `learn --resume {data['id']}`."])
    elif data["state"] == "inconclusive":
        lines.extend(
            [
                "",
                "Direct verification could not establish a baseline. Inspect its diagnostic.",
                prior_art.text(data["baseline"]["diagnostic"][:240]),
            ]
        )
    elif data["state"] == "exhausted":
        lines.extend(["", "No remaining candidates within this search. The target is unresolved."])
    return "\n".join(lines)


def listing(entries):
    return (
        "\n".join(
            f"- K{e['id']} · `{e['statement']}` · R{e['run']} · V{e['verification']} → V{e['conclusion']}"
            for e in entries
        )
        or "No matching lemmas."
    )


def execute(db, args, budget):
    if args.action == "lemmas":
        entries = library(db)
        if args.search:
            entries = [e for e in entries if args.search.lower() in e["statement"].lower()]
        return json.dumps(entries, indent=2, ensure_ascii=False) if args.json else listing(entries)
    status, resume = getattr(args, "status", None), getattr(args, "resume", None)
    if (status or resume) and any(
        (
            args.model,
            args.model_calls,
            args.library,
            args.hypothesis,
            args.effect,
            args.attempts,
            status and args.steps,
        )
    ):
        raise ValueError("saved lemma search settings cannot be overridden")
    if status:
        data = load(db, status)
        if data["state"] == "paused" and campaign.active(db):
            data["state"] = "running"
    else:
        with campaign.exclusive(args.database), campaign.pause_on_interrupt() as stop:
            data = load(db, resume or start(db, args, budget))
            advance(db, args, data, budget, stop)
        args.rejected = data["state"] in ("exhausted", "inconclusive")
    data["database"] = str(args.database)
    return json.dumps(data, indent=2, ensure_ascii=False) if args.json else render(data)


def runs(db):
    if exists(db):
        for row in db.execute("SELECT id FROM lemma_run ORDER BY id"):
            yield load(db, row[0])


def report(db):
    if not exists(db):
        return []
    lines = ["", "## Lemma library", "", listing(library(db)), "", "## Lemma discovery", ""]
    for data in runs(db):
        lines.extend(["### " + render(data), ""])
    return lines


def export(db, folder):
    if exists(db):
        (folder / "lemmas.json").write_text(
            json.dumps(pack(library(db)), indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
        )
        for data in runs(db):
            (folder / f"R{data['id']}.json").write_text(
                json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
            )
