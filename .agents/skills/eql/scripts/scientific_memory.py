"""Curate project-local research snapshots. Only 'add' and 'forget' write to the catalog."""

import argparse
import json
import re
import sqlite3
from collections import Counter
from contextlib import closing
from pathlib import Path

import agent_reports
import campaign
import evolution
import experiment_loop
import exploration
import laboratory
import loop_stats
import papers
import private_store
import workspace
from prior_art import text
from private_store import digest, encode


def catalog_path():
    return workspace.state_dir() / "memory/catalog"


EFFECTS = ("supports", "challenges", "inconclusive", "untested", "unverified")


def catalog(*, create=False, write=False):
    schema = """CREATE TABLE IF NOT EXISTS study(
        id INTEGER PRIMARY KEY AUTOINCREMENT, source TEXT UNIQUE NOT NULL,
        saved TEXT NOT NULL, sha256 TEXT UNIQUE NOT NULL, payload TEXT NOT NULL)"""
    return private_store.catalog(catalog_path(), schema, create=create, write=write)


def training_key(spec):
    """Only identical complete training cases, feature order and thresholds are comparable."""
    cols = [*spec["inputs"], spec["target"]]
    return digest(
        encode(
            {
                "version": 1,
                "fields": [spec["names"][i] for i in cols],
                "rows": [[row[i] for i in cols] for row in spec["train"]],
                "min_gain": spec["min_gain"],
            }
        )
    )


def training_history(db):
    sample, state = experiment_loop.load(db)
    experiment_loop.replay(db, sample, state)
    return {
        "key": training_key(loop_stats.prepare(sample)),
        "scores": {
            r["choice"]: {
                "evidence": r["evidence"],
                "effect": r["result"]["effect"],
                "gain": r["result"].get("gain"),
            }
            for r in state["rounds"]
        },
    }


def assignments(db):
    agents, leads = [], []
    if campaign.exists(db):
        for (number,) in db.execute("SELECT id FROM campaign ORDER BY id"):
            run = campaign.load(db, number)
            for a in agent_reports.team(run, agent_reports.ratings(db, number), None):
                if not a["usage"]["calls"]:
                    continue
                fields = (
                    "id",
                    "stage",
                    "role",
                    "model",
                    "digest",
                    "state",
                    "review_decision",
                    "usage",
                )
                agent = {k: a[k] for k in fields}
                if "loop" in run["memory"]:
                    agent["role"] = "Experiment loop"
                agent.update(
                    campaign=number, rating=a["ratings"][-1]["score"] if a["ratings"] else None
                )
                agents.append(agent)
            # Keep only a proposed next test, never the model's answer, critique or prior context.
            for a in run["attempts"]:
                if a["stage"] == "synthesis" and a["output"]:
                    leads.append(
                        {
                            "ref": f"C{number}",
                            "kind": "model suggestion",
                            "effect": "unverified",
                            "claim": papers.clean(a["output"]["next_test"])[:350],
                        }
                    )
    return agents, leads


def experiments(db):
    """Standalone evolutionary runs use X references instead of notebook checks."""
    for run in evolution.all_runs(db):
        cert = run["certificate"]
        if cert is None:
            continue
        evolution.replay(run)
        result = evolution.summarize(run)
        formula = result["formula"]
        if run["spec"]["task"] == "fit":
            loss = cert["test_error"]
            claim = f"{formula} fits the recorded integer pairs exactly."
            effect = (
                "inconclusive"
                if loss is None
                else "challenges"
                if loss or result["best"]["fitness"]
                else "supports"
            )
            finding = (
                f"Training absolute error {-result['best']['fitness']}. "
                f"Withheld absolute error {loss if loss is not None else 'unavailable'} across {cert['test_count']} inputs."
            )
        else:
            claim = f"Priority rule {formula} constructs a cap of size {len(cert['points'])} in dimension {run['spec']['dimension']}."
            effect = "supports"
            finding = f"Checked {cert['triples_checked']} triples. Lower bound only."
        yield {
            "ref": f"X{run['id']}",
            "claim": claim,
            "kind": "evolution",
            "effect": effect,
            "method": "Replay the recorded generations and verify the final certificate.",
            "finding": finding,
        }


