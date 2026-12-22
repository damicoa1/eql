"""Search snapshots and claim-specific priority reviews, separate from correctness checks."""

import argparse
import hashlib
import html
import json
import sys
from datetime import UTC, date, datetime, timedelta

import assessment
import papers
import workspace


def options(parser, required):
    parser.add_argument(
        "--query",
        action="append",
        type=required,
        default=[],
        help="replace automatic keywords with a public search phrase (up to 3)",
    )
    parser.add_argument("--before", type=date.fromisoformat, help="exclusive date YYYY-MM-DD")
    parser.add_argument(
        "--limit", type=int, choices=range(1, 11), default=5, help="papers to retain"
    )
    parser.add_argument("--refresh", action="store_true", help="bypass the 24-hour search cache")
    parser.add_argument(
        "--model", type=required, help="compare abstracts using an installed Ollama model"
    )
    parser.add_argument(
        "--json", action="store_true", help="include abstracts in machine-readable output"
    )


def commands(sub, required, positive):
    search = sub.add_parser("prior-art", help="search public indexes for an existing hypothesis")
    search.add_argument("hypothesis", type=positive)
    options(search, required)
    show = sub.add_parser("papers", help="inspect a saved search offline")
    show.add_argument("scan", type=positive)
    show.add_argument("--json", action="store_true")
    review = sub.add_parser("compare", help="record a cited comparison after reading a paper")
    review.add_argument("scan", type=positive)
    review.add_argument("paper", type=positive)
    review.add_argument("relation", choices=assessment.RELATIONS)
    review.add_argument(
        "--locator", type=required, required=True, help="theorem, page, section or abstract"
    )
    review.add_argument("--reason", type=required, required=True, help="compare scope and result")


def standalone(required):
    parser = argparse.ArgumentParser(
        prog="eql prior-art",
        description="Search for a claim. Extracted terms go to public indexes unless --query is set.",
    )
    parser.add_argument("claim", type=required)
    options(parser, required)
    return parser


def notebook(claim):
    key = hashlib.sha256(claim.encode()).hexdigest()[:20]
    return workspace.state_dir() / f"prior-art-{key}" / "notebook.sqlite"


def schema(db):
    db.execute("""CREATE TABLE IF NOT EXISTS literature(
        id INTEGER PRIMARY KEY, hypothesis INTEGER REFERENCES hypothesis,
        created TEXT NOT NULL, settings TEXT NOT NULL, snapshot TEXT NOT NULL)""")
    db.execute("""CREATE TABLE IF NOT EXISTS comparison(
        id INTEGER PRIMARY KEY, scan INTEGER REFERENCES literature, paper INTEGER,
        relation TEXT, locator TEXT, reason TEXT, created TEXT)""")


def exists(db):
    return db.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='literature'"
    ).fetchone()


def progress(message):
    print(message, file=sys.stderr, flush=True)


def now():
    return datetime.now(UTC).replace(microsecond=0)


def validate(args):
    if args.model:
        assessment.validate_model(args.model)
    if args.before and not date(1000, 1, 1) < args.before <= now().date() + timedelta(days=1):
        raise ValueError("cutoff must be after year 1000 and no later than tomorrow UTC")


def search(db, args):
    validate(args)
    row = db.execute("SELECT claim FROM hypothesis WHERE id=?", (args.hypothesis,)).fetchone()
    if not row:
        raise ValueError("unknown hypothesis")
    claim = row["claim"]
    if getattr(args, "claim", claim) != claim:
        raise ValueError("the existing notebook contains a different claim")
    phrases = papers.queries(claim, args.query)
    before = args.before or now().date() + timedelta(days=1)
    settings = json.dumps(
        {
            "queries": phrases,
            "before": before.isoformat(),
            "model": args.model,
            "limit": args.limit,
        },
        sort_keys=True,
    )
    if exists(db) and not args.refresh:
        cached = db.execute(
            """SELECT id, snapshot FROM literature WHERE hypothesis=? AND settings=?
            AND created>=? ORDER BY id DESC LIMIT 1""",
            (args.hypothesis, settings, (now() - timedelta(hours=24)).isoformat()),
        ).fetchone()
        if cached and json.loads(cached["snapshot"])["complete"]:
            progress("Using saved search. Pass --refresh to search again.")
            return load(db, cached["id"])

    # No write transaction while waiting on remote indexes or a local model.
    records, log = papers.collect(phrases, before, progress)
    ranked = papers.rank(claim, records, phrases)
    shortlist = ranked[: args.limit]
    if args.model:
        assessment.assess(args.model, claim, shortlist, progress)
    complete = all("error" not in step for step in log) and all(
        not args.model or not p["abstract"] or "assessment" in p for p in shortlist
    )
    snapshot = {
        "complete": complete,
        "requests": log,
        "candidates": len(ranked),
        "papers": shortlist,
    }
    db.execute("BEGIN IMMEDIATE")
    schema(db)
    cursor = db.execute(
        "INSERT INTO literature(hypothesis,created,settings,snapshot) VALUES (?,?,?,?)",
        (args.hypothesis, now().isoformat(), settings, json.dumps(snapshot)),
    )
    return load(db, cursor.lastrowid)