def snapshot(db):
    db.execute("BEGIN")
    problems = db.execute("SELECT question,scope FROM problem").fetchall()
    if len(problems) != 1:
        raise ValueError("expected one notebook question")
    data = dict(problems[0])
    if experiment_loop.exists(db):
        data["training"] = training_history(db)
    if exploration.exists(db):
        exploration.load(db, replay=True)
    if laboratory.exists(db):
        laboratory.load(db)
    agents, leads = assignments(db)
    records = list(experiments(db))
    for h, claim, approach in db.execute("SELECT id,claim,approach FROM hypothesis ORDER BY id"):
        checks = db.execute(
            "SELECT id,kind,effect,method,finding FROM evidence WHERE hypothesis=? ORDER BY id",
            (h,),
        ).fetchall()
        base = {"hypothesis": h, "claim": claim, "approach": approach}
        if not checks:
            records.append(dict(base, ref=f"H{h}", kind="hypothesis", effect="untested"))
            continue
        review = db.execute(
            "SELECT fit,verdict FROM review WHERE last_check=? ORDER BY id DESC LIMIT 1",
            (checks[-1]["id"],),
        ).fetchone()
        if review:
            base["review"] = dict(review)
        base["outcomes"] = dict(Counter(c["effect"] for c in checks))
        for check in checks:
            records.append(dict(base, ref=f"E{check['id']}", **dict(check)))
    if not records and not agents:
        raise ValueError(
            "record a hypothesis, finish an experiment or run a campaign before saving memory"
        )
    return dict(data, records=records + leads, agents=agents)


def summary(row, data):
    return {
        "id": f"M{row['id']}",
        "source": row["source"],
        "saved": row["saved"],
        "sha256": row["sha256"],
        "question": data["question"],
        "outcomes": dict(Counter(r["effect"] for r in data["records"])),
        "assignments": len(data["agents"]),
    }


def add(path):
    try:
        with closing(agent_reports.connect(path)) as db:
            data = snapshot(db)
    except (KeyError, TypeError, IndexError, AttributeError, sqlite3.DatabaseError) as exc:
        raise ValueError("invalid or unreadable eql notebook") from exc
    raw = encode(data)
    sha = digest(raw)
    source = str(path.resolve())
    with catalog(create=True, write=True) as db:
        existing = db.execute("SELECT * FROM study WHERE sha256=?", (sha,)).fetchone()
        if existing and existing["payload"] == raw:
            conflict = db.execute(
                "SELECT id FROM study WHERE source=? AND id!=?", (source, existing["id"])
            ).fetchone()
            if conflict:
                raise ValueError(
                    f"this snapshot already exists as M{existing['id']}. Forget the older M{conflict[0]} to remove it"
                )
            return dict(summary(existing, data), action="unchanged")
        db.execute(
            """INSERT INTO study(source,saved,sha256,payload) VALUES(?,?,?,?)
            ON CONFLICT(source) DO UPDATE SET saved=excluded.saved, sha256=excluded.sha256,
            payload=excluded.payload""",
            (source, campaign.stamp(), sha, raw),
        )
        row = db.execute("SELECT * FROM study WHERE source=?", (source,)).fetchone()
        return dict(summary(row, data), action="saved")


def studies(number=None):
    with catalog() as db:
        if db is None:
            return
        for row in db.execute(
            "SELECT * FROM study WHERE ? IS NULL OR id=? ORDER BY id DESC", (number, number)
        ):
            if digest(row["payload"]) != row["sha256"]:
                raise ValueError(
                    f"memory M{row['id']} failed its checksum. Refresh or forget this entry"
                )
            data = json.loads(row["payload"])
            yield dict(data, **summary(row, data))


def forget(number):
    with catalog(write=True) as db:
        if db is None or not db.execute("DELETE FROM study WHERE id=?", (number,)).rowcount:
            raise ValueError(f"unknown memory M{number}")
    return {"forgotten": f"M{number}"}


def hints(spec):
    key = training_key(spec)
    result = {}
    for study in studies():
        training = study.get("training")
        if training and training["key"] == key:
            for code, score in training["scores"].items():
                result.setdefault(
                    code,
                    {
                        "ref": f"{study['id']}/E{score['evidence']}",
                        "effect": score["effect"],
                        "gain": score["gain"],
                    },
                )
    return result


GENERIC = {
    "what",
    "how",
    "when",
    "where",
    "why",
    "who",
    "which",
    "do",
    "does",
    "did",
    "should",
    "could",
    "would",
    "will",
    "about",
    "other",
}


def search(query, effect=None, exclude=None, limit=10):
    terms = set(papers.words(query)) - GENERIC
    if exclude:
        exclude = str(Path(exclude).resolve())
    if not terms and not effect:
        raise ValueError("provide a search term or --effect")
    matches = []
    for study in studies():
        if exclude and study["source"] == exclude:
            continue
        question = study["question"]
        shared = terms.intersection(papers.words(question))
        scope = terms.intersection(papers.words(study["scope"]))
        for record in study["records"]:
            if effect and record["effect"] != effect:
                continue
            claim = terms.intersection(papers.words(record["claim"]))
            details = " ".join(record.get(k, "") for k in ("approach", "method", "finding"))
            overlap = shared | claim | scope | terms.intersection(papers.words(details))
            if terms and not overlap:
                continue
            score = (
                len(overlap),
                len(claim),
                len(shared),
                record["effect"] == "challenges",
                record["effect"] in EFFECTS[:3],
            )
            hit = dict(
                record,
                ref=f"{study['id']}/{record['ref']}",
                question=question,
                scope=study["scope"],
                sha256=study["sha256"],
            )
            matches.append((score, hit))
    matches.sort(key=lambda pair: pair[0], reverse=True)
    return [hit for _, hit in matches[:limit]]


def recall(question, path):
    """Bound untrusted excerpts and pin their provenance. No paths, rows or agent ratings."""
    if not (set(papers.words(question)) - GENERIC):
        return []
    hits = search(question, exclude=path, limit=4)
    limits = {
        "question": 160,
        "scope": 160,
        "claim": 240,
        "approach": 120,
        "method": 140,
        "finding": 240,
    }
    for hit in hits:
        for key, size in limits.items():
            if key in hit:
                value = papers.clean(hit[key])
                hit[key] = value if len(value) <= size else value[: size - 1] + "…"
    return hits


def references(hits):
    lines = ["Earlier work · verify independently before relying on it"]
    for hit in hits:
        lines.append(
            f"- {hit['ref']} · {hit['effect']} · {text(hit['claim'])} · {hit['sha256'][:12]}"
        )
        if "finding" in hit:
            lines.append(f"  {text(hit['finding'])}")
    return lines if hits else ["No matching project memory."]


def performance(*, by_digest=False):
    groups = {}
    for study in studies():
        for a in study["agents"]:
            key = ("digest", "stage", "role") if by_digest else ("model", "digest", "stage", "role")
            group = groups.setdefault(
                tuple(a[k] for k in key),
                {
                    **{k: a[k] for k in key},
                    "assignments": 0,
                    "completed": 0,
                    "calls": 0,
                    "failed": 0,
                    "tokens": 0,
                    "incomplete_usage": 0,
                    "call_seconds": 0,
                    "missing_time": 0,
                    "api_usd": 0,
                    "peak_output_tokens": 0,
                    "ratings": [],
                    "reviews": Counter(),
                },
            )
            group["assignments"] += 1
            group["completed"] += a["state"] == "complete"
            for metric in (
                "calls",
                "failed",
                "tokens",
                "incomplete_usage",
                "call_seconds",
                "missing_time",
                "api_usd",
            ):
                group[metric] += a["usage"][metric] or 0
            group["peak_output_tokens"] = max(
                group["peak_output_tokens"], a["usage"]["output_tokens"] or 0
            )
            if a["rating"] is not None:
                group["ratings"].append(a["rating"])
            if a["stage"] == "research" and a["review_decision"]:
                group["reviews"][a["review_decision"]] += 1
    for group in groups.values():
        scores = group.pop("ratings")
        group["rated"] = len(scores)
        group["mean_rating"] = sum(scores) / len(scores) if scores else None
    return list(groups.values())


def counts(items):
    return " · ".join(f"{n} {label}" for label, n in items.items()) or "no findings"


def describe(hit):
    lines = [f"{hit['ref']} · {hit['kind']} · {hit['effect']} · {text(hit['claim'])}"]
    if "finding" in hit:
        lines += [f"  {text(hit['method'])}", f"  {text(hit['finding'])}"]
    elif "approach" in hit:
        lines.append(f"  {text(hit['approach'])}")
    if len(hit.get("outcomes", {})) > 1:
        lines.append(f"  All checks for H{hit['hypothesis']} · {counts(hit['outcomes'])}")
    if "review" in hit:
        r = hit["review"]
        lines.append(f"  Notebook review · {r['fit']} · {r['verdict']}")
    return "\n".join(lines)