def load(db, scan):
    if not exists(db):
        raise ValueError("no saved searches")
    row = db.execute(
        """SELECT l.*, h.claim FROM literature l
                    JOIN hypothesis h ON h.id=l.hypothesis WHERE l.id=?""",
        (scan,),
    ).fetchone()
    if not row:
        raise ValueError("unknown search")
    result = dict(
        scan=scan,
        hypothesis=row["hypothesis"],
        claim=row["claim"],
        created=row["created"],
        **json.loads(row["settings"]),
        **json.loads(row["snapshot"]),
    )
    for review in db.execute("SELECT * FROM comparison WHERE scan=? ORDER BY id", (scan,)):
        result["papers"][review["paper"] - 1].setdefault("reviews", []).append(dict(review))
    result["summary"] = summary(result)
    return result


def summary(result):
    if not any("error" not in s for s in result["requests"]):
        return "Search unavailable. Priority remains unknown."
    for p in result["papers"]:
        if p.get("reviews") and p["reviews"][-1]["relation"] in ("same", "stronger"):
            return (
                "Earlier result identified by cited review. Check the source date and assumptions."
            )
    pending = [p for p in result["papers"] if not p.get("reviews")]
    if any(p.get("assessment", {}).get("relation") in ("same", "stronger") for p in pending):
        return "Likely precedent in an abstract. Confirm in the original paper."
    if any("assessment" not in p and p["signal"] != "topic overlap" for p in pending):
        return "Possible precedent from wording. Claim equivalence remains open."
    return "No equivalent result established in this search. Novelty remains open."


def compare(db, args):
    data = load(db, args.scan)
    if args.paper > len(data["papers"]):
        raise ValueError("unknown paper in this search")
    db.execute(
        """INSERT INTO comparison(scan,paper,relation,locator,reason,created)
        VALUES(?,?,?,?,?,?)""",
        (args.scan, args.paper, args.relation, args.locator, args.reason, now().isoformat()),
    )
    return (
        f"Recorded L{args.scan}/P{args.paper} · {args.relation}. " + load(db, args.scan)["summary"]
    )


def text(value):
    # External metadata must not embed remote images or active HTML in exports.
    return html.escape(papers.clean(value), quote=False).replace("[", "&#91;").replace("]", "&#93;")


def render(data):
    lines = [
        f"### L{data['scan']} · H{data['hypothesis']} · {text(data['claim'])}",
        "",
        f"**{data['summary']}**",
        "",
        (
            f"Searched {data['created']} · published before {data['before']} · "
            f"{len(data['papers'])} shown of {data['candidates']} ranked"
        ),
        "",
    ]
    if not data["complete"]:
        lines.extend(
            ["**Incomplete coverage.** Inspect failed lookups or comparisons and retry.", ""]
        )
    for step in data["requests"]:
        status = step.get("error") or f"{step['accepted']}/{step['returned']} retained"
        lines.append(f"- {step['index']} · {text(step['query'])} · {status}")
    lines.extend(
        [
            "",
            "Text overlap is a search signal. Check the original paper for scope and priority.",
            "",
        ]
    )
    for n, p in enumerate(data["papers"], 1):
        lines.extend(
            [
                f"**P{n} · {text(p['title'])}**",
                "",
                f"{text(p['authors']) or 'Unknown author'} · {p['published']} · {', '.join(p['indexes'])} · <{p['url']}>",
                "",
                f"{p['signal'].capitalize()} · " + (", ".join(p["overlap"]) or "query terms only"),
                "",
            ]
        )
        if not p["abstract"]:
            lines.extend(["Title only. Abstract unavailable.", ""])
        elif "assessment" in p:
            a = p["assessment"]
            lines.extend(
                [
                    f"Abstract comparison ({data['model']}) · {a['relation']} · {text(a['reason'])}",
                    "",
                    f"> {text(a['excerpt'])}",
                    "",
                ]
            )
        elif data["model"]:
            lines.extend(["Abstract comparison unavailable or passage selection was invalid.", ""])
        for r in p.get("reviews", []):
            lines.extend(
                [
                    f"Recorded review ({r['created']}) · {r['relation']} · {r['locator']} · {r['reason']}",
                    "",
                ]
            )
    return "\n".join(lines).rstrip()


def report(db):
    if not exists(db):
        return []
    return [
        render(load(db, row[0])) for row in db.execute("SELECT id FROM literature ORDER BY id DESC")
    ]


def output(data, args):
    if args.json:
        return json.dumps(dict(data, notebook=str(args.database)), ensure_ascii=False, indent=2)
    return render(data) + f"\n\nNotebook · {args.database}"