def brief(entry):
    return (
        f"{entry['id']} · {text(entry['question'])}\n"
        f"  {counts(entry['outcomes'])} · {entry['assignments']} assignments · {entry['sha256'][:12]}"
    )


def render(command, result):
    if command == "add":
        return f"{result['action'].capitalize()} · {brief(result)}"
    if command == "forget":
        return f"Forgot {result['forgotten']}. Source notebook and earlier run snapshots are unchanged."
    if command == "show":
        lines = [
            brief(result),
            text(result["scope"]),
            text(result["source"]),
            result["saved"],
            result["sha256"],
        ]
        lines.extend(describe(hit) for hit in result["records"])
        for a in result["agents"]:
            lines.append(
                f"C{a['campaign']}/{a['id']} · {a['stage']} · {text(a['role'])} · {text(a['model'])} · {a['state']}"
            )
        return "\n".join(lines)
    if command == "agents":
        lines = ["Saved agent history · reviews and ratings are judgments"]
        for g in result:
            rating = f"{g['mean_rating']:.2f}/5 ({g['rated']} rated)" if g["rated"] else "unrated"
            time = f"{g['call_seconds']:.1f}s" + (" partial" if g["missing_time"] else "")
            tokens = f"{g['tokens']:,} tokens" + (" partial" if g["incomplete_usage"] else "")
            reviews = f" · {counts(g['reviews'])}" if g["reviews"] else ""
            lines.append(
                f"{text(g['model'])} · {text(g['digest'])[:12]} · {g['stage']} · {text(g['role'])}\n"
                f"  {g['completed']}/{g['assignments']} complete · {g['calls']} calls · {g['failed']} failed · "
                f"{tokens} · {time} · ${g['api_usd']:.2f} API · {rating}{reviews}"
            )
        return "\n".join(lines) if result else "No saved agent assignments."
    if command == "search":
        return "\n\n".join(describe(hit) for hit in result) or "No matches."
    return (
        "\n".join(brief(item) for item in result)
        or "Memory is empty. Use ./eql memory add NOTEBOOK."
    )


def run(args):
    if args.command == "add":
        return add(args.notebook)
    if args.command in ("show", "forget"):
        if not re.fullmatch(r"[mM][1-9]\d{0,17}", args.id):
            raise ValueError("choose a memory ID such as M1")
        number = int(args.id[1:])
        if args.command == "forget":
            return forget(number)
        records = list(studies(number))
        if not records:
            raise ValueError(f"unknown memory M{number}")
        return records[0]
    if args.command == "agents":
        return performance()
    if args.command == "search":
        if not 1 <= args.limit <= 100:
            raise ValueError("choose a limit from 1 to 100")
        return search(args.query, args.effect, limit=args.limit)
    return [
        {k: v for k, v in study.items() if k not in ("records", "agents", "training")}
        for study in studies()
    ]


def main(argv):
    parser = argparse.ArgumentParser(prog="eql memory", description=__doc__)
    parser.add_argument("--json", action="store_true")
    sub = parser.add_subparsers(dest="command")
    for command, help_text in (
        ("add", "save or refresh a trusted notebook"),
        ("list", "list saved notebooks"),
        ("search", "find claims, tests and outcomes"),
        ("show", "inspect one snapshot"),
        ("agents", "summarize saved agent assignments by model and role"),
        ("forget", "remove a snapshot, preserving the original notebook"),
    ):
        p = sub.add_parser(command, help=help_text)
        p.add_argument("--json", action="store_true", default=argparse.SUPPRESS)
        if command == "add":
            p.add_argument("notebook", type=Path)
        if command in ("show", "forget"):
            p.add_argument("id", metavar="M#")
        if command == "search":
            p.add_argument("query", nargs="?", default="")
            p.add_argument("--effect", choices=EFFECTS)
            p.add_argument("--limit", type=int, default=10)
    args = parser.parse_args(argv)
    result = run(args)
    print(
        json.dumps(result, indent=2, ensure_ascii=False, allow_nan=False)
        if args.json
        else render(args.command, result)
    )
